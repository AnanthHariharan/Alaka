import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../../api";
import { MonthBars } from "../../components/charts";
import { useToast } from "../../components/toast";
import { Async, ErrorBox } from "../../components/ui";
import { currentMonth, formatCents, formatDay, formatWhole, label, monthEnd, monthShort, shiftMonth, todayIso } from "../../format";
import type { DrillTx, MonthSummary, NetWorth, ReviewOptions } from "../../types";
import { samePointLastMonth } from "../Overview";

type Basis = "net" | "net_of_reimbursed";

/** The stretch to compare with: the same days of last month while a month is in progress, else the whole previous month. */
export function comparisonRange(month: string, today = todayIso()): { start: string; end: string; label: string } {
  if (month === today.slice(0, 7)) {
    const r = samePointLastMonth(today);
    return { ...r, label: `vs. ${monthShort(r.start.slice(0, 7))} 1–${Number(r.end.slice(8))}` };
  }
  const prev = shiftMonth(month, -1);
  return { start: `${prev}-01`, end: monthEnd(prev), label: `vs. ${new Date(`${prev}-15T12:00:00`).toLocaleDateString("en-US", { month: "long" })}` };
}

export interface SpendRow { category: string; cents: number; before: number }
export function spendRows(now: MonthSummary | undefined, before: MonthSummary | undefined, basis: Basis): SpendRow[] {
  if (!now) return [];
  return Object.entries(now.by_category)
    .filter(([c, v]) => c !== "(unattributed)" && v[basis] > 0)
    .map(([category, v]) => ({ category, cents: v[basis], before: before?.by_category[category]?.[basis] ?? 0 }))
    .sort((a, b) => b.cents - a.cents);
}

export default function Spending({ month }: { month: string }) {
  const [account, setAccount] = useState<number | null>(null);
  const [basis, setBasis] = useState<Basis>("net");
  const [open, setOpen] = useState<string | null>(null);
  // The assistant (and any link) can point at one transaction: ?category=…&tx=… opens that category and marks the row.
  const [params] = useSearchParams();
  const wantCategory = params.get("category");
  const wantTx = Number(params.get("tx")) || null;
  useEffect(() => { if (wantCategory) setOpen(wantCategory); }, [wantCategory, wantTx]);
  const today = todayIso();
  const end = month === currentMonth() ? today : monthEnd(month);
  const cmp = comparisonRange(month, today);
  const ids = account === null ? [] : [account];

  const nw = useQuery({ queryKey: ["networth"], queryFn: () => api.get<NetWorth>("/api/insights/networth") });
  const now = useQuery({ queryKey: ["spending-range", `${month}-01`, end, ids], queryFn: () => api.get<MonthSummary[]>("/api/insights/spending", { start: `${month}-01`, end, account_id: ids }) });
  const before = useQuery({ queryKey: ["spending-range", cmp.start, cmp.end, ids], queryFn: () => api.get<MonthSummary[]>("/api/insights/spending", { start: cmp.start, end: cmp.end, account_id: ids }) });
  const hist = useQuery({ queryKey: ["spending-range", `${shiftMonth(month, -5)}-01`, end, ids], queryFn: () => api.get<MonthSummary[]>("/api/insights/spending", { start: `${shiftMonth(month, -5)}-01`, end, account_id: ids }) });
  const selectable = (nw.data?.accounts ?? []).filter((a) => ["cash", "credit", "hsa"].includes(a.class) && !a.manual);

  return (
    <div className="tab-body">
      <div className="controls">
        <label className="inline-label">Accounts
          <select className="sel" value={account ?? ""} onChange={(e) => { setAccount(e.target.value ? Number(e.target.value) : null); setOpen(null); }}>
            <option value="">All accounts</option>
            {selectable.map((a) => <option key={a.id} value={a.id}>{a.institution} · {a.name}{a.mask ? ` ··${a.mask}` : ""}</option>)}
          </select>
        </label>
        <label className="switch"><input type="checkbox" checked={basis === "net_of_reimbursed"} onChange={(e) => setBasis(e.target.checked ? "net_of_reimbursed" : "net")} /> Subtract money I was paid back</label>
      </div>
      <Async q={now}>
        {(data) => {
          const m = data[0];
          const prev = before.data?.[0];
          if (!m) return <p className="muted">No data for this month.</p>;
          const spent = basis === "net" ? m.net : m.net_of_reimbursements;
          const prevSpent = prev ? (basis === "net" ? prev.net : prev.net_of_reimbursements) : null;
          const rows = spendRows(m, prev, basis);
          const diff = prevSpent === null ? null : spent - prevSpent;
          return (
            <>
              <div className="card strip">
                <div>
                  <div className="k">Spent{month === currentMonth() ? " so far" : ""}</div>
                  <div className="v amt">{formatWhole(spent)}</div>
                  <div className="h">After <span className="amt">{formatWhole(m.refunds)}</span> in refunds{basis === "net_of_reimbursed" && m.reimbursements ? <> and <span className="amt">{formatWhole(m.reimbursements)}</span> paid back</> : null}</div>
                </div>
                <div>
                  <div className="k">{cmp.label}</div>
                  {diff === null ? <div className="v muted">–</div> : (
                    <div className={`v amt ${Math.abs(diff) < 100 ? "" : diff > 0 ? "up" : "pos"}`}>{Math.abs(diff) < 100 ? "Same" : `${diff > 0 ? "↑" : "↓"} ${formatWhole(Math.abs(diff))}`}</div>
                  )}
                  <div className="h">{month === currentMonth() ? "Same days last month, so early rent doesn't skew it" : "Whole month against whole month"}</div>
                </div>
                <div>
                  {m.unresolved.count ? (
                    <><div className="k">Still being sorted</div><div className="v">{m.unresolved.count}</div><div className="h">Totals may shift a little until they're sorted in the Inbox</div></>
                  ) : (
                    <><div className="k">Transfers and card payments</div><div className="v muted small-v">Not counted</div><div className="h">Moving your own money isn't spending</div></>
                  )}
                </div>
              </div>

              <section>
                <div className="sec-head"><h2>By category</h2><span className="note">Select one to see its transactions</span></div>
                {rows.length === 0 ? <p className="muted">No spending this month.</p> : (
                  <ul className="card cats">
                    {rows.map((r) => (
                      <li key={r.category}>
                        <button type="button" className="cat-row" aria-expanded={open === r.category} onClick={() => setOpen(open === r.category ? null : r.category)}>
                          <span className="name">{label(r.category)}</span>
                          <span className="bar-mini"><i style={{ width: `${(r.cents / (rows[0]?.cents || 1)) * 100}%` }} /></span>
                          <span className="amt-col"><b className="amt">{formatWhole(r.cents)}</b><Change cents={prev ? r.cents - r.before : null} /></span>
                          <svg className="i chev" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>
                        </button>
                        {open === r.category ? <Transactions month={month} category={r.category} accounts={ids} highlight={wantTx} /> : null}
                      </li>
                    ))}
                  </ul>
                )}
                {m.by_category["(unattributed)"]?.[basis] ? (
                  <p className="muted small"><span className="amt">{formatWhole(m.by_category["(unattributed)"][basis])}</span> isn't in a category yet (refunds or spending without one).</p>
                ) : null}
              </section>
            </>
          );
        }}
      </Async>
      {hist.data ? (
        <section className="card trend" aria-label="Spending over the last six months">
          <div className="sec-head"><h2>Last six months</h2><span className="note">After refunds</span></div>
          <MonthBars label="Spending by month" active={month}
                     data={hist.data.map((s) => ({ month: s.month, cents: basis === "net" ? s.net : s.net_of_reimbursements, partial: s.month === currentMonth() }))} />
        </section>
      ) : null}
    </div>
  );
}

function Change({ cents }: { cents: number | null }) {
  if (cents === null) return null;
  if (Math.abs(cents) < 100) return <span className="muted">same</span>;
  return cents > 0
    ? <span className="up">↑ <span className="amt">{formatWhole(cents)}</span></span>
    : <span className="pos">↓ <span className="amt">{formatWhole(-cents)}</span></span>;
}

function Transactions({ month, category, accounts, highlight }: { month: string; category: string; accounts: number[]; highlight: number | null }) {
  const qc = useQueryClient();
  const [toast, show] = useToast();
  const q = useQuery({ queryKey: ["drill", month, category, accounts], queryFn: () => api.get<DrillTx[]>("/api/insights/transactions", { month, category, account_id: accounts }) });
  const options = useQuery({ queryKey: ["review-options"], queryFn: () => api.get<ReviewOptions>("/api/review/options") });
  const move = useMutation({
    mutationFn: ({ id, to }: { id: number; to: string }) => api.post(`/api/review/${id}/correct`, { flow_type: "spending", category: to, always: false, tags: null }),
    onSuccess: (_, v) => {
      show(`Moved to ${label(v.to)}`);
      for (const k of ["drill", "spending-range", "overview", "budget-status", "review-count"]) void qc.invalidateQueries({ queryKey: [k] });
    },
  });
  return (
    <div className="txs-wrap">
      <Async q={q}>
        {(rows) => rows.length === 0 ? <p className="muted small" style={{ margin: "10px 0" }}>No transactions.</p> : (
          <ul className="txs">
            {rows.map((t) => (
              <li key={t.id} data-tx={t.id} className={t.id === highlight ? "flash" : undefined}
                  ref={t.id === highlight ? (el) => el?.scrollIntoView?.({ block: "center", behavior: "smooth" }) : undefined}>
                <span className="d">{formatDay(t.date)}</span>
                <span className="m">{t.merchant}
                  <small>{t.account}{t.status === "needs_review" || t.status === "flagged" ? <> · <span className="sorting">still being sorted</span></> : null}{t.flow_type === "refund" ? " · refund" : ""}</small>
                </span>
                {options.data && t.flow_type === "spending" ? (
                  <select aria-label={`Category for ${t.merchant}`} value={t.category ?? ""} disabled={move.isPending}
                          onChange={(e) => move.mutate({ id: t.id, to: e.target.value })}>
                    {options.data.categories.map((c) => <option key={c} value={c}>{label(c)}</option>)}
                  </select>
                ) : <span />}
                <b className="amt">{t.flow_type === "refund" ? "−" : ""}{formatCents(Math.abs(t.amount_cents))}</b>
              </li>
            ))}
          </ul>
        )}
      </Async>
      {move.isError ? <ErrorBox error={move.error} /> : null}
      {toast}
    </div>
  );
}
