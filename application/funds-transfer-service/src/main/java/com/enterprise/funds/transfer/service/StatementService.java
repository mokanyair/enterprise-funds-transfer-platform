package com.enterprise.funds.transfer.service;

import com.enterprise.funds.transfer.config.FundsProperties;
import com.enterprise.funds.transfer.domain.Actor;
import com.enterprise.funds.transfer.domain.ApiException;
import com.enterprise.funds.transfer.domain.CurrencyPolicy;
import com.enterprise.funds.transfer.domain.ErrorCode;
import com.enterprise.funds.transfer.persistence.AccountRepository;
import com.enterprise.funds.transfer.persistence.Rows.AccountRow;
import com.enterprise.funds.transfer.persistence.StatementRepository;
import com.enterprise.funds.transfer.persistence.StatementRepository.EntryRow;
import com.enterprise.funds.transfer.web.dto.StatementDto;
import java.math.BigDecimal;
import java.time.Clock;
import java.time.Instant;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.time.ZoneId;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.List;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.TransactionDefinition;
import org.springframework.transaction.support.TransactionTemplate;

/**
 * Account statements built from the ledger (docs/release-2-statements-contract.md, decisions S1-S8). Visibility is
 * the account-history rule: the owning customer, or an operator, whose read is audited (S7).
 */
@Service
public class StatementService {

    private static final Logger LOG = LoggerFactory.getLogger(StatementService.class);

    private final Clock clock;
    private final AccountRepository accounts;
    private final StatementRepository statements;
    private final AuditService audit;
    private final FundsProperties.Statements config;
    private final TransactionTemplate snapshot;

    public StatementService(Clock clock, AccountRepository accounts, StatementRepository statements,
                            AuditService audit, FundsProperties props, PlatformTransactionManager manager) {
        this.clock = clock;
        this.accounts = accounts;
        this.statements = statements;
        this.audit = audit;
        this.config = props.statements();
        // S3: every read below sees one database snapshot. Oracle's SERIALIZABLE gives transaction-level read
        // consistency, and a transaction that only reads can never fail serialisation.
        this.snapshot = new TransactionTemplate(manager);
        snapshot.setIsolationLevel(TransactionDefinition.ISOLATION_SERIALIZABLE);
        snapshot.setReadOnly(true);
        snapshot.setTimeout((int) props.requestDeadline().toSeconds());
    }

    public StatementDto statement(Actor actor, String accountNumber, LocalDate from, LocalDate to,
                                  String correlationId) {
        ZoneId zone = config.timeZone();
        validateRange(from, to, LocalDate.now(clock.withZone(zone)));
        AccountRow account = accounts.findByNumber(accountNumber)
                .filter(a -> actor.isOperator() || actor.isCustomerOf(a.customerId()))
                .orElseThrow(() -> new ApiException(ErrorCode.NOT_FOUND));
        OffsetDateTime start = from.atStartOfDay(zone).toOffsetDateTime();
        OffsetDateTime end = to.plusDays(1).atStartOfDay(zone).toOffsetDateTime();

        StatementDto dto = snapshot.execute(status -> build(account, from, to, zone, start, end));
        if (actor.isOperator()) {
            audit.record(actor, "OPERATOR_READ_STATEMENT", "ACCOUNT", account.id(), "SUCCESS", correlationId,
                    from + ".." + to);
        }
        return dto;
    }

    private StatementDto build(AccountRow account, LocalDate from, LocalDate to, ZoneId zone,
                               OffsetDateTime start, OffsetDateTime end) {
        List<EntryRow> entries = statements.entries(account.id(), start, end, config.maxLines() + 1);
        if (entries.size() > config.maxLines()) {
            throw new ApiException(ErrorCode.STATEMENT_TOO_LARGE);
        }
        BigDecimal opening = openingBalance(account, start, entries);
        String currency = account.currency();

        BigDecimal running = opening;
        BigDecimal credits = BigDecimal.ZERO;
        BigDecimal debits = BigDecimal.ZERO;
        int creditCount = 0;
        List<StatementDto.Line> lines = new ArrayList<>(entries.size());
        for (EntryRow e : entries) {
            if (e.isCredit()) {
                running = running.add(e.amount());
                credits = credits.add(e.amount());
                creditCount++;
            } else {
                running = running.subtract(e.amount());
                debits = debits.add(e.amount());
            }
            // S3: the ledger's own BALANCE_AFTER must continue the chain. If it does not, the ledger and this
            // statement disagree, and showing either figure would be wrong.
            if (running.compareTo(e.balanceAfter()) != 0) {
                LOG.error("Statement chain broken for account {} at transfer {}: expected {}, ledger says {}",
                        account.number(), e.transferId(), running, e.balanceAfter());
                throw new ApiException(ErrorCode.INTERNAL_ERROR);
            }
            lines.add(new StatementDto.Line(millis(e.postedAt()), e.transferId().toString(), e.side(),
                    money(currency, e.amount()), money(currency, e.balanceAfter()), e.counterpartyNumber(),
                    e.reversalOf() == null ? null : e.reversalOf().toString()));
        }
        return new StatementDto(account.number(), currency, from, to, zone.getId(), millis(start), millis(end),
                money(currency, opening), money(currency, running), money(currency, credits),
                money(currency, debits), creditCount, entries.size() - creditCount,
                Instant.now(clock).truncatedTo(ChronoUnit.MILLIS), lines);
    }

    /**
     * The balance after the last entry before the period. An account with no earlier entry (its opening balance
     * was loaded, not posted) starts at the balance just before its first entry from the period on; one with no
     * entries at all from then on has not moved, so its current ledger balance is the answer.
     */
    private BigDecimal openingBalance(AccountRow account, OffsetDateTime start, List<EntryRow> entries) {
        return statements.balanceBefore(account.id(), start)
                .or(() -> entries.isEmpty()
                        ? statements.firstFrom(account.id(), start).map(EntryRow::balanceBefore)
                        : java.util.Optional.of(entries.get(0).balanceBefore()))
                .orElseGet(() -> accounts.findBalance(account.id())
                        .orElseThrow(() -> new ApiException(ErrorCode.NOT_FOUND)).ledger());
    }

    void validateRange(LocalDate from, LocalDate to, LocalDate today) {
        if (from.isAfter(to)) {
            throw new ApiException(ErrorCode.INVALID_REQUEST).detail("from", "must not be after to");
        }
        if (to.isAfter(today)) {
            throw new ApiException(ErrorCode.INVALID_REQUEST).detail("to", "must not be in the future");
        }
        if (ChronoUnit.DAYS.between(from, to) + 1 > config.maxDays()) {
            throw new ApiException(ErrorCode.INVALID_REQUEST)
                    .detail("to", "range must be at most " + config.maxDays() + " days");
        }
    }

    private static String money(String currency, BigDecimal amount) {
        return CurrencyPolicy.format(currency, amount);
    }

    private static Instant millis(OffsetDateTime t) {
        return t.toInstant().truncatedTo(ChronoUnit.MILLIS);
    }
}
