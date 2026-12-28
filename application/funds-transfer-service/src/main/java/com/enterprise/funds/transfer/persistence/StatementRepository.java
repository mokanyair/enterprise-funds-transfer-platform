package com.enterprise.funds.transfer.persistence;

import java.math.BigDecimal;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import org.springframework.jdbc.core.RowMapper;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;
import org.springframework.stereotype.Repository;

/**
 * Statement reads over LEDGER_ENTRIES, all served by IX_LEDGER_ACCOUNT (ACCOUNT_ID, POSTED_AT). Ledger order is
 * POSTED_AT, then ENTRY_ID; POSTED_AT is stamped under the posting locks (LedgerRepository.insert).
 */
@Repository
public class StatementRepository {

    /** One ledger entry of the statement account, with the other side of its transfer. */
    public record EntryRow(OffsetDateTime postedAt, UUID transferId, String side, BigDecimal amount,
                           BigDecimal balanceAfter, String counterpartyNumber, UUID reversalOf) {

        public boolean isCredit() {
            return "CREDIT".equals(side);
        }

        /** The balance just before this entry. */
        public BigDecimal balanceBefore() {
            return isCredit() ? balanceAfter.subtract(amount) : balanceAfter.add(amount);
        }
    }

    private static final RowMapper<EntryRow> ROW = (rs, i) -> new EntryRow(
            JdbcSupport.time(rs, "POSTED_AT"), JdbcSupport.uuid(rs, "TRANSFER_ID"), rs.getString("SIDE"),
            rs.getBigDecimal("AMOUNT"), rs.getBigDecimal("BALANCE_AFTER"), rs.getString("COUNTERPARTY"),
            JdbcSupport.uuid(rs, "REVERSAL_OF"));

    private static final String SELECT = """
            SELECT e.POSTED_AT, e.TRANSFER_ID, e.SIDE, e.AMOUNT, e.BALANCE_AFTER, c.ACCOUNT_NUMBER AS COUNTERPARTY,
                   t.REVERSAL_OF
              FROM LEDGER_ENTRIES e
              JOIN TRANSFERS t ON t.TRANSFER_ID = e.TRANSFER_ID
              JOIN ACCOUNTS c ON c.ACCOUNT_ID = CASE e.SIDE WHEN 'DEBIT' THEN t.DESTINATION_ACCOUNT_ID
                                                            ELSE t.SOURCE_ACCOUNT_ID END
            """;

    private final NamedParameterJdbcTemplate jdbc;

    public StatementRepository(NamedParameterJdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    /** Entries in [start, end), oldest first, at most {@code limit}. Ask for one more than allowed to detect excess. */
    public List<EntryRow> entries(UUID accountId, OffsetDateTime start, OffsetDateTime end, int limit) {
        var p = JdbcSupport.id(JdbcSupport.params(), "a", accountId)
                .addValue("start", start).addValue("end", end).addValue("limit", limit);
        return jdbc.query(SELECT + " WHERE e.ACCOUNT_ID = :a AND e.POSTED_AT >= :start AND e.POSTED_AT < :end"
                + " ORDER BY e.POSTED_AT, e.ENTRY_ID FETCH FIRST :limit ROWS ONLY", p, ROW);
    }

    /** The ledger balance after the last entry before {@code start}; empty if the account had none. */
    public Optional<BigDecimal> balanceBefore(UUID accountId, OffsetDateTime start) {
        var p = JdbcSupport.id(JdbcSupport.params(), "a", accountId).addValue("start", start);
        return jdbc.query("SELECT BALANCE_AFTER FROM LEDGER_ENTRIES WHERE ACCOUNT_ID = :a AND POSTED_AT < :start "
                        + "ORDER BY POSTED_AT DESC, ENTRY_ID DESC FETCH FIRST 1 ROW ONLY", p,
                (rs, i) -> rs.getBigDecimal(1)).stream().findFirst();
    }

    /** The first entry at or after {@code start}, for an account whose opening balance predates its ledger. */
    public Optional<EntryRow> firstFrom(UUID accountId, OffsetDateTime start) {
        var p = JdbcSupport.id(JdbcSupport.params(), "a", accountId).addValue("start", start);
        return jdbc.query(SELECT + " WHERE e.ACCOUNT_ID = :a AND e.POSTED_AT >= :start"
                + " ORDER BY e.POSTED_AT, e.ENTRY_ID FETCH FIRST 1 ROW ONLY", p, ROW).stream().findFirst();
    }
}
