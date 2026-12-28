import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import type { Statement } from "../../api/types";
import { useAccounts } from "../../hooks/useAccounts";
import { useStatement } from "../../hooks/useStatement";
import { CurrencyDisplay } from "../../components/CurrencyDisplay";
import { EmptyState } from "../../components/EmptyState";
import { ErrorPanel } from "../../components/ErrorPanel";
import { MaskedAccountNumber } from "../../components/MaskedAccountNumber";
import { Skeleton } from "../../components/Skeleton";
import { describeLine, downloadCsv } from "./csv";
import { PRESETS, isoDate, periodError, presetPeriod, type PresetId } from "./period";

/**
 * The chosen account and period live in the URL (?account=&from=&to=), so a statement can be bookmarked and
 * reloaded. A link with only ?account= (from the account page) opens this month.
 */
export function StatementsPage() {
  const [params, setParams] = useSearchParams();
  const accounts = useAccounts().data?.accounts ?? [];
  const today = isoDate(new Date());
  const initial = presetPeriod("this-month", new Date());

  const [accountId, setAccountId] = useState(params.get("account") ?? "");
  const [from, setFrom] = useState(params.get("from") ?? initial.from);
  const [to, setTo] = useState(params.get("to") ?? initial.to);
  const [error, setError] = useState<string | null>(null);

  const requested = params.get("account")
    ? { accountId: params.get("account")!, from: params.get("from") ?? initial.from, to: params.get("to") ?? initial.to }
    : null;
  const valid = requested && periodError(requested, today) === null ? requested : null;
  const statement = useStatement(valid);
  const selectedAccount = accountId || accounts[0]?.accountId || "";

  function view(next: { from: string; to: string } = { from, to }) {
    const problem = !selectedAccount ? "Choose an account." : periodError(next, today);
    setError(problem);
    if (problem) return;
    setParams({ account: selectedAccount, from: next.from, to: next.to });
  }

  function preset(id: PresetId) {
    const p = presetPeriod(id, new Date());
    setFrom(p.from);
    setTo(p.to);
    view(p);
  }

  return (
    <div className="stack" style={{ gap: "var(--space-3)" }}>
      <div className="stack stack--tight no-print">
        <h1 className="page-title">Statements</h1>
        <p className="metadata">Money that moved in and out of an account over a period, with the running balance.</p>
      </div>

      <form
        className="card stack no-print"
        aria-label="Choose a statement"
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          view();
        }}
      >
        <div className="row" style={{ gap: "var(--space-2)", flexWrap: "wrap", alignItems: "flex-end" }}>
          <div className="field" style={{ minWidth: 180 }}>
            <label htmlFor="statement-account">Account</label>
            <select
              id="statement-account"
              className="select"
              value={selectedAccount}
              onChange={(e) => setAccountId(e.target.value)}
            >
              {accounts.map((a) => (
                <option key={a.accountId} value={a.accountId}>
                  {`•••• ${a.accountId.slice(-4)}`}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="statement-from">From</label>
            <input id="statement-from" className="input" type="date" value={from} max={today}
              onChange={(e) => setFrom(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="statement-to">To</label>
            <input id="statement-to" className="input" type="date" value={to} max={today}
              onChange={(e) => setTo(e.target.value)} />
          </div>
          <button type="submit" className="btn btn--primary">
            View statement
          </button>
        </div>
        <div className="row" style={{ gap: "var(--space-1)", flexWrap: "wrap" }} role="group" aria-label="Quick periods">
          {PRESETS.map((p) => (
            <button key={p.id} type="button" className="btn btn--ghost" onClick={() => preset(p.id)}>
              {p.label}
            </button>
          ))}
        </div>
        {error && (
          <span className="field__error" role="alert">
            {error}
          </span>
        )}
      </form>

      {statement.isLoading && <Skeleton height="260px" />}
      {statement.isError && <ErrorPanel error={statement.error} onRetry={() => statement.refetch()} />}
      {statement.isSuccess && <StatementView statement={statement.data} />}
    </div>
  );
}

function StatementView({ statement: s }: { statement: Statement }) {
  const fmtDate = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString();
  return (
    <section className="stack" aria-labelledby="statement-heading">
      <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: "var(--space-2)" }}>
        <div className="stack stack--tight">
          <h2 id="statement-heading" className="section-title">
            Statement for <MaskedAccountNumber accountId={s.accountId} />
          </h2>
          <span className="metadata">
            {fmtDate(s.from)} – {fmtDate(s.to)} · dates in {s.timeZone} · generated{" "}
            {new Date(s.generatedAt).toLocaleString()}
          </span>
        </div>
        <div className="row no-print" style={{ gap: "var(--space-1)" }}>
          <button type="button" className="btn btn--secondary" onClick={() => downloadCsv(s)}>
            Download CSV
          </button>
          <button type="button" className="btn btn--secondary" onClick={() => window.print()}>
            Print
          </button>
        </div>
      </div>

      <dl className="grid-cards statement-summary" aria-label="Summary">
        <Figure label="Opening balance" amount={s.openingBalance} currency={s.currency} />
        <Figure label={`Money in (${s.creditCount})`} amount={s.totalCredits} currency={s.currency} />
        <Figure label={`Money out (${s.debitCount})`} amount={s.totalDebits} currency={s.currency} />
        <Figure label="Closing balance" amount={s.closingBalance} currency={s.currency} />
      </dl>

      {s.lines.length === 0 ? (
        <EmptyState title="No money moved in this period" description="The balance stayed the same throughout." />
      ) : (
        <div className="table-wrap">
          <table className="data-table statement-table">
            <caption className="visually-hidden">Statement entries, oldest first</caption>
            <thead>
              <tr>
                <th scope="col">Date</th>
                <th scope="col">Description</th>
                <th scope="col" className="num">Money in</th>
                <th scope="col" className="num">Money out</th>
                <th scope="col" className="num">Balance</th>
              </tr>
            </thead>
            <tbody>
              {s.lines.map((l) => (
                <tr key={`${l.transferId}-${l.direction}`}>
                  <td>{new Date(l.postedAt).toLocaleString()}</td>
                  <td>
                    <Link to={`/transfers/${encodeURIComponent(l.transferId)}`}>{describeLine(l)}</Link>
                  </td>
                  <td className="num">{l.direction === "CREDIT" && <CurrencyDisplay amount={l.amount} currency={s.currency} />}</td>
                  <td className="num">{l.direction === "DEBIT" && <CurrencyDisplay amount={l.amount} currency={s.currency} />}</td>
                  <td className="num">
                    <CurrencyDisplay amount={l.balanceAfter} currency={s.currency} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="metadata">
        Only transfers that were posted appear here. A transfer waiting for review, rejected or cancelled moved no
        money.
      </p>
    </section>
  );
}

function Figure({ label, amount, currency }: { label: string; amount: string; currency: string }) {
  return (
    <div className="card stack stack--tight">
      <dt className="metadata">{label}</dt>
      <dd style={{ margin: 0 }} className="card-title">
        <CurrencyDisplay amount={amount} currency={currency} />
      </dd>
    </div>
  );
}
