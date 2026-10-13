import { useQuery } from "@tanstack/react-query";
import { Fragment, useEffect, useRef, useState, type FormEvent, type KeyboardEvent, type ReactNode } from "react";
import { api, ApiError } from "../api";

/**
 * The assistant: a side panel where the person asks questions about their own money in plain words. It can look things
 * up (the lookups show as a running list under each answer) but it cannot change anything. Hidden entirely until the
 * server says it is set up (GET /api/agent).
 */

type Step = { id: string; label: string; status: "running" | "done" | "failed" };
type Turn = { question: string; answer: string; steps: Step[]; error?: string; pending: boolean };
type Event =
  | { type: "conversation"; id: number; title: string }
  | { type: "text"; delta: string }
  | { type: "tool"; id: string; name?: string; label?: string; status: Step["status"] }
  | { type: "error"; message: string }
  | { type: "done" };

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

export function AssistantPanel({ onClose }: { onClose: () => void }) {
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
    else if (e.type === "error") update((t) => ({ ...t, error: e.message }));
  }

  async function ask(question: string) {
    const q = question.trim();
    if (!q || busy) return;
    setDraft("");
    setTurns((ts) => [...ts, { question: q, answer: "", steps: [], pending: true }]);
    try {
      await api.stream("/api/agent/chat", { message: q, conversation_id: conversation }, onEvent);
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
              <ul className="assistant-steps" aria-label="Lookups">
                {t.steps.map((s) => <li key={s.id} className={s.status}>{s.label}{s.status === "failed" ? " (couldn't read this)" : ""}</li>)}
              </ul>
            ) : null}
            {t.answer ? <div className="assistant-a"><Prose text={t.answer} /></div> : t.pending && !t.steps.length ? <p className="assistant-wait">Thinking…</p> : null}
            {t.error ? <p className="assistant-error" role="alert">{t.error}</p> : null}
          </section>
        ))}
      </div>
      <form className="assistant-form" onSubmit={submit}>
        <textarea aria-label="Your question" ref={input} rows={2} value={draft} maxLength={4000} placeholder="Ask a question"
          onChange={(e) => setDraft(e.target.value)} onKeyDown={onKey} />
        <button type="submit" disabled={busy || !draft.trim()}>Ask</button>
      </form>
      <p className="assistant-note">To answer, your question and the figures it needs are sent to Anthropic. The assistant can read your data but not change it.</p>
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
