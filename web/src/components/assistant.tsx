import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Fragment, useEffect, useRef, useState, type FormEvent, type KeyboardEvent, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { api, ApiError } from "../api";

/**
 * The assistant: a side panel where the person asks questions about their own money in plain words. It can look things
 * up (the lookups show as a running list under each answer) and move the page to show something ("Moved you to Cash
 * flow"), but it cannot change anything. Hidden entirely until the server says it is set up (GET /api/agent).
 *
 * Moving the page is a round trip: the server checks the move and sends an `action`, the panel carries it out here with
 * the router (the panel lives outside the routes, so it stays open), waits until what it was asked to show is on the
 * page, and posts back a one-line report so the answer can carry on.
 *
 * Changes are only ever suggested: a `proposal` arrives as a card showing exactly what would change, and nothing happens
 * unless the person presses Apply, which calls the server directly (the model has no way to).
 */

type Step = { id: string; label: string; status: "running" | "done" | "failed"; move?: boolean };
type Action = { type: "action"; id: string; name: string; path: string; target: number | null; label: string };
type Report = { id: string; ok: boolean; note: string };
type Change = { what: string; before: string; after: string };
type Card = {
  id: string; title: string; changes: Change[]; notes: string[];
  state: "open" | "applying" | "applied" | "cancelled" | "failed" | "expired"; outcome?: string;
};
type Proposal = { type: "proposal"; id: string; tool: string; title: string; changes: Change[]; notes: string[]; expires_at: string };
type Turn = { question: string; answer: string; steps: Step[]; cards: Card[]; error?: string; pending: boolean };
type Event =
  | { type: "conversation"; id: number; title: string }
  | { type: "text"; delta: string }
  | { type: "tool"; id: string; name?: string; label?: string; status: Step["status"] }
  | Action
  | Proposal
  | { type: "error"; message: string }
  | { type: "done" };

const MAX_ROUNDS = 5; // moves per question, a backstop: the server allows few steps anyway

async function appears(selector: string, ms: number): Promise<boolean> {
  const until = Date.now() + ms;
  for (;;) {
    if (document.querySelector(selector)) return true;
    if (Date.now() >= until) return false;
    await new Promise((r) => setTimeout(r, 100));
  }
}

const STARTERS = ["How much have I spent this month?", "What subscriptions am I paying for?", "Anything unusual lately?"];

export function useAssistant() {
  const q = useQuery({ queryKey: ["agent"], queryFn: () => api.get<{ available: boolean }>("/api/agent"), staleTime: 5 * 60_000 });
  return q.data?.available === true;
}

export const askIcon = (
  <svg className="i" viewBox="0 0 24 24" aria-hidden="true">
    <path d="M4 5.5A1.5 1.5 0 0 1 5.5 4h13A1.5 1.5 0 0 1 20 5.5v9a1.5 1.5 0 0 1-1.5 1.5H10l-4.5 4v-4h0A1.5 1.5 0 0 1 4 14.5z" />
    <path d="M8.5 9h7M8.5 12h4.5" />
  </svg>
);

/** Plain text with paragraphs and "- " lists, which is all the assistant is asked to write. */
export function Prose({ text }: { text: string }) {
  const blocks = text.trim().split(/\n{2,}/);
  return (
    <>
      {blocks.map((b, i) => {
        const lines = b.split("\n");
        if (lines.every((l) => /^\s*[-•] /.test(l))) {
          return <ul key={i}>{lines.map((l, j) => <li key={j}>{l.replace(/^\s*[-•] /, "")}</li>)}</ul>;
        }
        return <p key={i}>{lines.map((l, j) => <Fragment key={j}>{j ? <br /> : null}{l}</Fragment>)}</p>;
      })}
    </>
  );
}

/** `findMs`: how long to wait for a transaction to appear after moving the page, before reporting it was not found. */
export function AssistantPanel({ onClose, findMs = 5000 }: { onClose: () => void; findMs?: number }) {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [turns, setTurns] = useState<Turn[]>([]);
  const [conversation, setConversation] = useState<number | null>(null);
  const [draft, setDraft] = useState("");
  const input = useRef<HTMLTextAreaElement>(null);
  const log = useRef<HTMLDivElement>(null);
  const busy = turns.some((t) => t.pending);

  useEffect(() => { input.current?.focus(); }, []);
  useEffect(() => { log.current?.scrollTo?.({ top: log.current.scrollHeight }); }, [turns]);

  const update = (fn: (t: Turn) => Turn) => setTurns((ts) => ts.map((t, i) => (i === ts.length - 1 ? fn(t) : t)));

  function onEvent(raw: unknown) {
    const e = raw as Event;
    if (e.type === "conversation") setConversation(e.id);
    else if (e.type === "text") update((t) => ({ ...t, answer: t.answer + e.delta }));
    else if (e.type === "tool" && e.status === "running") update((t) => ({ ...t, steps: [...t.steps, { id: e.id, label: e.label ?? "Looking something up", status: "running" }] }));
    else if (e.type === "tool") update((t) => ({ ...t, steps: t.steps.map((s) => (s.id === e.id ? { ...s, status: e.status } : s)) }));
    else if (e.type === "action") update((t) => ({ ...t, steps: [...t.steps, { id: e.id, label: e.label, status: "running", move: true }] }));
    else if (e.type === "proposal") update((t) => ({ ...t, cards: [...t.cards, { id: e.id, title: e.title, changes: e.changes, notes: e.notes, state: "open" }] }));
    else if (e.type === "error") update((t) => ({ ...t, error: e.message }));
  }

  const setCard = (id: string, patch: Partial<Card>) =>
    setTurns((ts) => ts.map((t) => ({ ...t, cards: t.cards.map((c) => (c.id === id ? { ...c, ...patch } : c)) })));

  async function decide(c: Card, verb: "apply" | "cancel") {
    setCard(c.id, { state: "applying" });
    try {
      const r = await api.post<{ status: string; outcome?: string }>(`/api/agent/actions/${encodeURIComponent(c.id)}/${verb}`);
      setCard(c.id, verb === "apply" ? { state: "applied", outcome: r.outcome } : { state: "cancelled" });
      if (verb === "apply") void qc.invalidateQueries(); // every page's figures may have moved
    } catch (err) {
      const status = err instanceof ApiError ? err.status : 0;
      if (status === 410) setCard(c.id, { state: "expired" });
      else if (status === 409) setCard(c.id, { state: "failed", outcome: "This was already decided." });
      else setCard(c.id, { state: verb === "apply" && status === 400 ? "failed" : "open", outcome: err instanceof Error ? err.message : "Something went wrong." });
    }
  }

  async function perform(a: Action): Promise<Report> {
    navigate(a.path);
    let report: Report = { id: a.id, ok: true, note: "navigated" };
    if (a.target !== null) {
      const found = await appears(`[data-tx~="${a.target}"]`, findMs);
      report = found ? { id: a.id, ok: true, note: "shown on the page" } : { id: a.id, ok: false, note: "not found on the page (it may be filtered out)" };
    }
    update((t) => ({ ...t, steps: t.steps.map((s) => (s.id === a.id ? { ...s, status: report.ok ? "done" : "failed" } : s)) }));
    return report;
  }

  async function ask(question: string) {
    const q = question.trim();
    if (!q || busy) return;
    setDraft("");
    setTurns((ts) => [...ts, { question: q, answer: "", steps: [], cards: [], pending: true }]);
    let conv = conversation;
    let body: object = { message: q, conversation_id: conv };
    try {
      for (let round = 0; round < MAX_ROUNDS; round++) {
        const actions: Action[] = [];
        await api.stream("/api/agent/chat", body, (raw) => {
          const e = raw as Event;
          if (e.type === "conversation") conv = e.id;
          if (e.type === "action") actions.push(e);
          onEvent(e);
        });
        if (!actions.length) break;
        const reports: Report[] = [];
        for (const a of actions) reports.push(await perform(a));
        body = { conversation_id: conv, reports };
      }
    } catch (err) {
      update((t) => ({ ...t, error: err instanceof ApiError ? err.message : "Something went wrong. Please try again." }));
    } finally {
      update((t) => ({ ...t, pending: false }));
      input.current?.focus();
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    void ask(draft);
  }

  function onKey(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      void ask(draft);
    }
  }

  function restart() {
    setTurns([]);
    setConversation(null);
    input.current?.focus();
  }

  return (
    <aside className="assistant" aria-label="Ask alakā" onKeyDown={(e) => { if (e.key === "Escape") onClose(); }}>
      <header className="assistant-head">
        <h2>Ask</h2>
        {turns.length ? <button className="link-btn" onClick={restart} disabled={busy}>New question</button> : null}
        <button className="assistant-close" onClick={onClose} aria-label="Close">×</button>
      </header>
      <div className="assistant-log" ref={log} aria-live="polite">
        {turns.length === 0 ? (
          <div className="assistant-empty">
            <p>Ask about your accounts, spending, budgets or anything waiting in the Inbox. Answers come from your own figures.</p>
            <ul>{STARTERS.map((s) => <li key={s}><button className="link-btn" onClick={() => void ask(s)}>{s}</button></li>)}</ul>
          </div>
        ) : turns.map((t, i) => (
          <section key={i} className="assistant-turn" aria-busy={t.pending}>
            <p className="assistant-q">{t.question}</p>
            {t.steps.length ? (
              <ul className="assistant-steps" aria-label="Steps">
                {t.steps.map((s) => (
                  <li key={s.id} className={s.move ? `${s.status} move` : s.status}>
                    {s.label}{s.status === "failed" ? (s.move ? " (couldn't find it on the page)" : " (couldn't read this)") : ""}
                  </li>
                ))}
              </ul>
            ) : null}
            {t.answer ? <div className="assistant-a"><Prose text={t.answer} /></div> : t.pending && !t.steps.length ? <p className="assistant-wait">Thinking…</p> : null}
            {t.cards.map((c) => <ChangeCard key={c.id} card={c} onDecide={(v) => void decide(c, v)} />)}
            {t.error ? <p className="assistant-error" role="alert">{t.error}</p> : null}
          </section>
        ))}
      </div>
      <form className="assistant-form" onSubmit={submit}>
        <textarea aria-label="Your question" ref={input} rows={2} value={draft} maxLength={4000} placeholder="Ask a question"
          onChange={(e) => setDraft(e.target.value)} onKeyDown={onKey} />
        <button type="submit" disabled={busy || !draft.trim()}>Ask</button>
      </form>
      <p className="assistant-note">To answer, your question and the figures it needs are sent to Anthropic. It can suggest changes, but only you can apply them.</p>
    </aside>
  );
}

export function AskButton({ open, onClick, label, children }: {
  open: boolean; onClick: (e: { currentTarget: HTMLElement }) => void; label?: string; children?: ReactNode;
}) {
  return (
    <button type="button" className="assistant-toggle" aria-expanded={open} aria-label={label} onClick={onClick}>
      {askIcon}{children}
    </button>
  );
}

const AFTER: Record<Card["state"], string> = {
  open: "", applying: "Working…", applied: "Applied.", cancelled: "Cancelled. Nothing changed.",
  failed: "Not applied.", expired: "This suggestion expired, so nothing changed. Ask again if you still want it.",
};

/** One suggested change, exactly as the server described it. Only these buttons can make it happen. */
function ChangeCard({ card, onDecide }: { card: Card; onDecide: (verb: "apply" | "cancel") => void }) {
  const open = card.state === "open";
  return (
    <section className={`assistant-card ${card.state}`} aria-label={`Suggested change: ${card.title}`}>
      <p className="assistant-card-title">{card.title}</p>
      <dl>
        {card.changes.map((c, i) => (
          <div key={i}>
            <dt>{c.what}</dt>
            <dd><span className="was">{c.before}</span><span aria-hidden="true"> → </span><span className="sr-only"> becomes </span><span className="now">{c.after}</span></dd>
          </div>
        ))}
      </dl>
      {card.notes.map((n, i) => <p key={i} className="assistant-card-note">{n}</p>)}
      {open || card.state === "applying" ? (
        <div className="row">
          <button type="button" onClick={() => onDecide("apply")} disabled={!open}>Apply</button>
          <button type="button" className="secondary" onClick={() => onDecide("cancel")} disabled={!open}>Cancel</button>
        </div>
      ) : null}
      {card.state !== "open" ? <p className="assistant-card-state" role="status">{AFTER[card.state]}{card.outcome ? ` ${card.outcome}` : ""}</p> : null}
      {card.state === "open" && card.outcome ? <p className="assistant-error" role="alert">{card.outcome}</p> : null}
    </section>
  );
}
