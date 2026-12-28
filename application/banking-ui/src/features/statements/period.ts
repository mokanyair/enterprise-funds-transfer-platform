/** Mirrors funds.statements.max-days (decision S2). */
export const STATEMENT_MAX_DAYS = 366;

/** Local calendar date as YYYY-MM-DD (not toISOString, which would shift to UTC). */
export function isoDate(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

export interface Period {
  from: string;
  to: string;
}

export type PresetId = "this-month" | "last-month" | "last-3-months";

export const PRESETS: { id: PresetId; label: string }[] = [
  { id: "this-month", label: "This month" },
  { id: "last-month", label: "Last month" },
  { id: "last-3-months", label: "Last 3 months" },
];

export function presetPeriod(id: PresetId, today: Date): Period {
  const y = today.getFullYear();
  const m = today.getMonth();
  switch (id) {
    case "this-month":
      return { from: isoDate(new Date(y, m, 1)), to: isoDate(today) };
    case "last-month":
      return { from: isoDate(new Date(y, m - 1, 1)), to: isoDate(new Date(y, m, 0)) };
    case "last-3-months":
      return { from: isoDate(new Date(y, m - 2, 1)), to: isoDate(today) };
  }
}

function days(from: string, to: string): number {
  return Math.round((Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) / 86_400_000) + 1;
}

const DATE = /^\d{4}-\d{2}-\d{2}$/;

/** Same rules as StatementService.validateRange; null when the period may be requested. */
export function periodError({ from, to }: Period, today: string): string | null {
  if (!DATE.test(from) || !DATE.test(to) || Number.isNaN(Date.parse(from)) || Number.isNaN(Date.parse(to))) {
    return "Choose a start and an end date.";
  }
  if (from > to) return "The start date must be on or before the end date.";
  if (to > today) return "The end date can't be in the future.";
  if (days(from, to) > STATEMENT_MAX_DAYS) return `Choose a period of at most ${STATEMENT_MAX_DAYS} days.`;
  return null;
}
