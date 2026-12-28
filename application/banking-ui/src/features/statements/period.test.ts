import { describe, expect, it } from "vitest";
import { isoDate, periodError, presetPeriod } from "./period";

describe("presetPeriod", () => {
  const today = new Date(2026, 9, 19); // 19 Oct 2026, local

  it("this month runs from the 1st to today", () => {
    expect(presetPeriod("this-month", today)).toEqual({ from: "2026-10-01", to: "2026-10-19" });
  });

  it("last month is the whole previous calendar month, across a year boundary too", () => {
    expect(presetPeriod("last-month", today)).toEqual({ from: "2026-09-01", to: "2026-09-30" });
    expect(presetPeriod("last-month", new Date(2026, 0, 5))).toEqual({ from: "2025-12-01", to: "2025-12-31" });
  });

  it("last 3 months starts on the 1st two months back", () => {
    expect(presetPeriod("last-3-months", today)).toEqual({ from: "2026-08-01", to: "2026-10-19" });
  });

  it("formats local dates without shifting to UTC", () => {
    expect(isoDate(new Date(2026, 9, 1, 23, 30))).toBe("2026-10-01");
  });
});

describe("periodError", () => {
  const today = "2026-10-19";
  it.each([
    [{ from: "", to: "2026-10-01" }, "Choose a start and an end date."],
    [{ from: "2026-10-05", to: "2026-10-01" }, "The start date must be on or before the end date."],
    [{ from: "2026-10-01", to: "2026-10-20" }, "The end date can't be in the future."],
    [{ from: "2025-10-18", to: "2026-10-19" }, "Choose a period of at most 366 days."],
  ])("rejects %j", (period, message) => {
    expect(periodError(period, today)).toBe(message);
  });

  it("allows exactly 366 days ending today", () => {
    expect(periodError({ from: "2025-10-19", to: "2026-10-19" }, today)).toBeNull();
  });
});
