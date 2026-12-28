import type { Statement, StatementLine } from "../../api/types";
import { maskAccountId } from "../../lib/format";

export function describeLine(line: StatementLine): string {
  const counterparty = maskAccountId(line.counterpartyAccountId);
  const what = line.direction === "CREDIT" ? `Transfer from ${counterparty}` : `Transfer to ${counterparty}`;
  return line.reversalOf ? `Reversal: ${what}` : what;
}

const NUMBER = /^-?\d+(\.\d+)?$/;

/**
 * One CSV field. Always quoted; a text value a spreadsheet would run as a formula (= + - @, tab, CR) is prefixed
 * with an apostrophe (CSV injection). Plain numbers are left as they are so they stay numeric.
 */
function field(value: string): string {
  const safe = !NUMBER.test(value) && /^[=+\-@\t\r]/.test(value) ? `'${value}` : value;
  return `"${safe.replace(/"/g, '""')}"`;
}

/**
 * The lines as a table: one header row, then one row per entry, oldest first. Money in and money out are separate
 * columns so the file sums cleanly. Counterparties are masked to the last four, as on screen.
 */
export function statementCsv(s: Statement): string {
  const rows: string[][] = [["Date", "Description", "Money in", "Money out", "Balance", "Currency", "Transfer ID"]];
  for (const l of s.lines) {
    rows.push([
      l.postedAt,
      describeLine(l),
      l.direction === "CREDIT" ? l.amount : "",
      l.direction === "DEBIT" ? l.amount : "",
      l.balanceAfter,
      s.currency,
      l.transferId,
    ]);
  }
  return rows.map((r) => r.map(field).join(",")).join("\r\n") + "\r\n";
}

export function statementFileName(s: Statement): string {
  return `statement-${s.accountId.slice(-4)}-${s.from}-to-${s.to}.csv`;
}

/** Hands the file to the browser. Nothing leaves the device. */
export function downloadCsv(s: Statement): void {
  const url = URL.createObjectURL(new Blob([statementCsv(s)], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = statementFileName(s);
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
