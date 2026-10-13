import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { currentMonth } from "../format";
import { mockApi, renderPage } from "../test/helpers";
import type { ReviewItem } from "../types";
import Overview from "./Overview";
import Review from "./Review";
import Wealth from "./Wealth";

afterEach(() => vi.unstubAllGlobals());

const OPTIONS = { flow_types: ["spending", "income", "internal_transfer", "refund"], categories: ["housing", "food_and_drink", "shopping"] };
const item = (over: Partial<ReviewItem> = {}): ReviewItem => ({
  id: 7, date: "2026-09-16", merchant: "Amazon", description: "AMAZON MARKETPLACE", amount_cents: -2443, amount: "-$24.43", account: "Gold ··1003",
  plaid_category: "GENERAL_MERCHANDISE_ONLINE_MARKETPLACES", always_ask_merchant: true,
  suggestion: { flow_type: "spending", category: "shopping", flow_type_conf: 0.96, category_conf: 1.0, tags: {}, source: "jev", status: "needs_review", reason: null },
  ...over,
});
const reviewRoutes = (list: ReviewItem[]) => ({
  "GET /api/review/options": OPTIONS, "GET /api/review/count": { needs_review: list.length, flagged: 0, total: list.length },
  "GET /api/review/queue": list, "GET /api/review/audit": list,
});

describe("Review (Inbox)", () => {
  const saved = (calls: ReturnType<typeof mockApi>, path: string) => waitFor(() => expect(calls.find((c) => c.method === "POST" && c.path === path)).toBeTruthy());

  it("asks a plain question with a plain reason, no raw confidence numbers", async () => {
    mockApi(reviewRoutes([item()]));
    renderPage(<Review undoMs={0} />);
    const card = await screen.findByRole("article", { name: /amazon/i });
    expect(within(card).getByText("-$24.43")).toBeInTheDocument();
    expect(within(card).getByText("Shopping?")).toBeInTheDocument();
    expect(within(card).getByText(/amazon can be many different things/i)).toBeInTheDocument();
    expect(within(card).queryByText(/0\.96/)).not.toBeInTheDocument();
  });

  it("?tx= brings that transaction to the front (how the assistant opens one)", async () => {
    mockApi(reviewRoutes([item(), item({ id: 8, merchant: "Netflix", description: "NETFLIX.COM", amount_cents: -1549, amount: "-$15.49" })]));
    renderPage(<Review undoMs={0} />, "/review?tx=8");
    const card = await screen.findByRole("article", { name: /netflix/i });
    expect(card).toHaveAttribute("data-tx", "8");
    expect(screen.queryByRole("article", { name: /amazon/i })).not.toBeInTheDocument();
  });

  it("'Looks right' keeps the suggestion and posts to accept", async () => {
    const calls = mockApi({ ...reviewRoutes([item()]), "POST /api/review/7/accept": { ok: true, remaining: 0 } });
    renderPage(<Review undoMs={0} />);
    await userEvent.click(await screen.findByRole("button", { name: "Looks right" }));
    await saved(calls, "/api/review/7/accept");
    expect(await screen.findByText(/all sorted/i)).toBeInTheDocument();
  });

  it("picking another category, the work-expense tag and 'always' sends a correction", async () => {
    const calls = mockApi({ ...reviewRoutes([item()]), "POST /api/review/7/correct": { ok: true, rule_created: "Amazon", remaining: 0 } });
    renderPage(<Review undoMs={0} />);
    await userEvent.click(await screen.findByRole("button", { name: /housing/i }));
    await userEvent.click(screen.getByLabelText(/work expense/i));
    await userEvent.click(screen.getByLabelText(/always sort amazon/i));
    await userEvent.click(screen.getByRole("button", { name: "Save as Housing" }));
    await saved(calls, "/api/review/7/correct");
    expect(calls.find((c) => c.path === "/api/review/7/correct")?.body).toEqual({ flow_type: "spending", category: "housing", always: true, tags: { is_reimbursable: true } });
  });

  it("a non-spending answer sends no category and no tags", async () => {
    const calls = mockApi({ ...reviewRoutes([item()]), "POST /api/review/7/correct": { ok: true, rule_created: null, remaining: 0 } });
    renderPage(<Review undoMs={0} />);
    await userEvent.click(await screen.findByRole("button", { name: "Income" }));
    expect(screen.queryByLabelText(/work expense/i)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save as income" }));
    await saved(calls, "/api/review/7/correct");
    expect(calls.find((c) => c.path === "/api/review/7/correct")?.body).toEqual({ flow_type: "income", category: null, always: false, tags: null });
  });

  it("won't save spending until a category is chosen", async () => {
    mockApi(reviewRoutes([item({ suggestion: { ...item().suggestion, category: null } })]));
    renderPage(<Review undoMs={0} />);
    expect(await screen.findByRole("button", { name: "Pick a category" })).toBeDisabled();
    expect(screen.getByText("What was this for?")).toBeInTheDocument();
  });

  it("keyboard: a number picks a category and Enter saves", async () => {
    const calls = mockApi({ ...reviewRoutes([item()]), "POST /api/review/7/correct": { ok: true, rule_created: null, remaining: 0 } });
    renderPage(<Review undoMs={0} />);
    await screen.findByRole("article", { name: /amazon/i });
    await userEvent.keyboard("2");  // suggested category first, then config order: shopping, housing, food_and_drink
    expect(screen.getByRole("button", { name: /^2\s*housing$/i })).toHaveAttribute("aria-pressed", "true");
    await userEvent.keyboard("{Enter}");
    await saved(calls, "/api/review/7/correct");
  });

  it("holds the save during the undo window, and Undo cancels it", async () => {
    const calls = mockApi({ ...reviewRoutes([item()]), "POST /api/review/7/accept": { ok: true, remaining: 0 } });
    renderPage(<Review undoMs={60_000} />);
    await userEvent.click(await screen.findByRole("button", { name: "Looks right" }));
    expect(await screen.findByRole("status")).toHaveTextContent(/amazon saved as shopping/i);
    await userEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(await screen.findByRole("article", { name: /amazon/i })).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });

  it("answers repeated charges from one merchant together", async () => {
    const calls = mockApi({ ...reviewRoutes([item(), item({ id: 8, amount_cents: -1000, amount: "-$10.00" })]),
      "POST /api/review/7/accept": { ok: true, remaining: 1 }, "POST /api/review/8/accept": { ok: true, remaining: 0 } });
    renderPage(<Review undoMs={0} />);
    const card = await screen.findByRole("article", { name: /amazon/i });
    expect(within(card).getByText(/2 charges/)).toBeInTheDocument();
    await userEvent.click(within(card).getByRole("button", { name: "Looks right" }));
    await saved(calls, "/api/review/8/accept");
    await saved(calls, "/api/review/7/accept");
  });

  it("shows the server's message when saving fails and puts the item back", async () => {
    mockApi({ ...reviewRoutes([item()]), "POST /api/review/7/accept": { __status: 400, body: { detail: "spending needs a category: use correct()" } } });
    renderPage(<Review undoMs={0} />);
    await userEvent.click(await screen.findByRole("button", { name: "Looks right" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/needs a category/i);
    expect(await screen.findByRole("article", { name: /amazon/i })).toBeInTheDocument();
  });

  it("an empty queue says so and offers a spot-check", async () => {
    const calls = mockApi(reviewRoutes([]));
    renderPage(<Review undoMs={0} />);
    expect(await screen.findByText(/nothing waiting/i)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /spot-check past answers/i }));
    await waitFor(() => expect(calls.some((c) => c.path === "/api/review/audit")).toBe(true));
  });
});

describe("Overview", () => {
  const overview = (over = {}) => ({
    as_of: "2026-10-05", net_worth: { total: 5569329, by_class: { cash: 976975, investment: 1275203, retirement: 3247042, hsa: 320051, credit: -249942 }, missing: [], stale_manual: [] },
    month: { label: "2026-10", gross: 278014, net: 276967, net_of_reimbursements: 276967, income: 0, cash_flow: -276967, unresolved: { count: 3, spending_cents: 2394 } },
    budget: { total_budget: 0, spent_in_budgeted: 0, days_elapsed: 5, days_in_month: 31 }, review: { needs_review: 3, flagged: 0, total: 3 },
    last_sync: { status: "ok", finished_at: "2026-10-05T08:59:40", trigger: "cli" }, connections_needing_attention: [], ...over });
  const month = (m: string, cats: Record<string, number>) => ({ month: m, gross: 0, refunds: 0, net: 0, income: 0, reimbursements: 0, reimbursements_unallocated: 0, net_of_reimbursements: 0,
    unresolved: { count: 0, spending_cents: 0 }, by_category: Object.fromEntries(Object.entries(cats).map(([k, v]) => [k, { gross: v, refunds: 0, net: v, reimbursed: 0, net_of_reimbursed: v }])) });
  const routes = (over = {}) => ({
    "GET /api/insights/overview": overview(over), "GET /api/insights/unusual": [],
    "GET /api/insights/networth": { total: 0, by_class: {}, accounts: [], missing: [], stale_manual: [] }, "GET /api/insights/networth/series": [],
    "GET /api/insights/subscriptions": { subscriptions: [], active_monthly_cents: 0, active_yearly_cents: 0 },
    "GET /api/insights/spending": (c: { path: string }) => c && [month("2026-10", { food_and_drink: 41200, shopping: 35600 })],
  });

  it("leads with a rounded net worth and whole-dollar month figures", async () => {
    mockApi(routes());
    renderPage(<Overview />);
    expect(await screen.findByText("$55.7k")).toBeInTheDocument();
    expect(screen.getByText("$55.7k")).toHaveAttribute("title", "$55,693.29");
    expect(screen.getAllByText("$2,770")).toHaveLength(2);  // spent this month, and "out" under kept so far
    expect(screen.getByText("-$2,770")).toBeInTheDocument(); // kept so far
    expect(screen.getByText(/no budgets set yet/i)).toBeInTheDocument();
  });

  it("lists what needs attention as actions", async () => {
    mockApi(routes({ connections_needing_attention: [{ institution: "Chase", status: "login_required" }] }));
    renderPage(<Overview />);
    expect(await screen.findByRole("alert")).toHaveTextContent(/chase needs you to sign in again/i);
    expect(screen.getByText("Sort 3 new transactions")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Start" })).toHaveAttribute("href", "/review");
  });

  it("ranks this month's categories", async () => {
    mockApi(routes());
    renderPage(<Overview />);
    const food = await screen.findByRole("link", { name: /food and drink/i });
    expect(food).toHaveTextContent("$412");
  });

  it("shows a retry button when the API fails", async () => {
    mockApi({ "GET /api/insights/overview": { __status: 500, body: { detail: "boom" } } });
    renderPage(<Overview />);
    expect(await screen.findByRole("button", { name: /retry/i })).toBeInTheDocument();
    expect(screen.getByRole("alert")).not.toHaveTextContent(/boom/);
  });
});

const summary = (m: string, cats: Record<string, number>, over = {}) => ({ month: m, gross: 0, refunds: 4200, net: Object.values(cats).reduce((x, y) => x + y, 0), income: 0, reimbursements: 0,
  reimbursements_unallocated: 0, net_of_reimbursements: Object.values(cats).reduce((x, y) => x + y, 0), unresolved: { count: 0, spending_cents: 0 },
  by_category: Object.fromEntries(Object.entries(cats).map(([k, v]) => [k, { gross: v, refunds: 0, net: v, reimbursed: 0, net_of_reimbursed: v }])), ...over });
const acct = (over = {}) => ({ id: 1, name: "Total Checking", mask: "8112", class: "cash", manual: false, institution: "Chase", item_id: 1, status: "healthy",
  last_synced_at: "2026-10-05T08:59:40", balance_cents: 1843210, as_of: "2026-10-05", stale: false, ...over });
const nwOf = (accounts: unknown[]) => ({ total: 0, by_class: {}, accounts, missing: [], stale_manual: [] });

describe("Cash flow: Spending", () => {
  const routes = (extra = {}) => ({
    "GET /api/insights/networth": nwOf([acct()]), "GET /api/review/options": OPTIONS,
    "GET /api/insights/spending": () => [summary(currentMonth(), { food_and_drink: 41200, housing: 240000 })],
    "GET /api/insights/transactions": [{ id: 31, date: "2026-10-02", merchant: "Whole Foods", amount_cents: -21876, flow_type: "spending", category: "food_and_drink", account: "Freedom", status: "flagged", unusualness: 2.1 }],
    ...extra,
  });

  it("ranks categories and opens one to show its transactions", async () => {
    const calls = mockApi(routes());
    renderPage(<App />, "/cash-flow");
    const food = await screen.findByRole("button", { name: /food and drink/i });
    expect(food).toHaveTextContent("$412");
    await userEvent.click(food);
    expect(await screen.findByText("Whole Foods")).toBeInTheDocument();
    expect(screen.getByText(/still being sorted/i)).toBeInTheDocument();
    expect(calls.find((c) => c.path === "/api/insights/transactions")).toBeTruthy();
  });

  it("an address naming a transaction opens its category and marks the row (how the assistant shows one)", async () => {
    mockApi(routes());
    renderPage(<App />, "/cash-flow?category=food_and_drink&tx=31");
    const row = (await screen.findByText("Whole Foods")).closest("li");
    expect(row).toHaveClass("flash");
    expect(row).toHaveAttribute("data-tx", "31");
    expect(screen.getByRole("button", { name: /food and drink/i })).toHaveAttribute("aria-expanded", "true");
  });

  it("moving a transaction to another category sends a correction that keeps its tags", async () => {
    const calls = mockApi(routes({ "POST /api/review/31/correct": { ok: true, rule_created: null, remaining: 0 } }));
    renderPage(<App />, "/cash-flow");
    await userEvent.click(await screen.findByRole("button", { name: /food and drink/i }));
    await userEvent.selectOptions(await screen.findByLabelText("Category for Whole Foods"), "housing");
    await waitFor(() => expect(calls.find((c) => c.path === "/api/review/31/correct")).toBeTruthy());
    expect(calls.find((c) => c.path === "/api/review/31/correct")?.body).toEqual({ flow_type: "spending", category: "housing", always: false, tags: null });
    expect(await screen.findByRole("status")).toHaveTextContent(/moved to housing/i);
  });
});

describe("Cash flow: Budgets", () => {
  const status = { month: currentMonth(), total_budget: 310000, spent_in_budgeted: 261500, spent_total: 300000, unattributed: 0, days_elapsed: 7, days_in_month: 31,
    unresolved: { count: 0, spending_cents: 0 }, rows: [
      { category: "housing", budget: 240000, spent: 240000, remaining: 0, pct: 100, projected: 240000, over: false, projected_over: false },
      { category: "food_and_drink", budget: 70000, spent: 21500, remaining: 48500, pct: 30.7, projected: 111000, over: false, projected_over: true },
      { category: "shopping", budget: null, spent: 35600, remaining: null, pct: null, projected: 150000, over: false, projected_over: false }] };

  it("says where each budget stands and lists spending without one", async () => {
    mockApi({ "GET /api/budgets/status": status });
    renderPage(<App />, "/cash-flow/budgets");
    expect(await screen.findByText("Heading $410 over")).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Food and drink budget used" })).toHaveAttribute("aria-valuenow", "31");
    expect(screen.getByRole("button", { name: "Add budget" })).toBeInTheDocument();
  });

  it("edits a budget in place", async () => {
    const calls = mockApi({ "GET /api/budgets/status": status, "PUT /api/budgets/food_and_drink": { food_and_drink: 75000 } });
    renderPage(<App />, "/cash-flow/budgets");
    await userEvent.click(await screen.findByRole("button", { name: /change the food and drink budget/i }));
    const input = screen.getByLabelText("Monthly budget for Food and drink");
    await userEvent.clear(input);
    await userEvent.type(input, "twelve{Enter}");
    expect(await screen.findByText(/enter an amount/i)).toBeInTheDocument();
    await userEvent.clear(input);
    await userEvent.type(input, "750{Enter}");
    await waitFor(() => expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ monthly: "750.00" }));
    expect(await screen.findByRole("status")).toHaveTextContent(/food and drink budget set to \$750 a month/i);
  });
});

describe("Cash flow: In and out, Recurring", () => {
  it("shows what was kept and the average over whole months", async () => {
    const row = (m: string, net: number) => ({ month: m, income: 800000, reimbursements: 0, spending: 800000 - net, net, unresolved_count: 0 });
    mockApi({ "GET /api/insights/cashflow": [row("2026-08", 300000), row("2026-09", -100000), row(currentMonth(), 66000)] });
    renderPage(<App />, "/cash-flow/in-and-out");
    expect(await screen.findByText("Average month")).toBeInTheDocument();
    expect(screen.getByText("Over the last 2 full months")).toBeInTheDocument();
    expect(screen.getAllByText("+$660").length).toBeGreaterThan(0);
  });

  it("lists next charges, marks unconfirmed ones and separates stopped ones", async () => {
    const sub = (over = {}) => ({ merchant: "Spotify", cadence: "monthly", charges: 14, last_amount_cents: 1199, monthly_cents: 1199, yearly_cents: 14388, first_charge: "2025-08-02",
      last_charge: "2026-10-02", next_expected: "2026-11-02", active: true, jev_confirmed: true, category: "subscriptions_and_software", account: "Freedom", ...over });
    mockApi({ "GET /api/insights/subscriptions": { active_monthly_cents: 9548, active_yearly_cents: 114576, subscriptions: [
      sub(), sub({ merchant: "Equinox", jev_confirmed: false, last_amount_cents: 8349, yearly_cents: 100188 }), sub({ merchant: "The Atlantic", active: false, last_charge: "2025-06-20" })] } });
    renderPage(<App />, "/cash-flow/recurring");
    expect(await screen.findByText("Probably recurring")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Stopped" })).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Month" })).not.toBeInTheDocument();
  });
});

describe("Wealth", () => {
  const accounts = [acct(), acct({ id: 2, name: "Gold Card", mask: "1009", class: "credit", institution: "American Express", item_id: 2, status: "login_required", balance_cents: -84522 }),
    acct({ id: 9, name: "Human Interest 401(k)", mask: null, class: "retirement", manual: true, institution: "Manual", item_id: null, status: "manual", balance_cents: 2250623, as_of: "2026-08-14", stale: true })];
  const routes = (extra = {}) => ({ "GET /api/insights/networth": { ...nwOf(accounts), total: 3999311 }, "GET /api/insights/networth/series": [], "GET /api/sync/runs": [], ...extra });

  it("splits what you own from what you owe and flags a broken connection", async () => {
    mockApi(routes());
    renderPage(<Wealth />);
    expect(await screen.findByRole("region", { name: "What you own" })).toHaveTextContent("$40,938.33");
    expect(screen.getByRole("region", { name: "What you owe" })).toHaveTextContent("$845.22");
    expect(screen.getByRole("alert")).toHaveTextContent(/sign-in expired/i);
  });

  it("updates a hand-entered balance in place", async () => {
    const calls = mockApi(routes({ "POST /api/accounts/9/balance": { ok: true } }));
    renderPage(<Wealth />);
    await userEvent.click(await screen.findByRole("button", { name: "Update" }));
    await userEvent.type(screen.getByPlaceholderText("12,345.67"), "22,980{Enter}");
    await waitFor(() => expect(calls.find((c) => c.path === "/api/accounts/9/balance")).toBeTruthy());
    expect((calls.find((c) => c.path === "/api/accounts/9/balance")?.body as { balance: string }).balance).toBe("22980.00");
  });

  it("explains when an update is already running", async () => {
    mockApi(routes({ "POST /api/sync": { __status: 409, body: { detail: "a refresh is already running" } } }));
    renderPage(<Wealth />);
    await userEvent.click(await screen.findByRole("button", { name: /sync now/i }));
    expect(await screen.findByText(/already running/i)).toBeInTheDocument();
  });
});

describe("App shell", () => {
  it("has four sections plus Settings, with the Inbox count", async () => {
    mockApi({ "GET /api/review/count": { needs_review: 2, flagged: 1, total: 3 }, "GET /api/insights/overview": { __status: 500, body: {} } });
    renderPage(<App />);
    expect(await screen.findByLabelText("3 waiting")).toBeInTheDocument();
    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(within(nav).getAllByRole("link").map((l) => l.textContent?.replace(/\d+$/, ""))).toEqual(["alakā", "Overview", "Cash flow", "Wealth", "Inbox", "Settings"]);
  });

  it("sends old addresses to their new home", async () => {
    mockApi({ "GET /api/budgets/status": { __status: 500, body: {} } });
    renderPage(<App />, "/budgets");
    expect(await screen.findByRole("heading", { name: "Cash flow" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Budgets" })).toHaveClass("active");
  });
});
