import { describe, expect, it } from "vitest";
import type { Statement } from "../../api/types";
import { describeLine, statementCsv, statementFileName } from "./csv";

const statement: Statement = {
  accountId: "ACC1001",
  currency: "USD",
  from: "2026-10-01",
  to: "2026-10-31",
  timeZone: "UTC",
  periodStart: "2026-10-01T00:00:00.000Z",
  periodEnd: "2026-11-01T00:00:00.000Z",
  openingBalance: "1000.00",
  closingBalance: "1225.00",
  totalCredits: "250.00",
  totalDebits: "25.00",
  creditCount: 1,
  debitCount: 1,
  generatedAt: "2026-11-01T09:00:00.000Z",
  lines: [
    { postedAt: "2026-10-03T10:15:30.123Z", transferId: "t1", direction: "CREDIT", amount: "250.00", balanceAfter: "1250.00",
      counterpartyAccountId: "ACC2001", reversalOf: null },
    { postedAt: "2026-10-09T16:02:11.004Z", transferId: "t2", direction: "DEBIT", amount: "25.00", balanceAfter: "1225.00",
      counterpartyAccountId: "=HYPERLINK(1)", reversalOf: "t0" },
  ],
};

describe("statement CSV", () => {
  it("has a header and one quoted row per line, with money in and out in separate columns", () => {
    const rows = statementCsv(statement).trimEnd().split("\r\n");
    expect(rows[0]).toBe('"Date","Description","Money in","Money out","Balance","Currency","Transfer ID"');
    expect(rows[1]).toBe('"2026-10-03T10:15:30.123Z","Transfer from •••• 2001","250.00","","1250.00","USD","t1"');
    expect(rows).toHaveLength(3);
  });

  it("masks counterparties and never lets a cell start a formula", () => {
    const csv = statementCsv(statement);
    expect(csv).not.toContain("ACC2001");
    expect(describeLine(statement.lines[1])).toBe("Reversal: Transfer to •••• K(1)");
    const hostile = statementCsv({ ...statement, lines: [{ ...statement.lines[0], transferId: '=cmd|"x"' }] });
    expect(hostile).toContain(`"'=cmd|""x"""`);
  });

  it("names the file by the last four digits and the period", () => {
    expect(statementFileName(statement)).toBe("statement-1001-2026-10-01-to-2026-10-31.csv");
  });
});
