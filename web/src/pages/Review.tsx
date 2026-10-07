import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api";
import { Alert, Async, ErrorBox, PageHeader, Pill } from "../components/ui";
import { formatConf, titleCase } from "../format";
import type { ReviewCount, ReviewItem, ReviewOptions } from "../types";

export default function Review() {
  const [audit, setAudit] = useState(false);
  const [auditN, setAuditN] = useState(10);
  const count = useQuery({ queryKey: ["review-count"], queryFn: () => api.get<ReviewCount>("/api/review/count") });
  const options = useQuery({ queryKey: ["review-options"], queryFn: () => api.get<ReviewOptions>("/api/review/options") });
  const items = useQuery({
    queryKey: ["review-items", audit, auditN],
    queryFn: () => (audit ? api.get<ReviewItem[]>("/api/review/audit", { n: auditN }) : api.get<ReviewItem[]>("/api/review/queue", { limit: 25 })),
    staleTime: 0,
  });
  return (
    <>
      <PageHeader title="Weekly review" subtitle="Accept the suggestion, or correct it. Every answer becomes a confirmed label." />
      {count.data ? <p className="muted">{count.data.needs_review} need review · {count.data.flagged} flagged</p> : null}
      <div className="row" style={{ margin: "8px 0 14px" }}>
        <label className={`chip ${!audit ? "on" : ""}`}><input type="radio" checked={!audit} onChange={() => setAudit(false)} /> Queue</label>
        <label className={`chip ${audit ? "on" : ""}`}><input type="radio" checked={audit} onChange={() => setAudit(true)} /> Audit sample (random auto-applied)</label>
        {audit ? <label>Sample size <input type="number" min={5} max={50} value={auditN} onChange={(e) => setAuditN(Math.max(5, Math.min(50, Number(e.target.value) || 10)))} style={{ width: 70 }} /></label> : null}
      </div>
      <Async q={items}>
        {(list) => list.length === 0 ? <Alert kind="good">Nothing waiting. Every entry is settled.</Alert> : (
          <div className="stack">{list.map((it) => <Item key={it.id} item={it} options={options.data} />)}</div>
        )}
      </Async>
    </>
  );
}

function Item({ item, options }: { item: ReviewItem; options: ReviewOptions | undefined }) {
  const qc = useQueryClient();
  const s = item.suggestion;
  const [editing, setEditing] = useState(false);
  const [flow, setFlow] = useState(s.flow_type);
  const [category, setCategory] = useState(s.category ?? "");
  const [always, setAlways] = useState(false);
  const [reimb, setReimb] = useState("is_reimbursable" in s.tags);
  const done = () => { void qc.invalidateQueries({ queryKey: ["review-items"] }); void qc.invalidateQueries({ queryKey: ["review-count"] }); void qc.invalidateQueries({ queryKey: ["overview"] }); };
  const accept = useMutation({ mutationFn: () => api.post(`/api/review/${item.id}/accept`), onSuccess: done });
  const correct = useMutation({
    mutationFn: () => api.post<{ rule_created: string | null }>(`/api/review/${item.id}/correct`, {
      flow_type: flow, category: flow === "spending" ? category : null, always, tags: flow === "spending" ? { is_reimbursable: reimb } : null,
    }),
    onSuccess: done,
  });
  const conf = [s.flow_type_conf, s.category_conf].filter((x) => x !== null).map(formatConf).join(" / ");
  const tags = Object.keys(s.tags);
  const busy = accept.isPending || correct.isPending;
  return (
    <article className="card review-item" aria-label={`${item.merchant} ${item.amount}`}>
      <div className="row between">
        <div><strong>{item.merchant}</strong><div className="muted small">{item.date} · {item.account} · {item.plaid_category ?? "no Plaid category"}</div></div>
        <div className="amount">{item.amount}</div>
      </div>
      <div>
        Suggested: <strong>{titleCase(s.flow_type)}</strong>{s.category ? <> / <strong>{titleCase(s.category)}</strong></> : null}
        <span className="muted small"> · confidence {conf || "–"} · {s.source}</span>
        {tags.map((t) => <span key={t}> <Pill kind="warn">{titleCase(t)}</Pill></span>)}
        {item.always_ask_merchant ? <span> <Pill>always-ask merchant</Pill></span> : null}
      </div>
      {s.reason ? <div className="muted small">Why it's here: {s.reason}</div> : null}
      <div className="row">
        <button onClick={() => accept.mutate()} disabled={busy}>Accept</button>
        <button className="secondary" onClick={() => setEditing(!editing)} aria-expanded={editing}>Correct</button>
      </div>
      {editing && options ? (
        <div className="stack">
          <div className="row">
            <label>Type <select value={flow} onChange={(e) => setFlow(e.target.value)}>{options.flow_types.map((f) => <option key={f} value={f}>{titleCase(f)}</option>)}</select></label>
            {flow === "spending" ? (
              <label>Category <select value={category} onChange={(e) => setCategory(e.target.value)}>
                <option value="" disabled>Choose…</option>{options.categories.map((c) => <option key={c} value={c}>{titleCase(c)}</option>)}</select></label>
            ) : null}
          </div>
          <div className="row">
            {flow === "spending" ? <label className="chip"><input type="checkbox" checked={reimb} onChange={(e) => setReimb(e.target.checked)} /> Reimbursable work expense</label> : null}
            <label className="chip"><input type="checkbox" checked={always} onChange={(e) => setAlways(e.target.checked)} /> Always apply to “{item.merchant}”</label>
          </div>
          <div><button onClick={() => correct.mutate()} disabled={busy || (flow === "spending" && !category)}>Save correction</button></div>
        </div>
      ) : null}
      {accept.isError ? <ErrorBox error={accept.error} /> : null}
      {correct.isError ? <ErrorBox error={correct.error} /> : null}
    </article>
  );
}
