import { describe, expect, it } from "vitest";
import { monthEnd, monthLabel, shiftMonth } from "./format";
import { pctText } from "./pages/Accuracy";
import { categoryRows, monthChange, paceText, samePointLastMonth } from "./pages/Overview";
import { groupItems, questionText, whyText } from "./pages/Review";
import { budgetStatus } from "./pages/cashflow/Budgets";
import { flowStats } from "./pages/cashflow/InOut";
import { comparisonRange, spendRows } from "./pages/cashflow/Spending";
import { connections, inRange } from "./pages/Wealth";
import type { AccountRow, BudgetRow, CashflowRow, MonthSummary, ReviewItem } from "./types";

const month = (m: string, by: Record<string, [number, number, number, number]>): MonthSummary => ({
  month: m, gross: 0, refunds: 0, net: 0, income: 0, reimbursements: 0, reimbursements_unallocated: 0, net_of_reimbursements: 0,
  unresolved: { count: 0, spending_cents: 0 },
  by_category: Object.fromEntries(Object.entries(by).map(([c, [gross, refunds, net, reimbursed]]) => [c, { gross, refunds, net, reimbursed, net_of_reimbursed: net - reimbursed }])),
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

describe("Cash flow helpers", () => {
  it("compares a month in progress with the same days of last month, and a past month with the whole previous one", () => {
    expect(comparisonRange("2026-10", "2026-10-07")).toEqual({ start: "2026-09-01", end: "2026-09-07", label: "vs. Sep 1–7" });
    expect(comparisonRange("2026-09", "2026-10-07")).toEqual({ start: "2026-08-01", end: "2026-08-31", label: "vs. August" });
    expect(comparisonRange("2026-01", "2026-10-07").start).toBe("2025-12-01");
  });
  it("ranks categories on the chosen basis and leaves out unattributed money", () => {
    const rows = spendRows(month("2026-10", { food: [500, 0, 500, 100], shop: [900, 0, 900, 0], "(unattributed)": [50, 0, 50, 0] }),
                           month("2026-09", { food: [300, 0, 300, 0] }), "net_of_reimbursed");
    expect(rows).toEqual([{ category: "shop", cents: 900, before: 0 }, { category: "food", cents: 400, before: 300 }]);
  });
  it("says where a budget stands in words", () => {
    const r = (over: Partial<BudgetRow>): BudgetRow => ({ category: "food", budget: 70000, spent: 21500, remaining: 48500, pct: 30.7, projected: 60000, over: false, projected_over: false, ...over });
    expect(budgetStatus(r({}), true)).toEqual({ text: "On pace · $485 left", tone: "pos" });
    expect(budgetStatus(r({ projected: 111000, projected_over: true }), true)).toEqual({ text: "Heading $410 over", tone: "up" });
    expect(budgetStatus(r({ spent: 73000, over: true }), true)).toEqual({ text: "$30 over", tone: "neg" });
    expect(budgetStatus(r({ spent: 50000 }), false)).toEqual({ text: "$200 left over", tone: "pos" });
    expect(budgetStatus(r({ budget: null }), true).text).toBe("No budget");
    expect(budgetStatus(r({ budget: 240000, spent: 240000, projected: 1062857, projected_over: true }), true)).toEqual({ text: "Used in full", tone: "muted" });
  });
  it("averages whole months only", () => {
    const row = (m: string, net: number): CashflowRow => ({ month: m, income: 800000, reimbursements: 0, spending: 800000 - net, net, unresolved_count: 0 });
    expect(flowStats([row("2026-08", 300000), row("2026-09", -100000), row("2026-10", 50000)], "2026-10")).toEqual({ months: 2, average: 100000, rate: 13 });
    expect(flowStats([row("2026-10", 50000)], "2026-10")).toEqual({ months: 0, average: null, rate: null });
  });
  it("adds and subtracts months across years", () => {
    expect(shiftMonth("2026-01", -1)).toBe("2025-12");
    expect(shiftMonth("2026-10", -5)).toBe("2026-05");
    expect(monthEnd("2026-02")).toBe("2026-02-28");
    expect(monthLabel("2026-10", new Date(2026, 9, 7))).toBe("October so far");
    expect(monthLabel("2026-09", new Date(2026, 9, 7))).toBe("September 2026");
  });
});

describe("Wealth helpers", () => {
  it("keeps the last N months of points, or all of them", () => {
    const pts = Array.from({ length: 20 }, (_, k) => ({ date: `d${k}`, total: k, complete: true, by_class: {} as never }));
    expect(inRange(pts, 3).map((p) => p.date)).toEqual(["d16", "d17", "d18", "d19"]);
    expect(inRange(pts, 0)).toHaveLength(20);
  });
  it("groups accounts into one connection per bank, plus the hand-entered ones", () => {
    const a = (over: Partial<AccountRow>): AccountRow => ({ id: 1, name: "x", mask: null, class: "cash", manual: false, institution: "Chase", item_id: 1, status: "healthy",
      last_synced_at: null, balance_cents: 0, as_of: null, stale: false, ...over });
    const c = connections([a({}), a({ id: 2 }), a({ id: 3, item_id: 2, institution: "Amex", status: "login_required" }), a({ id: 4, manual: true, item_id: null, institution: "Manual" })]);
    expect(c.linked).toEqual([{ institution: "Chase", status: "healthy", last: null, count: 2 }, { institution: "Amex", status: "login_required", last: null, count: 1 }]);
    expect(c.manual.map((x) => x.id)).toEqual([4]);
  });
});
