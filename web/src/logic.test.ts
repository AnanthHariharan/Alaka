import { describe, expect, it } from "vitest";
import { pctText } from "./pages/Accuracy";
import { budgetChanges } from "./pages/Budgets";
import { seriesRows } from "./pages/NetWorth";
import { monthTotal, pivotSpending } from "./pages/Spending";
import type { MonthSummary, NetWorthPoint } from "./types";

const month = (m: string, by: Record<string, [number, number, number, number]>): MonthSummary => ({
  month: m, gross: 0, refunds: 0, net: 0, income: 0, reimbursements: 0, reimbursements_unallocated: 0, net_of_reimbursements: 0,
  unresolved: { count: 0, spending_cents: 0 },
  by_category: Object.fromEntries(Object.entries(by).map(([c, [gross, refunds, net, reimbursed]]) => [c, { gross, refunds, net, reimbursed, net_of_reimbursed: net - reimbursed }])),
});

describe("pivotSpending", () => {
  const months = [month("2026-01", { food: [10000, 0, 10000, 0], housing: [50000, 0, 50000, 0] }), month("2026-02", { food: [20000, 5000, 15000, 2000] })];

  it("orders categories by total spend, biggest first", () => expect(pivotSpending(months, "gross").categories).toEqual(["housing", "food"]));
  it("uses the chosen basis and converts cents to dollars for display", () => {
    expect(pivotSpending(months, "gross").rows[1]).toEqual({ month: "2026-02", food: 200 });
    expect(pivotSpending(months, "net").rows[1]).toEqual({ month: "2026-02", food: 150 });
    expect(pivotSpending(months, "net_of_reimbursed").rows[1]).toEqual({ month: "2026-02", food: 130 });
  });
  it("monthTotal picks the matching field", () => {
    const m = { ...months[0]!, gross: 1, net: 2, net_of_reimbursements: 3 };
    expect([monthTotal(m, "gross"), monthTotal(m, "net"), monthTotal(m, "net_of_reimbursed")]).toEqual([1, 2, 3]);
  });
});

describe("seriesRows", () => {
  it("keeps a missing class as null (so its line starts later) and converts to dollars", () => {
    const pts: NetWorthPoint[] = [
      { date: "2026-03-31", by_class: { cash: 6000000, investment: null, retirement: null, hsa: null, credit: -2000000 }, total: 4000000, complete: false },
      { date: "2026-10-05", by_class: { cash: 976975, investment: 1275203, retirement: 3247042, hsa: 320051, credit: -249942 }, total: 0, complete: true },
    ];
    const rows = seriesRows(pts);
    expect(rows[0]).toMatchObject({ date: "2026-03-31", cash: 60000, investment: null, credit: -20000 });
    expect(rows[1]).toMatchObject({ investment: 12752.03, credit: -2499.42 });
  });
});

describe("budgetChanges", () => {
  const current = { housing: 150000, food_and_drink: 60000 };
  it("sends only what changed", () => {
    const { puts, errors } = budgetChanges(current, { housing: "1500.00", food_and_drink: "650", shopping: "" });
    expect(puts).toEqual([{ category: "food_and_drink", monthly: "650.00" }]);
    expect(errors).toEqual({});
  });
  it("blank removes an existing budget", () => expect(budgetChanges(current, { housing: "" }).puts).toEqual([{ category: "housing", monthly: null }]));
  it("normalises amounts the way the server parses them", () => expect(budgetChanges({}, { travel: "$1,250.5" }).puts).toEqual([{ category: "travel", monthly: "1250.50" }]));
  it("reports invalid text and does not send it", () => {
    const { puts, errors } = budgetChanges(current, { housing: "lots", shopping: "-5", other: "12.345" });
    expect(puts).toEqual([]);
    expect(Object.keys(errors).sort()).toEqual(["housing", "other", "shopping"]);
  });
  it("treats unchanged formatting as unchanged", () => expect(budgetChanges(current, { housing: " 1500.00 " }).puts).toEqual([]));
});

describe("pctText", () => {
  it("formats accuracy and handles bands with no labels", () => {
    expect(pctText({ n: 3, correct: 2, accuracy: 0.6667 })).toBe("66.7%");
    expect(pctText({ n: 0, correct: 0, accuracy: null })).toBe("–");
  });
});
