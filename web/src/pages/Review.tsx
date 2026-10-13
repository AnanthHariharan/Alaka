import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api";
import { Alert, Async, PageHeader } from "../components/ui";
import { PrivacyToggle } from "../components/privacy";
import { formatCents, formatDay, formatWeekday, label } from "../format";
import type { ReviewItem, ReviewOptions } from "../types";

/** Consecutive queue items from the same merchant with the same suggestion are answered together. */
export interface Group { key: string; items: ReviewItem[] }
export function groupItems(items: ReviewItem[]): Group[] {
  const out: Group[] = [];
  for (const it of items) {
    const s = it.suggestion;
    const sig = `${it.merchant}|${s.flow_type}|${s.category ?? ""}|${"is_reimbursable" in s.tags}`;
    const last = out[out.length - 1];
    if (last && last.key.startsWith(`${sig}#`)) last.items.push(it);
    else out.push({ key: `${sig}#${it.id}`, items: [it] });
  }
  return out;
}

/** The question the card asks, in plain words. */
export function questionText(it: ReviewItem): string {
  const s = it.suggestion;
  if (s.flow_type !== "spending") return `${label(s.flow_type)}?`;
  return s.category && s.category !== "other" ? `${label(s.category)}?` : "What was this for?";
}

/** Why it's being asked, phrased from what the classifier knows (the pipeline stores no reason text of its own). */
export function whyText(it: ReviewItem): string {
  const s = it.suggestion;
  const parts: string[] = [];
  if (s.reason) parts.push(s.reason);
  else if (it.always_ask_merchant) parts.push(`${it.merchant} can be many different things, so it always gets a quick check.`);
  else if (s.flow_type === "spending" && (!s.category || s.category === "other")) parts.push("There's no confident guess for the category.");
  else {
    const confs = [s.flow_type_conf, s.flow_type === "spending" ? s.category_conf : null].filter((c): c is number => c !== null);
    const c = confs.length ? Math.min(...confs) : 0;
    parts.push(c >= 0.9 ? "Very likely right. It gets a quick check before it counts." : c >= 0.7 ? "Probably right, but not certain." : "Not sure about this one.");
  }
  if ("is_reimbursable" in s.tags) parts.push("It's marked as a possible work expense. Untick that if it's personal.");
  return parts.join(" ");
}

interface Pending { ids: number[]; run: () => Promise<void>; timer: ReturnType<typeof setTimeout> }

export default function Review({ undoMs = 5000 }: { undoMs?: number }) {
  const [audit, setAudit] = useState(false);
  const options = useQuery({ queryKey: ["review-options"], queryFn: () => api.get<ReviewOptions>("/api/review/options") });
  const items = useQuery({
    queryKey: ["review-items", audit],
    queryFn: () => (audit ? api.get<ReviewItem[]>("/api/review/audit", { n: 10 }) : api.get<ReviewItem[]>("/api/review/queue", { limit: 50 })),
    staleTime: Infinity,
  });
  return (
    <>
      <div className="page-top"><span className="eyebrow">Inbox</span><PrivacyToggle /></div>
      <Async q={items}>
        {(list) => <Sorter key={String(audit)} list={list} options={options.data} audit={audit} setAudit={setAudit} undoMs={undoMs} />}
      </Async>
    </>
  );
}

function Sorter({ list, options, audit, setAudit, undoMs }: { list: ReviewItem[]; options: ReviewOptions | undefined; audit: boolean; setAudit: (a: boolean) => void; undoMs: number }) {
  const qc = useQueryClient();
  const groups = useMemo(() => groupItems(list), [list]);
  const [done, setDone] = useState<Set<number>>(new Set());
  const [skipped, setSkipped] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<{ msg: string; undo: boolean } | null>(null);
  const pending = useRef<Pending | null>(null);

  const remaining = groups.filter((g) => g.items.some((i) => !done.has(i.id)));
  const queue = [...remaining.filter((g) => !skipped.includes(g.key)), ...skipped.map((k) => remaining.find((g) => g.key === k)).filter((g): g is Group => !!g)];
  // ?tx=… (the assistant's "open this one") brings that transaction's group to the front until it is decided.
  const [params] = useSearchParams();
  const focus = Number(params.get("tx")) || null;
  const wanted = focus ? queue.find((g) => g.items.some((i) => i.id === focus)) : undefined;
  const ordered = wanted ? [wanted, ...queue.filter((g) => g !== wanted)] : queue;
  const current = ordered[0];
  const doneCount = list.filter((i) => done.has(i.id)).length;
  const left = list.length - doneCount;

  const flush = useCallback(() => {
    const p = pending.current;
    if (!p) return;
    clearTimeout(p.timer);
    pending.current = null;
    void p.run();
  }, []);
  useEffect(() => flush, [flush]); // leaving the page sends anything still waiting out its undo window

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), Math.max(undoMs, 4000));
    return () => clearTimeout(t);
  }, [toast, undoMs]);

  const save = (g: Group, send: (it: ReviewItem, first: boolean) => Promise<unknown>, what: string) => {
    flush();
    const ids = g.items.map((i) => i.id);
    setDone((d) => new Set([...d, ...ids]));
    setError(null);
    const run = async () => {
      try {
        for (const [k, it] of g.items.entries()) await send(it, k === 0);
      } catch (e) {
        setDone((d) => { const n = new Set(d); ids.forEach((id) => n.delete(id)); return n; });
        setError(`${g.items[0]?.merchant} wasn't saved: ${e instanceof Error ? e.message : "something went wrong"}`);
      } finally {
        void qc.invalidateQueries({ queryKey: ["review-count"] });
        void qc.invalidateQueries({ queryKey: ["overview"] });
      }
    };
    const timer = setTimeout(() => { if (pending.current?.ids === ids) { pending.current = null; void run(); } }, undoMs);
    pending.current = { ids, run, timer };
    if (undoMs === 0) flush();
    setToast({ msg: `${g.items[0]?.merchant}${g.items.length > 1 ? ` (${g.items.length})` : ""} saved as ${what}`, undo: undoMs > 0 });
  };

  const undo = () => {
    const p = pending.current;
    if (!p) return;
    clearTimeout(p.timer);
    pending.current = null;
    setDone((d) => { const n = new Set(d); p.ids.forEach((id) => n.delete(id)); return n; });
    setToast(null);
  };

  const skip = (g: Group) => {
    setSkipped((s) => [...s.filter((k) => k !== g.key), g.key]);
    setToast({ msg: `${g.items[0]?.merchant} moved to the end`, undo: false });
  };

  const minutes = Math.max(1, Math.round(left * 0.3));
  const subtitle = audit
    ? "A random handful of transactions that were sorted automatically. Confirm them or fix them."
    : left ? `${left} to go, about ${minutes} minute${left * 0.3 >= 1.5 ? "s" : ""}. Each answer also teaches alakā, so it asks less next time.` : undefined;

  return (
    <>
      <PageHeader title={audit ? "Spot-check past answers" : "Sort new transactions"} subtitle={subtitle} />
      {list.length > 0 && left > 0 ? (
        <div className="steps" aria-hidden="true">
          {groups.map((g) => <i key={g.key} className={g.items.every((i) => done.has(i.id)) ? "done" : g === current ? "now" : ""} />)}
        </div>
      ) : null}
      {error ? <Alert kind="bad">{error}</Alert> : null}
      <div className="inbox">
        <div aria-live="polite">
          {current && options ? (
            <Card key={current.key} group={current} options={options} onSave={save} onSkip={() => skip(current)} onUndo={undo} canSkip={ordered.length > 1} />
          ) : current ? <div className="skeleton" style={{ height: 260 }} /> : (
            <div className="card finished">
              <div className="seal" aria-hidden="true"><svg className="i" viewBox="0 0 24 24"><path d="M5 12.5l4.5 4.5L19 7.5" /></svg></div>
              {list.length === 0 && !audit ? (
                <><h2>Nothing waiting</h2><p>New transactions that need a decision show up here after each sync.</p></>
              ) : (
                <><h2>All sorted</h2><p>{audit ? "Thanks. Corrections also update the rules for next time." : `Your totals now include ${doneCount === 1 ? "this transaction" : `all ${doneCount} transactions`}.`}</p></>
              )}
              <div className="act center">
                <Link className="btn" to="/overview">Back to Overview</Link>
                <button className="secondary" onClick={() => setAudit(!audit)}>{audit ? "Back to the queue" : "Spot-check past answers"}</button>
              </div>
            </div>
          )}
        </div>
        {groups.length > 0 ? (
          <aside className="card queue" aria-label="In this batch">
            <h2>In this batch</h2>
            <ol>
              {[...groups.filter((g) => g.items.every((i) => done.has(i.id))), ...ordered].map((g) => {
                const isDone = g.items.every((i) => done.has(i.id));
                return (
                  <li key={g.key} className={isDone ? "done" : g === current ? "now" : ""}>
                    <span>{g.items[0]?.merchant}{g.items.length > 1 ? ` ×${g.items.length}` : ""}</span>
                    <span className="amt">{formatCents(g.items.reduce((s, i) => s + i.amount_cents, 0))}</span>
                  </li>
                );
              })}
            </ol>
            {!audit && left > 0 ? <button className="link-btn" onClick={() => setAudit(true)}>Spot-check past answers instead</button> : null}
          </aside>
        ) : null}
      </div>
      {toast ? (
        <div className="toast" role="status">
          <span>{toast.msg}</span>
          {toast.undo ? <button onClick={undo}>Undo</button> : null}
        </div>
      ) : null}
    </>
  );
}

function Card({ group, options, onSave, onSkip, onUndo, canSkip }: {
  group: Group; options: ReviewOptions; canSkip: boolean; onSkip: () => void; onUndo: () => void;
  onSave: (g: Group, send: (it: ReviewItem, first: boolean) => Promise<unknown>, what: string) => void;
}) {
  const first = group.items[0] as ReviewItem;
  const s = first.suggestion;
  const startReimb = "is_reimbursable" in s.tags;
  const [flow, setFlow] = useState(s.flow_type);
  const [category, setCategory] = useState<string | null>(s.flow_type === "spending" && s.category && s.category !== "other" ? s.category : null);
  const [always, setAlways] = useState(false);
  const [reimb, setReimb] = useState(startReimb);

  const cats = useMemo(() => {
    const all = options.categories;
    return s.category && all.includes(s.category) ? [s.category, ...all.filter((c) => c !== s.category)] : all;
  }, [options.categories, s.category]);
  const others = options.flow_types.filter((f) => f !== "spending");
  const unchanged = flow === s.flow_type && (flow !== "spending" || category === s.category) && reimb === startReimb && !always;
  const ready = flow !== "spending" || !!category;
  const what = flow === "spending" ? label(category) : label(flow).toLowerCase();
  const total = group.items.reduce((sum, i) => sum + i.amount_cents, 0);

  const submit = () => {
    if (!ready) return;
    onSave(group, (it, isFirst) => unchanged
      ? api.post(`/api/review/${it.id}/accept`)
      : api.post(`/api/review/${it.id}/correct`, {
          flow_type: flow, category: flow === "spending" ? category : null, always: always && isFirst,
          tags: flow === "spending" ? { is_reimbursable: reimb } : null,
        }), what);
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const t = e.target as HTMLElement;
      if (t.closest("input, select, textarea")) return;
      const k = e.key.toLowerCase();
      if (/^[1-9]$/.test(k) && cats[Number(k) - 1]) { setFlow("spending"); setCategory(cats[Number(k) - 1] as string); e.preventDefault(); }
      else if ((k === "enter" && !t.closest("button, a")) || k === "a") { submit(); e.preventDefault(); }
      else if (k === "s" && canSkip) { onSkip(); e.preventDefault(); }
      else if (k === "u") { onUndo(); e.preventDefault(); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  return (
    <article className="card sort-card" data-tx={group.items.map((i) => i.id).join(" ")} aria-label={`${first.merchant} ${formatCents(total)}`}>
      <div className="head">
        <div className="merchant">{first.merchant}</div>
        <div className="amount amt">{formatCents(total)}</div>
        <div className="meta">{group.items.length > 1 ? `${group.items.length} charges · ${first.account}` : `${formatWeekday(first.date)} · ${first.account}`}</div>
      </div>
      {group.items.length > 1 ? (
        <div className="group-dates">{group.items.map((i) => <span key={i.id} className="amt">{formatDay(i.date)} · {formatCents(i.amount_cents)}</span>)}</div>
      ) : null}
      <div className="ask">
        <div className="q">{questionText(first)}</div>
        <div className="why">{whyText(first)}{group.items.length > 1 ? " Your answer covers all of them." : ""}</div>
        <div className="choices" role="group" aria-label="Category">
          {cats.map((c, k) => (
            <button key={c} type="button" className="choice" aria-pressed={flow === "spending" && category === c} onClick={() => { setFlow("spending"); setCategory(c); }}>
              {k < 9 ? <kbd>{k + 1}</kbd> : null}{label(c)}{c === s.category && s.flow_type === "spending" ? <span className="tag">suggested</span> : null}
            </button>
          ))}
        </div>
        <div className="other" role="group" aria-label="Not spending">
          Not spending?
          {others.map((f) => (
            <button key={f} type="button" className="link-btn" aria-pressed={flow === f} onClick={() => { setFlow(f); setCategory(null); }}>{label(f)}</button>
          ))}
        </div>
      </div>
      <div className="opts">
        <label><input type="checkbox" checked={always} onChange={(e) => setAlways(e.target.checked)} /> Always sort {first.merchant} this way</label>
        {flow === "spending" ? <label><input type="checkbox" checked={reimb} onChange={(e) => setReimb(e.target.checked)} /> Work expense, I'll be paid back</label> : null}
      </div>
      <div className="act">
        <button onClick={submit} disabled={!ready}>{!ready ? "Pick a category" : unchanged ? "Looks right" : `Save as ${what}`}</button>
        {canSkip ? <button className="secondary" onClick={onSkip}>Skip for now</button> : null}
        <span className="hint"><span><kbd>Enter</kbd> save</span><span><kbd>1</kbd>–<kbd>9</kbd> category</span><span><kbd>S</kbd> skip</span><span><kbd>U</kbd> undo</span></span>
      </div>
    </article>
  );
}
