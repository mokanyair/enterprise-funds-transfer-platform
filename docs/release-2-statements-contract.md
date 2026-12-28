# Release 2 - Statements: API Contract & Design

Status: **DRAFT v1.4.0; decisions S1-S8 require review.** The recovered service, endpoint and UI are integrated for CI verification. No migration. Includes one posting fix that statements depend on (section 3).
Builds on the V1 ledger design (`docs/milestone-2-erd.md`, `LEDGER_ENTRIES` and `IX_LEDGER_ACCOUNT`, which was indexed "for statements").

Machine-readable contract: `application/funds-transfer-service/src/main/resources/openapi/statements/statements-v1.yaml`, wired into the root spec (v1.4.0). The integrated root and five domain specs must pass `scripts/openapi.sh lint` in CI.

## 1. Endpoint

`GET /accounts/{accountId}/statement?from=YYYY-MM-DD&to=YYYY-MM-DD` -> 200, `Cache-Control: no-store`

```
{"accountId":"ACC001","currency":"USD","from":"2026-10-01","to":"2026-10-31","timeZone":"UTC",
 "periodStart":"2026-10-01T00:00:00Z","periodEnd":"2026-11-01T00:00:00Z",
 "openingBalance":"1000.00","closingBalance":"1225.00","totalCredits":"250.00","totalDebits":"25.00",
 "creditCount":1,"debitCount":1,"generatedAt":"2026-10-19T09:00:00Z",
 "lines":[{"postedAt":"2026-10-03T10:15:30.123Z","transferId":"01928f4e-...","direction":"CREDIT",
           "amount":"250.00","balanceAfter":"1250.00","counterpartyAccountId":"ACC002","reversalOf":null}, ...]}
```

| Case | Answer |
|------|--------|
| Missing or malformed date, `from` after `to`, `to` in the future, more than 366 days | 400 `INVALID_REQUEST` |
| Account unknown or not the caller's | 404 `NOT_FOUND` (identical) |
| More than 5,000 entries in the range | 422 `STATEMENT_TOO_LARGE` (**new code**) |
| Ledger chain does not reconcile | 500 `INTERNAL_ERROR`, and an ERROR log line to alert on |

## 2. Decisions (approve or change)

| # | Decision | Why | Alternative |
|---|----------|-----|-------------|
| S1 | **On-demand statement for any date range, built from `LEDGER_ENTRIES`.** Posted money only: a transfer pending review, rejected or cancelled never posted and is not on it. No stored statement documents and no monthly statement run in v1. | The ledger is the record of money that moved; nothing new to store or keep in sync. | Monthly statements generated and stored (immutable documents, notifications "your statement is ready"): a table, a job and a retention rule. |
| S2 | **`from` and `to` are inclusive calendar dates in one bank time zone** (`funds.statements.time-zone`, default `UTC`), returned in the response. Range at most 366 days; `to` not in the future. | One rule for every customer; the response says which zone so nobody guesses. 366 covers a leap year. | Customer's own zone per request: friendlier at day edges, but two customers would see different "October" figures. |
| S3 | **One consistent snapshot, and a chain check.** Financial statement reads run in one `SERIALIZABLE` read-only transaction, after account visibility is checked. The opening balance is the `BALANCE_AFTER` of the last entry before the period; every line must continue that chain, or the service answers 500 rather than show wrong figures. | A statement is a financial document: totals, lines and balances must agree with each other and with the ledger. | Recompute balances from sums only: always answers, but can show a figure the ledger does not hold. |
| S4 | **Line fields:** time, transfer ID, direction, amount, balance after, counterparty account, reversal link. No transfer reference text. | Same exposure as `GET /accounts/{id}/transfers` (which already returns both account numbers and no reference). The UI masks counterparties. | Include the reference: it is customer free text the API has never returned. |
| S5 | **No paging inside a statement; at most 5,000 lines** (`funds.statements.max-lines`), else 422 `STATEMENT_TOO_LARGE`. | Totals and the chain need the whole period; 5,000 lines is far beyond a normal personal account's year. | Paged lines with totals in a header: needed for business accounts. |
| S6 | **JSON only from the server.** The UI offers a CSV download (built in the browser, counterparties masked, formula injection blocked) and a print layout (browser "Save as PDF"). | No PDF library or document storage on the server. | Server-rendered PDF: consistent branding, needed if statements must be emailed or stored. |
| S7 | **Visibility as account history:** the owning customer, or an operator; operator reads are audited (`OPERATOR_READ_STATEMENT`, period in the detail). Customer reads are not audited. | Matches balance and history exactly. | Audit customer downloads too. |
| S8 | **Frozen and closed accounts still have statements.** | Customers need records of accounts they can no longer use. | None proposed. |

## 3. Posting fix that statements rely on

Testing found that the ledger's `POSTED_AT` was taken from the application clock **before** the posting locks. Two concurrent transfers on one account could therefore be stored with timestamps in the opposite order to their balance chain, so an ordered list of entries would not chain. With the old code, a test of 12 concurrent senders to one account broke the chain in **3 of 3 runs**.

Fix: `LedgerRepository.insert` now stamps `POSTED_AT` with the database's `SYSTIMESTAMP`, while the balance-row locks are held. Postings to one account are serialised by that lock, so `POSTED_AT` order is chain order, on any number of app instances (one database clock). The same test passes **3 of 3** with the fix. Nothing else changes: limit windows still use the application clock, and nothing reads `POSTED_AT` except limits and statements.

Rows written before the fix, including existing TEST and UAT data, may be out of order. A broken chain returns 500 by S3. Check representative historical statements before acceptance; do not repair an immutable ledger by rewriting rows.

## 4. UI

- `/statements` (desktop sidebar; on a phone, from the account page's **Statements** button): account, From/To dates, quick periods (This month, Last month, Last 3 months). The choice lives in the URL, so a statement can be bookmarked; `?account=` alone opens this month.
- Summary (opening, money in with count, money out with count, closing), then the entries oldest first with money in, money out and running balance; each entry links to its transfer.
- **Download CSV** and **Print** (the print layout hides navigation, forms and buttons).
- Client validation mirrors the server (S2). MSW mocks implement the endpoint from the mock transfers.

## 5. Historical verification (recovered branch, 2026-10-19; not current CI evidence)

| Check | Result |
|-------|--------|
| `scripts/openapi.sh lint` | 8/8 specs valid |
| Unit + web layer (`StatementServiceTest` 12, `StatementsWebLayerTest` 5) | Pass; whole suite 190 |
| `StatementIT` on disposable Oracle Free 23.26, app as `FUNDS_APP` | 6/6: both sides reconcile with the balance table; opening balance across a period boundary and over a quiet period; pending-review transfer absent; 12 concurrent senders still chain; operator read audited; range read is `INDEX RANGE SCAN IX_LEDGER_ACCOUNT` |
| Whole service suite | 190 unit + 43 IT pass, including `EventPipelineIT` with a real Kafka broker |
| UI (`period` 9, `csv` 3, `StatementsPage` 9) | Pass; whole suite 115; `npm run build` OK |

Required before acceptance of this integrated revision: Jenkins must verify the complete backend, frontend and OpenAPI suites, including the new Oracle integration tests and concurrency test. Perform TEST and UAT statement-specific acceptance (own account, inaccessible account, inclusive period, totals and running balance, CSV, print and historical ledger chain); do not equate the existing 14 transfer checks with Statements acceptance. Screen and print layout were not verified in a real browser on the old branch.

## 6. Not in this change

- Stored monthly statements, "statement ready" notifications, server PDF (S1, S6 alternatives).
- Paged statements for high-volume accounts (S5).
- Interest, fees or holds: V1 has none, so the ledger holds transfers only.
