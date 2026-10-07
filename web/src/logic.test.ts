import { describe, expect, it } from "vitest";
import { pctText } from "./pages/Accuracy";
import { budgetChanges } from "./pages/Budgets";
import { seriesRows } from "./pages/NetWorth";
import { categoryRows, monthChange, paceText, samePointLastMonth } from "./pages/Overview";
import { groupItems, questionText, whyText } from "./pages/Review";
import { monthTotal, pivotSpending } from "./pages/Spending";
import type { MonthSummary, NetWorthPoint, ReviewItem } from "./types";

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

describe("Overview helpers", () => {
  it("compares with the same days of last month, clamped to its length", () => {
    expect(samePointLastMonth("2026-10-07")).toEqual({ start: "2026-09-01", end: "2026-09-07" });
    expect(samePointLastMonth("2026-03-31")).toEqual({ start: "2026-02-01", end: "2026-02-28" });
    expect(samePointLastMonth("2026-01-15")).toEqual({ start: "2025-12-01", end: "2025-12-15" });
  });
  it("describes budget pace in words", () => {
    expect(paceText(104000, 360000, 7, 31)).toBe("About $227 ahead of an even pace.");
    expect(paceText(50000, 360000, 7, 31)).toBe("About $313 under an even pace.");
    expect(paceText(81300, 360000, 7, 31)).toBe("Right on an even pace.");
  });
  it("measures net worth change over about a month, from complete points only", () => {
    const p = (date: string, total: number, complete = true) => ({ date, total, complete, by_class: {} as never });
    expect(monthChange([p("2026-08-01", 1, false), p("2026-09-05", 100), p("2026-09-20", 150), p("2026-10-05", 300)])).toEqual({ delta: 200, since: "2026-09-05" });
    expect(monthChange([p("2026-10-01", 100), p("2026-10-05", 300)])).toBeNull();
  });
  it("ranks categories and diffs against last month", () => {
    const m = (cats: Record<string, number>) => ({ by_category: Object.fromEntries(Object.entries(cats).map(([k, v]) => [k, { net: v }])) }) as never;
    expect(categoryRows(m({ food: 500, shop: 900, none: 0 }), m({ food: 700 }))).toEqual([
      { category: "shop", cents: 900, change: 900 }, { category: "food", cents: 500, change: -200 }]);
  });
});

describe("Inbox helpers", () => {
  const it0 = (s: Partial<ReviewItem["suggestion"]> = {}, over: Partial<ReviewItem> = {}): ReviewItem => ({
    id: 1, date: "2026-10-03", merchant: "Amazon", description: "", amount_cents: -100, amount: "-$1.00", account: "x", plaid_category: null, always_ask_merchant: false,
    suggestion: { flow_type: "spending", category: "shopping", flow_type_conf: 0.95, category_conf: 0.95, tags: {}, source: "jev", status: "flagged", reason: null, ...s }, ...over });
  it("groups consecutive charges from one merchant with the same suggestion", () => {
    const g = groupItems([it0(), it0({}, { id: 2 }), it0({ category: "food_and_drink" }, { id: 3 }), it0({}, { id: 4, merchant: "Lyft" })]);
    expect(g.map((x) => x.items.map((i) => i.id))).toEqual([[1, 2], [3], [4]]);
  });
  it("asks in plain words", () => {
    expect(questionText(it0())).toBe("Shopping?");
    expect(questionText(it0({ category: "other" }))).toBe("What was this for?");
    expect(questionText(it0({ flow_type: "internal_transfer", category: null }))).toBe("Moving my own money?");
  });
  it("explains why without numbers", () => {
    expect(whyText(it0())).toMatch(/very likely right/i);
    expect(whyText(it0({ category_conf: 0.75 }))).toMatch(/probably right/i);
    expect(whyText(it0({ tags: { is_reimbursable: true } }))).toMatch(/work expense/i);
    expect(whyText(it0({}, { always_ask_merchant: true }))).toMatch(/always gets a quick check/i);
  });
});
