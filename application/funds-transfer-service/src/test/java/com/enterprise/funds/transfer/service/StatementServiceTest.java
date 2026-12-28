package com.enterprise.funds.transfer.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.enterprise.funds.transfer.TestProps;
import com.enterprise.funds.transfer.domain.Actor;
import com.enterprise.funds.transfer.domain.ApiException;
import com.enterprise.funds.transfer.domain.ErrorCode;
import com.enterprise.funds.transfer.domain.Role;
import com.enterprise.funds.transfer.persistence.AccountRepository;
import com.enterprise.funds.transfer.persistence.Rows.AccountRow;
import com.enterprise.funds.transfer.persistence.Rows.BalanceRow;
import com.enterprise.funds.transfer.persistence.StatementRepository;
import com.enterprise.funds.transfer.persistence.StatementRepository.EntryRow;
import java.math.BigDecimal;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.transaction.TransactionDefinition;
import org.springframework.transaction.support.AbstractPlatformTransactionManager;
import org.springframework.transaction.support.DefaultTransactionStatus;

class StatementServiceTest {

    /** Records the definition the service asked for, so the snapshot settings can be asserted. */
    static final class RecordingTx extends AbstractPlatformTransactionManager {
        TransactionDefinition last;
        @Override protected Object doGetTransaction() { return new Object(); }
        @Override protected void doBegin(Object t, TransactionDefinition d) { last = d; }
        @Override protected void doCommit(DefaultTransactionStatus s) {}
        @Override protected void doRollback(DefaultTransactionStatus s) {}
    }

    private static final LocalDate FROM = LocalDate.parse("2026-10-01");
    private static final LocalDate TO = LocalDate.parse("2026-10-31");
    private static final OffsetDateTime START = OffsetDateTime.parse("2026-10-01T00:00:00Z");
    private static final OffsetDateTime END = OffsetDateTime.parse("2026-11-01T00:00:00Z");

    private final AccountRepository accounts = mock(AccountRepository.class);
    private final StatementRepository repo = mock(StatementRepository.class);
    private final AuditService audit = mock(AuditService.class);
    private final RecordingTx tx = new RecordingTx();
    private final StatementService service = new StatementService(
            Clock.fixed(Instant.parse("2026-11-05T12:00:00Z"), ZoneOffset.UTC), accounts, repo, audit,
            TestProps.props(Duration.ofDays(7), Duration.ofSeconds(60), Duration.ofDays(90), new BigDecimal("10000"), null),
            tx);

    private final UUID customer = UUID.randomUUID();
    private final Actor owner = new Actor(UUID.randomUUID(), Role.CUSTOMER, customer);
    private final AccountRow account = new AccountRow(UUID.randomUUID(), "ACC001", customer, "USD", "ACTIVE");

    @BeforeEach
    void visibleAccount() {
        when(accounts.findByNumber("ACC001")).thenReturn(Optional.of(account));
    }

    private static EntryRow entry(String side, String amount, String after, String counterparty) {
        return new EntryRow(OffsetDateTime.parse("2026-10-03T10:00:00.123456Z"), UUID.randomUUID(), side,
                new BigDecimal(amount), new BigDecimal(after), counterparty, null);
    }

    @Test
    void buildsTotalsAndLinesFromTheLedgerChain() {
        when(repo.balanceBefore(account.id(), START)).thenReturn(Optional.of(new BigDecimal("1000.0000")));
        when(repo.entries(eq(account.id()), eq(START), eq(END), eq(5001))).thenReturn(List.of(
                entry("CREDIT", "250.0000", "1250.0000", "ACC002"),
                entry("DEBIT", "25.0000", "1225.0000", "ACC007")));

        var s = service.statement(owner, "ACC001", FROM, TO, "c");

        assertThat(s.openingBalance()).isEqualTo("1000.00");
        assertThat(s.closingBalance()).isEqualTo("1225.00");
        assertThat(s.totalCredits()).isEqualTo("250.00");
        assertThat(s.totalDebits()).isEqualTo("25.00");
        assertThat(s.creditCount()).isEqualTo(1);
        assertThat(s.debitCount()).isEqualTo(1);
        assertThat(s.timeZone()).isEqualTo("Z");
        assertThat(s.periodStart()).isEqualTo(START.toInstant());
        assertThat(s.periodEnd()).isEqualTo(END.toInstant());
        assertThat(s.lines()).extracting(StatementDto -> StatementDto.counterpartyAccountId()).containsExactly("ACC002", "ACC007");
        assertThat(s.lines().get(0).postedAt()).isEqualTo(Instant.parse("2026-10-03T10:00:00.123Z"));
        verify(audit, never()).record(any(), anyString(), anyString(), any(), anyString(), anyString(), any());
    }

    @Test
    void readsInOneSerializableReadOnlySnapshot() {
        when(repo.balanceBefore(any(), any())).thenReturn(Optional.of(BigDecimal.TEN));
        service.statement(owner, "ACC001", FROM, TO, "c");
        assertThat(tx.last.getIsolationLevel()).isEqualTo(TransactionDefinition.ISOLATION_SERIALIZABLE);
        assertThat(tx.last.isReadOnly()).isTrue();
    }

    @Test
    void anAccountWhoseBalanceWasLoadedStartsBeforeItsFirstEntry() {
        when(repo.balanceBefore(any(), any())).thenReturn(Optional.empty());
        when(repo.entries(any(), any(), any(), anyInt())).thenReturn(List.of(entry("DEBIT", "40.0000", "960.0000", "ACC002")));
        assertThat(service.statement(owner, "ACC001", FROM, TO, "c").openingBalance()).isEqualTo("1000.00");
    }

    @Test
    void aQuietPeriodAfterTheLastEntryCarriesThatBalance() {
        when(repo.balanceBefore(any(), any())).thenReturn(Optional.of(new BigDecimal("75.5000")));
        var s = service.statement(owner, "ACC001", FROM, TO, "c");
        assertThat(s.openingBalance()).isEqualTo("75.50");
        assertThat(s.closingBalance()).isEqualTo("75.50");
        assertThat(s.lines()).isEmpty();
    }

    @Test
    void aQuietPeriodBeforeTheFirstEverEntryUsesThatEntry() {
        when(repo.balanceBefore(any(), any())).thenReturn(Optional.empty());
        when(repo.firstFrom(account.id(), START)).thenReturn(Optional.of(entry("CREDIT", "10.0000", "510.0000", "ACC002")));
        assertThat(service.statement(owner, "ACC001", FROM, TO, "c").closingBalance()).isEqualTo("500.00");
    }

    @Test
    void anAccountThatNeverMovedShowsItsCurrentBalance() {
        when(repo.balanceBefore(any(), any())).thenReturn(Optional.empty());
        when(repo.firstFrom(any(), any())).thenReturn(Optional.empty());
        when(accounts.findBalance(account.id()))
                .thenReturn(Optional.of(new BalanceRow(account.id(), new BigDecimal("300"), new BigDecimal("300"), 0)));
        assertThat(service.statement(owner, "ACC001", FROM, TO, "c").openingBalance()).isEqualTo("300.00");
    }

    @Test
    void aBrokenLedgerChainIsA500NotAWrongStatement() {
        when(repo.balanceBefore(any(), any())).thenReturn(Optional.of(new BigDecimal("1000")));
        when(repo.entries(any(), any(), any(), anyInt())).thenReturn(List.of(
                entry("CREDIT", "250", "1250", "ACC002"),
                entry("DEBIT", "25", "1300", "ACC007"))); // should be 1225
        assertThatThrownBy(() -> service.statement(owner, "ACC001", FROM, TO, "c"))
                .isInstanceOfSatisfying(ApiException.class, e -> assertThat(e.code()).isEqualTo(ErrorCode.INTERNAL_ERROR));
    }

    @Test
    void moreThanTheLineCapIs422() {
        when(repo.balanceBefore(any(), any())).thenReturn(Optional.of(BigDecimal.ZERO));
        List<EntryRow> many = new ArrayList<>();
        for (int i = 0; i < 5001; i++) many.add(entry("CREDIT", "1", String.valueOf(i + 1), "ACC002"));
        when(repo.entries(any(), any(), any(), eq(5001))).thenReturn(many);
        assertThatThrownBy(() -> service.statement(owner, "ACC001", FROM, TO, "c"))
                .isInstanceOfSatisfying(ApiException.class, e -> assertThat(e.code()).isEqualTo(ErrorCode.STATEMENT_TOO_LARGE));
    }

    @Test
    void invalidRangesAre400BeforeAnyRead() {
        for (LocalDate[] r : List.of(
                new LocalDate[] {TO, FROM},                                                         // from after to
                new LocalDate[] {FROM, LocalDate.parse("2026-11-06")},                              // to in the future
                new LocalDate[] {LocalDate.parse("2025-10-01"), LocalDate.parse("2026-10-02")})) {  // 367 days
            assertThatThrownBy(() -> service.statement(owner, "ACC001", r[0], r[1], "c"))
                    .isInstanceOfSatisfying(ApiException.class, e -> assertThat(e.code()).isEqualTo(ErrorCode.INVALID_REQUEST));
        }
        verify(accounts, never()).findByNumber(anyString());
    }

    @Test
    void exactly366DaysAndTodayAreAllowed() {
        when(repo.balanceBefore(any(), any())).thenReturn(Optional.of(BigDecimal.ZERO));
        service.statement(owner, "ACC001", LocalDate.parse("2025-11-05"), LocalDate.parse("2026-11-05"), "c");
    }

    @Test
    void anotherCustomersAccountIs404AndUnknownToo() {
        Actor stranger = new Actor(UUID.randomUUID(), Role.CUSTOMER, UUID.randomUUID());
        assertThatThrownBy(() -> service.statement(stranger, "ACC001", FROM, TO, "c"))
                .isInstanceOfSatisfying(ApiException.class, e -> assertThat(e.code()).isEqualTo(ErrorCode.NOT_FOUND));
        assertThatThrownBy(() -> service.statement(owner, "ACC404", FROM, TO, "c"))
                .isInstanceOfSatisfying(ApiException.class, e -> assertThat(e.code()).isEqualTo(ErrorCode.NOT_FOUND));
    }

    @Test
    void anOperatorMayReadAndIsAudited() {
        Actor operator = new Actor(UUID.randomUUID(), Role.OPERATOR, null);
        when(repo.balanceBefore(any(), any())).thenReturn(Optional.of(BigDecimal.ZERO));
        service.statement(operator, "ACC001", FROM, TO, "corr");
        verify(audit).record(operator, "OPERATOR_READ_STATEMENT", "ACCOUNT", account.id(), "SUCCESS", "corr",
                "2026-10-01..2026-10-31");
    }
}
