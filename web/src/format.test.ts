import { describe, expect, it } from "vitest";
import { centsToInput, currentMonth, daysBetween, formatCents, formatCompact, formatDay, formatPct, formatWeekday, formatWhole, label, parseDollars, recentMonths, timeAgo, titleCase } from "./format";

describe("formatCents", () => {
  it.each([
    [0, "$0.00"], [5, "$0.05"], [100, "$1.00"], [123456, "$1,234.56"], [-123456, "-$1,234.56"], [-1, "-$0.01"],
    [100_000_000, "$1,000,000.00"], [5_000_000_000, "$50,000,000.00"], [99, "$0.99"],
  ])("%i -> %s", (cents, out) => expect(formatCents(cents)).toBe(out));

  it("shows a dash for missing values", () => {
    expect(formatCents(null)).toBe("–");
    expect(formatCents(undefined)).toBe("–");
  });
});

describe("parseDollars", () => {
  it.each([
    ["0", 0], ["12", 1200], ["12.5", 1250], ["12.05", 1205], ["0.07", 7], ["$1,234.56", 123456], ["1,234", 123400], ["  600  ", 60000],
    ["1,000,000.00", 100000000],
  ])("accepts %j -> %i cents", (s, c) => expect(parseDollars(s)).toBe(c));

  it.each(["", "abc", "-5", "12.345", "1,23", "1,2345", "$", ".5", "5.", "1e3", "12 34", "$$5", "0x10"])("rejects %j", (s) => expect(parseDollars(s)).toBeNull());

  it("never returns an unsafe integer", () => expect(parseDollars("99999999999999999999")).toBeNull());

  it("round-trips with centsToInput for many values (no floating point drift)", () => {
    for (let c = 0; c < 20000; c += 7) expect(parseDollars(centsToInput(c))).toBe(c);
    for (const c of [1, 10, 99, 100, 101, 12345, 99999999, 5_000_000_000]) expect(parseDollars(centsToInput(c))).toBe(c);
  });

  it("0.1 + 0.2 style sums are exact because everything stays in cents", () => {
    expect((parseDollars("0.10") ?? 0) + (parseDollars("0.20") ?? 0)).toBe(parseDollars("0.30"));
  });
});

describe("misc formatting", () => {
  it("formats percentages, titles and months", () => {
    expect(formatPct(26.666, 1)).toBe("26.7%");
    expect(formatPct(null)).toBe("–");
    expect(titleCase("food_and_drink")).toBe("Food and drink");
    expect(currentMonth(new Date(2026, 0, 31))).toBe("2026-01");
  });
  it("lists recent months across a year boundary, newest first", () => {
    expect(recentMonths(4, new Date(2026, 1, 15))).toEqual(["2026-02", "2026-01", "2025-12", "2025-11"]);
  });
});

describe("people-friendly formats", () => {
  it("rounds headline money", () => {
    expect(formatWhole(104049)).toBe("$1,040");
    expect(formatWhole(-276967)).toBe("-$2,770");
    expect(formatCompact(17679382)).toBe("$176.8k");
    expect(formatCompact(312000000)).toBe("$3.1M");
    expect(formatCompact(5000000)).toBe("$50k");
    expect(formatCompact(-361489)).toBe("-$3,615");
  });
  it("writes dates the way people say them", () => {
    expect(formatDay("2026-10-03")).toBe("Oct 3");
    expect(formatWeekday("2026-10-03")).toBe("Saturday, Oct 3");
    expect(daysBetween("2026-08-14", "2026-10-05")).toBe(52);
  });
  it("says how long ago a naive-UTC server timestamp was", () => {
    const now = new Date("2026-10-07T15:00:00Z");
    expect(timeAgo("2026-10-07T14:59:40", now)).toBe("just now");
    expect(timeAgo("2026-10-07T13:00:00", now)).toBe("2 hours ago");
    expect(timeAgo("2026-10-06T12:00:00", now)).toBe("yesterday");
    expect(timeAgo(null, now)).toBe("never");
  });
  it("names categories and flow types plainly", () => {
    expect(label("food_and_drink")).toBe("Food and drink");
    expect(label("internal_transfer")).toBe("Moving my own money");
    expect(label("travel")).toBe("Travel");
  });
});
