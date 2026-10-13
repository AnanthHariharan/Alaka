import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { mockApi, renderPage } from "../test/helpers";
import { AssistantPanel, Prose } from "./assistant";

afterEach(() => vi.unstubAllGlobals());

const sse = (...events: object[]) => events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join("");

/** A streamed reply, delivered in awkward pieces (split mid-event) the way a network can. */
function streamed(text: string): Response {
  const bytes = new TextEncoder().encode(text);
  const cut = Math.floor(bytes.length / 2) + 3;
  return new Response(new ReadableStream({
    start(c) { c.enqueue(bytes.slice(0, cut)); c.enqueue(bytes.slice(cut)); c.close(); },
  }), { status: 200, headers: { "content-type": "text/event-stream" } });
}

function stubChat(...replies: Array<Response | (() => Response)>) {
  const sent: Array<{ message: string; conversation_id: number | null }> = [];
  vi.stubGlobal("fetch", vi.fn(async (_url: string, init?: RequestInit) => {
    sent.push(JSON.parse(String(init?.body)));
    const r = replies.shift()!;
    return typeof r === "function" ? r() : r;
  }));
  return sent;
}

describe("Prose", () => {
  it("keeps paragraphs and dash lists, and nothing else", () => {
    const { container } = render(<Prose text={"You spent $410.\n\n- Groceries $220\n- Dining $190\n\nThat is <b>fine</b>."} />);
    expect(container.querySelectorAll("p")).toHaveLength(2);
    expect([...container.querySelectorAll("li")].map((l) => l.textContent)).toEqual(["Groceries $220", "Dining $190"]);
    expect(container.querySelector("b")).toBeNull(); // model text is never HTML
  });
});

describe("Ask panel", () => {
  it("streams the answer, lists the lookups, and continues the same conversation", async () => {
    const sent = stubChat(
      streamed(sse({ type: "conversation", id: 42, title: "Cafe" },
        { type: "tool", id: "t1", name: "search_transactions", label: "Searching transactions", status: "running" },
        { type: "tool", id: "t1", status: "done" }, { type: "text", delta: "You spent " }, { type: "text", delta: "$10.00." }, { type: "done" })),
      streamed(sse({ type: "conversation", id: 42, title: "Cafe" }, { type: "text", delta: "All at Cafe A." }, { type: "done" })),
    );
    renderPage(<AssistantPanel onClose={() => {}} />);
    const box = screen.getByRole("textbox", { name: "Your question" });
    expect(box).toHaveFocus();
    await userEvent.type(box, "How much at the cafe?{Enter}");
    expect(await screen.findByText("You spent $10.00.")).toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: "Steps" })).getByText("Searching transactions")).toHaveClass("done");
    expect(sent[0]).toEqual({ message: "How much at the cafe?", conversation_id: null });

    await userEvent.type(box, "Where?{Enter}");
    expect(await screen.findByText("All at Cafe A.")).toBeInTheDocument();
    expect(sent[1]).toEqual({ message: "Where?", conversation_id: 42 });

    await userEvent.click(screen.getByRole("button", { name: "New question" }));
    expect(screen.queryByText("All at Cafe A.")).not.toBeInTheDocument();
  });

  it("a starter question can be asked with one click; Shift+Enter is a new line, not a send", async () => {
    const sent = stubChat(streamed(sse({ type: "conversation", id: 1, title: "x" }, { type: "text", delta: "Nothing odd." }, { type: "done" })));
    renderPage(<AssistantPanel onClose={() => {}} />);
    await userEvent.type(screen.getByRole("textbox"), "line one{Shift>}{Enter}{/Shift}line two");
    expect(sent).toHaveLength(0);
    expect(screen.getByRole("textbox")).toHaveValue("line one\nline two");
    await userEvent.click(screen.getByRole("button", { name: "Anything unusual lately?" }));
    expect(await screen.findByText("Nothing odd.")).toBeInTheDocument();
    expect(sent[0]!.message).toBe("Anything unusual lately?");
  });

  it("says plainly when the assistant fails or is not set up", async () => {
    stubChat(
      streamed(sse({ type: "conversation", id: 1, title: "x" }, { type: "error", message: "The assistant is busy right now." }, { type: "done" })),
      new Response(JSON.stringify({ detail: "assistant_not_configured" }), { status: 503 }),
    );
    renderPage(<AssistantPanel onClose={() => {}} />);
    await userEvent.type(screen.getByRole("textbox"), "One{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent("busy right now");
    await userEvent.type(screen.getByRole("textbox"), "Two{Enter}");
    await waitFor(() => expect(screen.getAllByRole("alert")[1]).toHaveTextContent("isn't set up yet"));
  });

  it("Escape closes it", async () => {
    const onClose = vi.fn();
    renderPage(<AssistantPanel onClose={onClose} />);
    await userEvent.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalled();
  });
});

describe("Ask in the app shell", () => {
  const base = { "GET /api/review/count": { needs_review: 0, flagged: 0, total: 0 }, "GET /api/insights/overview": { __status: 500, body: {} } };

  it("is absent until the server says the assistant is set up", async () => {
    mockApi({ ...base, "GET /api/agent": { available: false } });
    renderPage(<App />);
    await screen.findByRole("navigation", { name: "Main" });
    await waitFor(() => expect(screen.queryByRole("button", { name: /ask/i })).not.toBeInTheDocument());
  });

  it("opens beside the page and closes again, keeping the four sections", async () => {
    mockApi({ ...base, "GET /api/agent": { available: true } });
    renderPage(<App />);
    const nav = await screen.findByRole("navigation", { name: "Main" });
    const open = await within(nav).findByRole("button", { name: "Ask" });
    await userEvent.click(open);
    expect(open).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("complementary", { name: "Ask alakā" })).toBeInTheDocument();
    expect(within(nav).getAllByRole("link").map((l) => l.textContent?.replace(/\d+$/, ""))).toEqual(["alakā", "Overview", "Cash flow", "Wealth", "Inbox", "Settings"]);
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("complementary", { name: "Ask alakā" })).not.toBeInTheDocument();
    expect(open).toHaveFocus();
  });
});

describe("Ask moving the page", () => {
  /** The panel beside a stand-in page that shows where we are, and a transaction row only on Cash flow. */
  function Harness({ findMs }: { findMs: number }) {
    const loc = useLocation();
    return (
      <>
        <p data-testid="at">{loc.pathname + loc.search}</p>
        {loc.pathname === "/cash-flow" ? <ul><li data-tx="7">Whole Foods</li></ul> : null}
        <AssistantPanel onClose={() => {}} findMs={findMs} />
      </>
    );
  }
  const show = (findMs = 2000) => render(
    <QueryClientProvider client={new QueryClient()}><MemoryRouter initialEntries={["/overview"]}><Harness findMs={findMs} /></MemoryRouter></QueryClientProvider>);
  const action = (over = {}) => ({ type: "action", id: "toolu_1", name: "highlight_transaction", path: "/cash-flow?month=2026-09&category=food_and_drink&tx=7",
    target: 7, label: "Showing Whole Foods in Cash flow", ...over });

  it("carries out the move, finds the row, reports back, and finishes the answer", async () => {
    const sent = stubChat(
      streamed(sse({ type: "conversation", id: 5, title: "x" }, { type: "text", delta: "Here it is." }, action(), { type: "done" })),
      streamed(sse({ type: "conversation", id: 5, title: "x" }, { type: "text", delta: " That was groceries." }, { type: "done" })),
    );
    show();
    await userEvent.type(screen.getByRole("textbox"), "Show me the Whole Foods charge{Enter}");
    expect(await screen.findByText("Here it is. That was groceries.")).toBeInTheDocument();
    expect(screen.getByTestId("at")).toHaveTextContent("/cash-flow?month=2026-09&category=food_and_drink&tx=7");
    expect(within(screen.getByRole("list", { name: "Steps" })).getByText("Showing Whole Foods in Cash flow")).toHaveClass("done", "move");
    expect(sent[1]).toEqual({ conversation_id: 5, reports: [{ id: "toolu_1", ok: true, note: "shown on the page" }] });
    expect(screen.getByRole("complementary", { name: "Ask alakā" })).toBeInTheDocument();   // still open after the move
  });

  it("a plain move reports 'navigated'; a row that never appears is reported as not found", async () => {
    const sent = stubChat(
      streamed(sse({ type: "conversation", id: 5, title: "x" }, action({ id: "a", name: "navigate", path: "/wealth", target: null, label: "Moved you to Wealth" }),
        action({ id: "b", path: "/cash-flow?tx=99", target: 99, label: "Showing Lyft in Cash flow" }), { type: "done" })),
      streamed(sse({ type: "conversation", id: 5, title: "x" }, { type: "text", delta: "Couldn't show Lyft." }, { type: "done" })),
    );
    show(50);
    await userEvent.type(screen.getByRole("textbox"), "Go{Enter}");
    expect(await screen.findByText("Couldn't show Lyft.")).toBeInTheDocument();
    expect(sent[1]!).toEqual({ conversation_id: 5, reports: [
      { id: "a", ok: true, note: "navigated" }, { id: "b", ok: false, note: "not found on the page (it may be filtered out)" }] });
    expect(screen.getByText(/Showing Lyft in Cash flow/)).toHaveTextContent("couldn't find it on the page");
    expect(screen.getByText("Moved you to Wealth")).toHaveClass("done");
  });

  it("in the app, the panel stays open while the page behind it changes", async () => {
    const chat = [
      streamed(sse({ type: "conversation", id: 1, title: "x" }, action({ name: "navigate", path: "/wealth", target: null, label: "Moved you to Wealth" }), { type: "done" })),
      streamed(sse({ type: "conversation", id: 1, title: "x" }, { type: "text", delta: "Your accounts are here." }, { type: "done" })),
    ];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      const path = String(url).split("?")[0];
      if (init?.method === "POST" && path === "/api/agent/chat") return chat.shift()!;
      if (path === "/api/agent") return new Response(JSON.stringify({ available: true }));
      if (path === "/api/review/count") return new Response(JSON.stringify({ needs_review: 0, flagged: 0, total: 0 }));
      return new Response(JSON.stringify({ detail: "not mocked" }), { status: 500 });
    }));
    renderPage(<App />, "/overview");
    const nav = await screen.findByRole("navigation", { name: "Main" });
    await userEvent.click(await within(nav).findByRole("button", { name: "Ask" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Your question" }), "Show my accounts{Enter}");
    expect(await screen.findByText("Your accounts are here.")).toBeInTheDocument();
    await waitFor(() => expect(within(nav).getByRole("link", { name: "Wealth" })).toHaveClass("active"));  // the page loads on demand
    expect(screen.getByRole("complementary", { name: "Ask alakā" })).toBeInTheDocument();
    expect(screen.getByText("Moved you to Wealth")).toBeInTheDocument();
  });
});

describe("Ask suggesting a change", () => {
  const proposal = (over = {}) => ({ type: "proposal", id: "p1", tool: "set_budget", title: "Set the Food and drink budget",
    changes: [{ what: "Food and drink budget", before: "no budget", after: "$600.00 a month" }], notes: [], expires_at: "2026-10-12T20:10:00Z", ...over });

  /** The chat streams one card; the decision endpoints answer from `decisions` and record what was called. */
  function stubWithCard(card: object, decisions: Record<string, Response>) {
    const calls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      const path = String(url);
      calls.push(`${init?.method ?? "GET"} ${path}`);
      if (path === "/api/agent/chat") {
        return streamed(sse({ type: "conversation", id: 3, title: "x" }, { type: "text", delta: "I've put that on a card." }, card, { type: "done" }));
      }
      return decisions[path] ?? new Response(JSON.stringify({ detail: "no mock" }), { status: 404 });
    }));
    return calls;
  }
  const json = (body: object, status = 200) => new Response(JSON.stringify(body), { status });

  it("shows exactly what would change, and Apply calls the server once", async () => {
    const calls = stubWithCard(proposal(), { "/api/agent/actions/p1/apply": json({ id: "p1", status: "applied", outcome: "Budget set." }) });
    renderPage(<AssistantPanel onClose={() => {}} />);
    await userEvent.type(screen.getByRole("textbox"), "Budget $600 for food{Enter}");
    const card = await screen.findByRole("region", { name: "Suggested change: Set the Food and drink budget" });
    expect(within(card).getByText("no budget")).toHaveClass("was");
    expect(within(card).getByText("$600.00 a month")).toHaveClass("now");
    expect(calls.filter((c) => c.includes("/actions/"))).toEqual([]);                      // nothing happens on its own
    await userEvent.click(within(card).getByRole("button", { name: "Apply" }));
    expect(await within(card).findByRole("status")).toHaveTextContent("Applied. Budget set.");
    expect(within(card).queryByRole("button", { name: "Apply" })).not.toBeInTheDocument();
    expect(calls.filter((c) => c.includes("/actions/"))).toEqual(["POST /api/agent/actions/p1/apply"]);
  });

  it("Cancel sends a cancel, not an apply", async () => {
    const calls = stubWithCard(proposal(), { "/api/agent/actions/p1/cancel": json({ id: "p1", status: "cancelled" }) });
    renderPage(<AssistantPanel onClose={() => {}} />);
    await userEvent.type(screen.getByRole("textbox"), "Budget{Enter}");
    const card = await screen.findByRole("region", { name: /Suggested change/ });
    await userEvent.click(within(card).getByRole("button", { name: "Cancel" }));
    expect(await within(card).findByRole("status")).toHaveTextContent("Cancelled. Nothing changed.");
    expect(calls.filter((c) => c.includes("/actions/"))).toEqual(["POST /api/agent/actions/p1/cancel"]);
  });

  it("an expired card says so; a rule is spelled out; text from the data is never markup", async () => {
    stubWithCard(proposal({ title: "Re-file <img src=x onerror=alert(1)> · -$5.00", tool: "recategorize",
      notes: ["Also creates a rule: from now on, transactions from “Cafe A” are filed as Spending · Travel."] }),
    { "/api/agent/actions/p1/apply": json({ detail: "expired" }, 410) });
    renderPage(<AssistantPanel onClose={() => {}} />);
    await userEvent.type(screen.getByRole("textbox"), "Refile{Enter}");
    const card = await screen.findByRole("region", { name: /Suggested change/ });
    expect(card.querySelector("img")).toBeNull();
    expect(within(card).getByText(/Also creates a rule/)).toBeInTheDocument();
    await userEvent.click(within(card).getByRole("button", { name: "Apply" }));
    expect(await within(card).findByRole("status")).toHaveTextContent("expired, so nothing changed");
  });
});
