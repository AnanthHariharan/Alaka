import { render, screen, waitFor, within } from "@testing-library/react";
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
    render(<AssistantPanel onClose={() => {}} />);
    const box = screen.getByRole("textbox", { name: "Your question" });
    expect(box).toHaveFocus();
    await userEvent.type(box, "How much at the cafe?{Enter}");
    expect(await screen.findByText("You spent $10.00.")).toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: "Lookups" })).getByText("Searching transactions")).toHaveClass("done");
    expect(sent[0]).toEqual({ message: "How much at the cafe?", conversation_id: null });

    await userEvent.type(box, "Where?{Enter}");
    expect(await screen.findByText("All at Cafe A.")).toBeInTheDocument();
    expect(sent[1]).toEqual({ message: "Where?", conversation_id: 42 });

    await userEvent.click(screen.getByRole("button", { name: "New question" }));
    expect(screen.queryByText("All at Cafe A.")).not.toBeInTheDocument();
  });

  it("a starter question can be asked with one click; Shift+Enter is a new line, not a send", async () => {
    const sent = stubChat(streamed(sse({ type: "conversation", id: 1, title: "x" }, { type: "text", delta: "Nothing odd." }, { type: "done" })));
    render(<AssistantPanel onClose={() => {}} />);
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
    render(<AssistantPanel onClose={() => {}} />);
    await userEvent.type(screen.getByRole("textbox"), "One{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent("busy right now");
    await userEvent.type(screen.getByRole("textbox"), "Two{Enter}");
    await waitFor(() => expect(screen.getAllByRole("alert")[1]).toHaveTextContent("isn't set up yet"));
  });

  it("Escape closes it", async () => {
    const onClose = vi.fn();
    render(<AssistantPanel onClose={onClose} />);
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
