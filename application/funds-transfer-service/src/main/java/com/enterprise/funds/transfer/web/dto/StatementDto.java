package com.enterprise.funds.transfer.web.dto;

import java.time.Instant;
import java.time.LocalDate;
import java.util.List;

/** Response shape of openapi/statements/statements-v1.yaml. Money is a decimal string at the currency's scale. */
public record StatementDto(
        String accountId, String currency, LocalDate from, LocalDate to, String timeZone, Instant periodStart,
        Instant periodEnd, String openingBalance, String closingBalance, String totalCredits, String totalDebits,
        int creditCount, int debitCount, Instant generatedAt, List<Line> lines) {

    public record Line(Instant postedAt, String transferId, String direction, String amount, String balanceAfter,
                       String counterpartyAccountId, String reversalOf) {}
}
