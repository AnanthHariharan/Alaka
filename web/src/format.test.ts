import { describe, expect, it } from "vitest";
import { centsToInput, currentMonth, formatCents, formatPct, parseDollars, recentMonths, titleCase } from "./format";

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
