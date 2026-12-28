package com.enterprise.funds.transfer.it;

import static org.assertj.core.api.Assertions.assertThat;

import com.enterprise.funds.transfer.domain.Actor;
import com.enterprise.funds.transfer.persistence.Ids;
import com.enterprise.funds.transfer.service.StatementService;
import com.enterprise.funds.transfer.service.TransferService;
import com.enterprise.funds.transfer.web.dto.CreateTransferRequest;
import com.enterprise.funds.transfer.web.dto.StatementDto;
import java.math.BigDecimal;
import java.sql.ResultSet;
import java.sql.Statement;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.ConnectionCallback;
import org.springframework.security.oauth2.jwt.JwtDecoder;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

/**
 * Statements against a real Oracle, from transfers posted through the real service as FUNDS_APP: totals, the
 * opening balance across a period boundary, review transfers left off, concurrent postings still chaining, and the
 * ledger range read using IX_LEDGER_ACCOUNT. Skipped unless FUNDS_IT_ENABLED=true; see README.
 */
@SpringBootTest(properties = {"funds.jobs.enabled=false", "FUNDS_JWT_ISSUER_URI=https://issuer.invalid/"})
@EnabledIfEnvironmentVariable(named = "FUNDS_IT_ENABLED", matches = "true")
class StatementIT {

    @Autowired StatementService statements;
    @Autowired TransferService transfers;
    @MockitoBean JwtDecoder jwtDecoder;

    private OracleFixture db;
    private Actor alice;
    private OracleFixture.Account aliceAccount;
    private Actor bob;
    private OracleFixture.Account bobAccount;
    private final LocalDate today = LocalDate.now(ZoneOffset.UTC);

    @BeforeEach
    void fixtures() {
        db = new OracleFixture();
        UUID aliceCustomer = db.customer();
        alice = db.customerUser(aliceCustomer);
        aliceAccount = db.account(aliceCustomer, "1000.00");
        UUID bobCustomer = db.customer();
        bob = db.customerUser(bobCustomer);
        bobAccount = db.account(bobCustomer, "0.00");
    }

    private UUID send(Actor who, OracleFixture.Account from, OracleFixture.Account to, String amount) {
        return transfers.create(who, UUID.randomUUID().toString(),
                new CreateTransferRequest(from.number(), to.number(), amount, "USD", "rent"), "it-" + UUID.randomUUID())
                .transferId();
    }

    private StatementDto statement(Actor who, OracleFixture.Account account, LocalDate from) {
        return statements.statement(who, account.number(), from, today, "it-" + UUID.randomUUID());
    }

    @Test
    void bothSidesOfPostedTransfersReconcile() {
        UUID first = send(alice, aliceAccount, bobAccount, "25.00");
        send(alice, aliceAccount, bobAccount, "10.50");

        StatementDto a = statement(alice, aliceAccount, today);
        assertThat(a.openingBalance()).isEqualTo("1000.00"); // loaded balance, no earlier ledger entry
        assertThat(a.closingBalance()).isEqualTo("964.50");
        assertThat(a.totalDebits()).isEqualTo("35.50");
        assertThat(a.debitCount()).isEqualTo(2);
        assertThat(a.lines()).extracting(StatementDto.Line::balanceAfter).containsExactly("975.00", "964.50");
        assertThat(a.lines().get(0).transferId()).isEqualTo(first.toString());
        assertThat(a.lines()).allSatisfy(l -> {
            assertThat(l.direction()).isEqualTo("DEBIT");
            assertThat(l.counterpartyAccountId()).isEqualTo(bobAccount.number());
        });

        StatementDto b = statement(bob, bobAccount, today);
        assertThat(b.openingBalance()).isEqualTo("0.00");
        assertThat(b.closingBalance()).isEqualTo("35.50");
        assertThat(b.creditCount()).isEqualTo(2);
        assertThat(b.lines()).allSatisfy(l -> assertThat(l.counterpartyAccountId()).isEqualTo(aliceAccount.number()));
        assertThat(new BigDecimal(a.closingBalance())).isEqualByComparingTo(db.balance(aliceAccount));
    }

    @Test
    void theOpeningBalanceIsTheLedgerBalanceAtTheStartOfThePeriod() {
        UUID old = send(alice, aliceAccount, bobAccount, "100.00");
        // Move the first transfer's entries 40 days back, as if it had been posted then (owner identity only).
        db.owner.update("UPDATE LEDGER_ENTRIES SET POSTED_AT = POSTED_AT - INTERVAL '40' DAY WHERE TRANSFER_ID = ?",
                Ids.toBytes(old));
        send(alice, aliceAccount, bobAccount, "1.00");

        StatementDto recent = statement(alice, aliceAccount, today.minusDays(30));
        assertThat(recent.openingBalance()).isEqualTo("900.00");
        assertThat(recent.closingBalance()).isEqualTo("899.00");
        assertThat(recent.lines()).hasSize(1);

        StatementDto older = statements.statement(alice, aliceAccount.number(), today.minusDays(45),
                today.minusDays(35), "it");
        assertThat(older.openingBalance()).isEqualTo("1000.00");
        assertThat(older.closingBalance()).isEqualTo("900.00");

        StatementDto quiet = statements.statement(alice, aliceAccount.number(), today.minusDays(60),
                today.minusDays(50), "it");
        assertThat(quiet.lines()).isEmpty();
        assertThat(quiet.openingBalance()).isEqualTo("1000.00").isEqualTo(quiet.closingBalance());
    }

    @Test
    void aTransferWaitingForReviewMovedNoMoneyAndIsNotOnTheStatement() {
        OracleFixture.Account rich = db.account(alice.customerId(), "20000.00");
        send(alice, rich, bobAccount, "15000.00"); // above the review threshold: PENDING_REVIEW, nothing posted

        StatementDto s = statement(alice, rich, today);
        assertThat(s.lines()).isEmpty();
        assertThat(s.closingBalance()).isEqualTo("20000.00");
    }

    @Test
    void concurrentPostingsToOneAccountStillChain() throws Exception {
        int n = 12;
        List<OracleFixture.Account> sources = new ArrayList<>();
        List<Actor> senders = new ArrayList<>();
        for (int i = 0; i < n; i++) {
            UUID c = db.customer();
            senders.add(db.customerUser(c));
            sources.add(db.account(c, "500.00"));
        }
        ExecutorService pool = Executors.newFixedThreadPool(n);
        CountDownLatch go = new CountDownLatch(1);
        List<Future<?>> done = new ArrayList<>();
        for (int i = 0; i < n; i++) {
            int k = i;
            done.add(pool.submit(() -> {
                go.await();
                for (int j = 0; j < 4; j++) {
                    send(senders.get(k), sources.get(k), bobAccount, (k + 1) + "." + j + "1");
                }
                return null;
            }));
        }
        go.countDown();
        for (Future<?> f : done) f.get();
        pool.shutdown();

        // Every line's BALANCE_AFTER must continue the chain in POSTED_AT order, or the service refuses (S3).
        StatementDto s = statement(bob, bobAccount, today);
        assertThat(s.creditCount()).isEqualTo(n * 4);
        assertThat(new BigDecimal(s.closingBalance())).isEqualByComparingTo(db.balance(bobAccount));
    }

    @Test
    void anOperatorReadIsAudited() {
        Actor operator = db.operator();
        statement(operator, aliceAccount, today);
        Integer audits = db.owner.queryForObject("SELECT COUNT(*) FROM AUDIT_EVENTS WHERE ACTOR_USER_ID = ? "
                + "AND ACTION = 'OPERATOR_READ_STATEMENT' AND ENTITY_ID = ?", Integer.class,
                Ids.toBytes(operator.userId()), Ids.toBytes(aliceAccount.id()));
        assertThat(audits).isEqualTo(1);
    }

    @Test
    void theLedgerRangeReadUsesTheAccountIndex() {
        List<String> plan = db.owner.execute((ConnectionCallback<List<String>>) c -> {
            try (Statement st = c.createStatement()) {
                st.execute("ALTER SESSION SET CURRENT_SCHEMA = " + System.getenv().getOrDefault("FUNDS_DB_SCHEMA", "FUNDS_OWNER"));
                st.execute("EXPLAIN PLAN FOR SELECT e.BALANCE_AFTER FROM LEDGER_ENTRIES e WHERE e.ACCOUNT_ID = HEXTORAW('01') "
                        + "AND e.POSTED_AT >= SYSTIMESTAMP - 30 AND e.POSTED_AT < SYSTIMESTAMP ORDER BY e.POSTED_AT, e.ENTRY_ID");
                List<String> steps = new ArrayList<>();
                try (ResultSet rs = st.executeQuery(
                        "SELECT OPERATION || ' ' || OPTIONS || ' ' || OBJECT_NAME FROM PLAN_TABLE ORDER BY ID")) {
                    while (rs.next()) steps.add(rs.getString(1));
                }
                return steps;
            }
        });
        assertThat(plan).anySatisfy(step -> assertThat(step).isEqualTo("INDEX RANGE SCAN IX_LEDGER_ACCOUNT"));
    }
}
