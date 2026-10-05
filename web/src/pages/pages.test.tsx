import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { mockApi, renderPage } from "../test/helpers";
import type { ReviewItem } from "../types";
import Accounts from "./Accounts";
import Budgets from "./Budgets";
import Overview from "./Overview";
import Review from "./Review";
import Spending from "./Spending";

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

describe("Review", () => {
  it("shows the suggestion, confidence and always-ask marker", async () => {
    mockApi(reviewRoutes([item()]));
    renderPage(<Review />);
    const card = await screen.findByRole("article", { name: /amazon/i });
    expect(within(card).getByText("-$24.43")).toBeInTheDocument();
    expect(within(card).getByText(/0\.96 \/ 1\.00/)).toBeInTheDocument();
    expect(within(card).getByText(/always-ask merchant/i)).toBeInTheDocument();
  });

  it("accepting posts to the accept endpoint", async () => {
    const calls = mockApi({ ...reviewRoutes([item()]), "POST /api/review/7/accept": { ok: true, remaining: 0 } });
    renderPage(<Review />);
    await userEvent.click(await screen.findByRole("button", { name: /accept/i }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path === "/api/review/7/accept")).toBe(true));
  });

  it("correcting sends the chosen type, category, tag and 'always apply'", async () => {
    const calls = mockApi({ ...reviewRoutes([item()]), "POST /api/review/7/correct": { ok: true, rule_created: "Amazon", remaining: 0 } });
    renderPage(<Review />);
    await userEvent.click(await screen.findByRole("button", { name: "Correct" }));
    await userEvent.selectOptions(screen.getByLabelText("Category"), "housing");
    await userEvent.click(screen.getByLabelText(/reimbursable/i));
    await userEvent.click(screen.getByLabelText(/always apply to/i));
    await userEvent.click(screen.getByRole("button", { name: /save correction/i }));
    await waitFor(() => expect(calls.find((c) => c.path === "/api/review/7/correct")).toBeTruthy());
    expect(calls.find((c) => c.path === "/api/review/7/correct")?.body).toEqual({ flow_type: "spending", category: "housing", always: true, tags: { is_reimbursable: true } });
  });

  it("a non-spending correction sends no category and no tags", async () => {
    const calls = mockApi({ ...reviewRoutes([item()]), "POST /api/review/7/correct": { ok: true, rule_created: null, remaining: 0 } });
    renderPage(<Review />);
    await userEvent.click(await screen.findByRole("button", { name: "Correct" }));
    await userEvent.selectOptions(screen.getByLabelText("Type"), "income");
    expect(screen.queryByLabelText("Category")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /save correction/i }));
    await waitFor(() => expect(calls.find((c) => c.path === "/api/review/7/correct")).toBeTruthy());
    expect(calls.find((c) => c.path === "/api/review/7/correct")?.body).toEqual({ flow_type: "income", category: null, always: false, tags: null });
  });

  it("won't save a spending correction until a category is chosen", async () => {
    mockApi({ ...reviewRoutes([item({ suggestion: { ...item().suggestion, category: null } })]) });
    renderPage(<Review />);
    await userEvent.click(await screen.findByRole("button", { name: "Correct" }));
    expect(screen.getByRole("button", { name: /save correction/i })).toBeDisabled();
  });

  it("shows the server's message when saving fails, without crashing", async () => {
    mockApi({ ...reviewRoutes([item()]), "POST /api/review/7/accept": { __status: 400, body: { detail: "spending needs a category: use correct()" } } });
    renderPage(<Review />);
    await userEvent.click(await screen.findByRole("button", { name: /accept/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/needs a category/i);
  });

  it("celebrates an empty queue and can switch to an audit sample", async () => {
    const calls = mockApi(reviewRoutes([]));
    renderPage(<Review />);
    expect(await screen.findByText(/nothing waiting/i)).toBeInTheDocument();
    await userEvent.click(screen.getByLabelText(/audit sample/i));
    await waitFor(() => expect(calls.some((c) => c.path === "/api/review/audit")).toBe(true));
  });
});

describe("Budgets", () => {
  const status = { month: "2026-10", rows: [{ category: "housing", budget: 150000, spent: 100000, remaining: 50000, pct: 66.7, projected: 200000, over: false, projected_over: true }],
    total_budget: 150000, spent_in_budgeted: 100000, spent_total: 110000, unattributed: 0, days_elapsed: 5, days_in_month: 31, unresolved: { count: 0, spending_cents: 0 } };
  const routes = (put?: (c: unknown) => unknown) => ({
    "GET /api/budgets/status": status, "GET /api/budgets": { housing: 150000 }, "GET /api/review/options": OPTIONS,
    ...(put ? { "PUT /api/budgets/food_and_drink": put, "PUT /api/budgets/housing": put } : {}),
  });

  it("shows progress and an on-pace warning", async () => {
    mockApi(routes());
    renderPage(<Budgets />);
    expect(await screen.findByText(/on pace for \$2,000\.00/)).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Housing budget used" })).toHaveAttribute("aria-valuenow", "67");
    expect(screen.getByRole("progressbar", { name: "Total budget used" })).toBeInTheDocument();
  });

  it("saves only changed budgets, as dollar strings", async () => {
    const calls = mockApi(routes(() => ({ housing: 150000 })));
    renderPage(<Budgets />);
    const food = await screen.findByLabelText("Food and drink");
    await userEvent.type(food, "$650");
    await userEvent.click(screen.getByRole("button", { name: /save budgets/i }));
    await waitFor(() => expect(calls.filter((c) => c.method === "PUT")).toHaveLength(1));
    expect(calls.find((c) => c.method === "PUT")).toMatchObject({ path: "/api/budgets/food_and_drink", body: { monthly: "650.00" } });
  });

  it("flags invalid amounts and sends nothing", async () => {
    const calls = mockApi(routes(() => ({})));
    renderPage(<Budgets />);
    await userEvent.type(await screen.findByLabelText("Food and drink"), "twelve");
    await userEvent.click(screen.getByRole("button", { name: /save budgets/i }));
    expect(await screen.findByText(/enter a dollar amount/i)).toBeInTheDocument();
    expect(calls.filter((c) => c.method === "PUT")).toHaveLength(0);
  });

  it("clearing a budget sends null to remove it", async () => {
    const calls = mockApi(routes(() => ({})));
    renderPage(<Budgets />);
    const housing = await screen.findByLabelText("Housing");
    await waitFor(() => expect(housing).toHaveValue("1500.00"));
    await userEvent.clear(housing);
    await userEvent.click(screen.getByRole("button", { name: /save budgets/i }));
    await waitFor(() => expect(calls.find((c) => c.method === "PUT")).toBeTruthy());
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ monthly: null });
  });
});

describe("Accounts", () => {
  const acct = (over = {}) => ({ id: 1, name: "Total Checking", mask: "8112", class: "cash", manual: false, institution: "Chase", item_id: 1, status: "healthy",
    last_synced_at: "2026-10-05T08:59:40", balance_cents: 976975, as_of: "2026-10-05", stale: false, ...over });
  const nw = (accounts: unknown[]) => ({ total: 0, by_class: {}, accounts, missing: [], stale_manual: [] });

  it("offers Reconnect only for connections that need it", async () => {
    mockApi({ "GET /api/insights/networth": nw([acct(), acct({ id: 2, item_id: 2, institution: "Schwab", status: "needs_relogin" })]), "GET /api/sync/runs": [] });
    renderPage(<Accounts />);
    await screen.findAllByText("Schwab");
    expect(screen.getAllByRole("link", { name: "Reconnect" })).toHaveLength(1);       // only the broken connection
  });

  it("Sync now posts and reports the result; a conflict shows a readable message", async () => {
    mockApi({ "GET /api/insights/networth": nw([acct()]), "GET /api/sync/runs": [], "POST /api/sync": { run_id: 3, status: "ok" } });
    renderPage(<Accounts />);
    await userEvent.click(await screen.findByRole("button", { name: /sync now/i }));
    expect(await screen.findByText(/finished: ok/i)).toBeInTheDocument();
    vi.unstubAllGlobals();
    mockApi({ "GET /api/insights/networth": nw([acct()]), "GET /api/sync/runs": [], "POST /api/sync": { __status: 409, body: { detail: "a refresh is already running" } } });
    renderPage(<Accounts />);
    await userEvent.click((await screen.findAllByRole("button", { name: /sync now/i }))[0]!);
    expect(await screen.findByRole("alert")).toHaveTextContent(/already running/i);
  });

  it("manual balance: rejects bad input locally, posts a clean dollar string otherwise", async () => {
    const manual = acct({ id: 9, name: "Human Interest 401(k)", manual: true, item_id: null, institution: "Manual", status: "manual", class: "retirement", balance_cents: 2250623 });
    const calls = mockApi({ "GET /api/insights/networth": nw([manual]), "GET /api/sync/runs": [], "POST /api/accounts/9/balance": { ok: true } });
    renderPage(<Accounts />);
    const amount = await screen.findByLabelText(/balance in dollars/i);
    await userEvent.type(amount, "abc");
    await userEvent.click(screen.getByRole("button", { name: /save balance/i }));
    expect(await screen.findByText(/enter a dollar amount/i)).toBeInTheDocument();
    expect(calls.filter((c) => c.method === "POST")).toHaveLength(0);
    await userEvent.clear(amount);
    await userEvent.type(amount, "$12,345.6");
    await userEvent.click(screen.getByRole("button", { name: /save balance/i }));
    await waitFor(() => expect(calls.find((c) => c.method === "POST")).toBeTruthy());
    expect(calls.find((c) => c.method === "POST")?.body).toMatchObject({ balance: "12345.60" });
  });
});

describe("Overview", () => {
  const overview = (over = {}) => ({
    as_of: "2026-10-05", net_worth: { total: 5569329, by_class: { cash: 976975, investment: 1275203, retirement: 3247042, hsa: 320051, credit: -249942 }, missing: [], stale_manual: [] },
    month: { label: "2026-10", gross: 278014, net: 276967, net_of_reimbursements: 276967, income: 0, cash_flow: -276967, unresolved: { count: 3, spending_cents: 2394 } },
    budget: { total_budget: 0, spent_in_budgeted: 0, days_elapsed: 5, days_in_month: 31 }, review: { needs_review: 3, flagged: 0, total: 3 },
    last_sync: { status: "ok", finished_at: "2026-10-05T08:59:40", trigger: "cli" }, connections_needing_attention: [], ...over });

  it("shows headline numbers formatted from cents", async () => {
    mockApi({ "GET /api/insights/overview": overview(), "GET /api/insights/unusual": [] });
    renderPage(<Overview />);
    expect(await screen.findByText("$55,693.29")).toBeInTheDocument();
    expect(screen.getByText("$2,769.67")).toBeInTheDocument();
    expect(screen.getByText("-$2,769.67")).toBeInTheDocument();
    expect(screen.getByText(/no budgets set yet/i)).toBeInTheDocument();
  });

  it("raises an alert for a connection needing attention", async () => {
    mockApi({ "GET /api/insights/overview": overview({ connections_needing_attention: [{ institution: "Chase", status: "needs_relogin" }] }), "GET /api/insights/unusual": [] });
    renderPage(<Overview />);
    expect(await screen.findByRole("alert")).toHaveTextContent(/chase needs attention/i);
  });

  it("shows a retry button when the API fails", async () => {
    mockApi({ "GET /api/insights/overview": { __status: 500, body: { detail: "boom" } } });
    renderPage(<Overview />);
    expect(await screen.findByRole("button", { name: /retry/i })).toBeInTheDocument();
    expect(screen.getByRole("alert")).not.toHaveTextContent(/boom/);
  });
});

describe("Spending", () => {
  const month = (m: string) => ({ month: m, gross: 0, refunds: 0, net: 0, income: 0, reimbursements: 0, reimbursements_unallocated: 0, net_of_reimbursements: 0,
    unresolved: { count: 0, spending_cents: 0 }, by_category: { housing: { gross: 274920, refunds: 0, net: 274920, reimbursed: 0, net_of_reimbursed: 274920 } } });

  it("clicking a category loads its transactions", async () => {
    const calls = mockApi({
      "GET /api/insights/networth": { total: 0, by_class: {}, accounts: [], missing: [], stale_manual: [] },
      "GET /api/insights/spending": [month("2026-09"), month("2026-10")],
      "GET /api/insights/transactions": [{ id: 1, date: "2026-10-02", merchant: "ENT OPJPM333 RENT", amount_cents: -274920, flow_type: "spending", category: "housing", account: "Total Checking", status: "auto", unusualness: 0.1 }],
    });
    renderPage(<Spending />);
    await userEvent.click(await screen.findByRole("row", { name: /housing/i }));
    expect(await screen.findByText("ENT OPJPM333 RENT")).toBeInTheDocument();
    const drill = calls.find((c) => c.path === "/api/insights/transactions");
    expect(drill).toBeTruthy();
  });
});

describe("App shell", () => {
  it("shows the waiting-for-review count beside Review", async () => {
    mockApi({ "GET /api/review/count": { needs_review: 2, flagged: 1, total: 3 }, "GET /api/insights/overview": { __status: 500, body: {} } });
    renderPage(<App />);
    expect(await screen.findByLabelText("3 waiting")).toBeInTheDocument();
    expect(screen.getAllByRole("link").map((l) => l.textContent)).toEqual(expect.arrayContaining(["Overview", "Spending", "Cash flow", "Net worth", "Budgets", "Subscriptions", "Accounts", "Accuracy"]));
  });
});
