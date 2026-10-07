import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api";
import { PrivacyToggle } from "../components/privacy";
import { useToast } from "../components/toast";
import { Async, ErrorBox, PageHeader } from "../components/ui";
import { centsToInput, daysBetween, formatCents, formatCompact, formatDay, formatWhole, parseDollars, timeAgo, todayIso } from "../format";
import { useNarrow } from "../components/charts";
import { CLASS_COLORS } from "../palette";
import type { AccountClass, AccountRow, NetWorth, NetWorthPoint, SyncRun } from "../types";
import { monthChange } from "./Overview";

const OWN: { cls: AccountClass; label: string }[] = [
  { cls: "cash", label: "Cash" }, { cls: "investment", label: "Investments" }, { cls: "retirement", label: "Retirement" }, { cls: "hsa", label: "HSA" },
];
const RANGES = [{ n: 3, label: "3M" }, { n: 6, label: "6M" }, { n: 12, label: "1Y" }, { n: 0, label: "All" }];

/** The last `months` month-end points (plus today's), or all of them for 0. */
export function inRange(points: NetWorthPoint[], months: number): NetWorthPoint[] {
  return months ? points.slice(-(months + 1)) : points;
}

/** Bank connections from the account list: one per linked item, plus the hand-entered accounts. */
export function connections(accounts: AccountRow[]) {
  const items = new Map<number, { institution: string; status: string; last: string | null; count: number }>();
  for (const a of accounts) {
    if (a.item_id === null) continue;
    const c = items.get(a.item_id) ?? { institution: a.institution, status: a.status, last: a.last_synced_at, count: 0 };
    c.count += 1;
    items.set(a.item_id, c);
  }
  return { linked: [...items.values()], manual: accounts.filter((a) => a.manual) };
}

// The daily refresh runs at 13:30 UTC (vercel.json). Shown in local time for today, so daylight saving is right.
const syncTime = () => { const d = new Date(); return new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate(), 13, 30)).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" }); };

export default function Wealth() {
  const nw = useQuery({ queryKey: ["networth"], queryFn: () => api.get<NetWorth>("/api/insights/networth") });
  const series = useQuery({ queryKey: ["networth-series"], queryFn: () => api.get<NetWorthPoint[]>("/api/insights/networth/series") });
  const [toast, show] = useToast();
  return (
    <>
      <div className="page-top"><span className="eyebrow">Wealth</span><PrivacyToggle /></div>
      <PageHeader title="Wealth" />
      <Async q={nw}>
        {(d) => (
          <div className="tab-body">
            <Trend total={d.total} points={series.data} />
            <div className="ledger">
              <div className="tab-body flush">
                <Holdings title="What you own" groups={OWN.map((g) => ({ label: g.label, accounts: d.accounts.filter((a) => a.class === g.cls) }))} sign={1} onSaved={show} />
                <Holdings title="What you owe" groups={[{ label: "Credit cards", accounts: d.accounts.filter((a) => a.class === "credit") }]} sign={-1} onSaved={show} />
              </div>
              <div className="tab-body flush">
                <Connections accounts={d.accounts} />
                <SyncPanel onDone={show} />
              </div>
            </div>
          </div>
        )}
      </Async>
      {toast}
    </>
  );
}

function Trend({ total, points }: { total: number; points: NetWorthPoint[] | undefined }) {
  const [view, setView] = useState<"total" | "type">("total");
  const [range, setRange] = useState(12);
  const month = points ? monthChange(points) : null;
  const shown = points ? inRange(points, range) : [];
  const firstComplete = shown.find((p) => p.complete);
  const last = shown[shown.length - 1];
  const sinceStart = firstComplete && last && firstComplete !== last ? { delta: last.total - firstComplete.total, since: firstComplete.date } : null;
  const startsLate = shown.length > 0 && !shown[0]?.complete && firstComplete;
  return (
    <section className="card hero" aria-label="Net worth over time">
      <div className="hero-top">
        <div>
          <div className="k">Net worth</div>
          <div className="v amt" title={formatCents(total)}>{formatCompact(total)}</div>
          <div className="deltas">
            {month ? <Delta cents={month.delta} text="in a month" /> : null}
            {sinceStart && range !== 1 ? <Delta cents={sinceStart.delta} text={`since ${formatDay(sinceStart.since)}${sinceStart.since.slice(0, 4) !== todayIso().slice(0, 4) ? `, ${sinceStart.since.slice(0, 4)}` : ""}`} /> : null}
          </div>
        </div>
        <div className="controls">
          <div className="seg" role="group" aria-label="View">
            <button type="button" aria-pressed={view === "total"} onClick={() => setView("total")}>Total</button>
            <button type="button" aria-pressed={view === "type"} onClick={() => setView("type")}>By type</button>
          </div>
          <div className="seg" role="group" aria-label="Range">
            {RANGES.map((r) => <button key={r.label} type="button" aria-pressed={range === r.n} onClick={() => setRange(r.n)}>{r.label}</button>)}
          </div>
        </div>
      </div>
      {!points ? <div className="skeleton" style={{ height: 220, marginTop: 16 }} /> : shown.length < 2 ? (
        <p className="muted small">Not enough history yet. The chart fills in month by month.</p>
      ) : view === "total" ? <TotalChart points={shown} /> : <StackChart points={shown} />}
      {view === "type" ? (
        <div className="legend">{[...OWN, { cls: "credit" as AccountClass, label: "Cards" }].map((g) => <span key={g.cls}><i style={{ background: CLASS_COLORS[g.cls] }} />{g.label}</span>)}</div>
      ) : null}
      {startsLate ? <div className="note">Some balances only start on {formatDay(firstComplete.date)}, when they were first connected or entered, so the total line starts there. Nothing earlier is estimated.</div> : null}
    </section>
  );
}

function Delta({ cents, text }: { cents: number; text: string }) {
  if (Math.abs(cents) < 100) return <span className="delta flat">Unchanged {text}</span>;
  return <span className={`delta ${cents < 0 ? "down" : ""}`}>{cents > 0 ? "↑" : "↓"} <span className="amt">{formatWhole(Math.abs(cents))}</span> {text}</span>;
}

const H = 230, R = 14, T = 14, B = 26;
// Width and left margin depend on the screen (see useNarrow); everything else is fixed.
interface Frame { W: number; L: number }
const xAt = (f: Frame, k: number, n: number) => f.L + (n === 1 ? 0 : (k / (n - 1)) * (f.W - f.L - R));
function useFrame(): Frame { return useNarrow() ? { W: 380, L: 44 } : { W: 760, L: 56 }; }
const short = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString("en-US", { month: "short" });
const kLabel = (c: number) => `${c < 0 ? "−" : ""}$${Math.round(Math.abs(c) / 100_000)}k`;

function XLabels({ points, f }: { points: NetWorthPoint[]; f: Frame }) {
  const every = Math.ceil(points.length / (f.W < 500 ? 5 : 12));
  return <>{points.map((p, k) => (k % every === (points.length - 1) % every ? <text key={p.date} x={xAt(f, k, points.length)} y={H - 6} textAnchor="middle">{short(p.date)}</text> : null))}</>;
}

function TotalChart({ points }: { points: NetWorthPoint[] }) {
  const f = useFrame();
  const ok = points.map((p, k) => ({ p, k })).filter(({ p }) => p.complete);
  if (ok.length < 2) return <p className="muted small">Not enough complete months yet to draw the total.</p>;
  const vals = ok.map(({ p }) => p.total);
  const lo = Math.min(...vals), hi = Math.max(...vals), pad = (hi - lo) * 0.08 || Math.abs(hi) * 0.02 || 1;
  const y = (v: number) => T + (1 - (v - (lo - pad)) / (hi - lo + 2 * pad)) * (H - T - B);
  const line = ok.map(({ p, k }, i) => `${i ? "L" : "M"}${xAt(f, k, points.length).toFixed(1)} ${y(p.total).toFixed(1)}`).join(" ");
  const first = ok[0] as { k: number }, end = ok[ok.length - 1] as { p: NetWorthPoint; k: number };
  const ticks = [lo, (lo + hi) / 2, hi];
  return (
    <svg className="chart worth-chart" viewBox={`0 0 ${f.W} ${H}`} role="img" aria-label={`Net worth from ${formatCompact(vals[0] as number)} to ${formatCompact(end.p.total)}`}>
      {ticks.map((t) => <g key={t}><line x1={f.L} x2={f.W - R} y1={y(t)} y2={y(t)} className="grid" /><text x={f.L - 8} y={y(t) + 4} textAnchor="end" className="amt">{kLabel(t)}</text></g>)}
      <path d={`${line} L${xAt(f, end.k, points.length)} ${H - B} L${xAt(f, first.k, points.length)} ${H - B} Z`} className="spark-fill" />
      <path d={line} className="spark-line" />
      <circle cx={xAt(f, end.k, points.length)} cy={y(end.p.total)} r={8} className="spark-halo" />
      <circle cx={xAt(f, end.k, points.length)} cy={y(end.p.total)} r={4} className="spark-dot" />
      <XLabels points={points} f={f} />
    </svg>
  );
}

function StackChart({ points }: { points: NetWorthPoint[] }) {
  const f = useFrame();
  const pos = points.map((p) => OWN.reduce((s, g) => s + Math.max(0, p.by_class[g.cls] ?? 0), 0));
  const neg = points.map((p) => Math.min(0, p.by_class.credit ?? 0));
  const hi = Math.max(1, ...pos) * 1.03, lo = Math.min(0, ...neg) * 1.1;
  const y = (v: number) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
  const n = points.length;
  const base = points.map(() => 0);
  const bands = OWN.map((g) => {
    const top = points.map((p, k) => (base[k] as number) + Math.max(0, p.by_class[g.cls] ?? 0));
    const d = top.map((v, k) => `${k ? "L" : "M"}${xAt(f, k, n).toFixed(1)} ${y(v).toFixed(1)}`).join(" ")
      + " " + base.map((v, k) => `L${xAt(f, k, n).toFixed(1)} ${y(v).toFixed(1)}`).reverse().join(" ") + " Z";
    top.forEach((v, k) => { base[k] = v; });
    return <path key={g.cls} d={d} fill={CLASS_COLORS[g.cls]} className="band" />;
  });
  const debt = neg.map((v, k) => `${k ? "L" : "M"}${xAt(f, k, n).toFixed(1)} ${y(v).toFixed(1)}`).join(" ") + ` L${xAt(f, n - 1, n)} ${y(0)} L${xAt(f, 0, n)} ${y(0)} Z`;
  return (
    <svg className="chart worth-chart" viewBox={`0 0 ${f.W} ${H}`} role="img" aria-label="Net worth by account type">
      {[0, hi / 2, hi / 1.03].map((t) => <g key={t}><line x1={f.L} x2={f.W - R} y1={y(t)} y2={y(t)} className="grid" /><text x={f.L - 8} y={y(t) + 4} textAnchor="end" className="amt">{kLabel(t)}</text></g>)}
      {bands}
      <path d={debt} fill={CLASS_COLORS.credit} className="band" />
      <line x1={f.L} x2={f.W - R} y1={y(0)} y2={y(0)} className="zero" />
      <XLabels points={points} f={f} />
    </svg>
  );
}

function Holdings({ title, groups, sign, onSaved }: { title: string; groups: { label: string; accounts: AccountRow[] }[]; sign: 1 | -1; onSaved: (m: string) => void }) {
  const shown = groups.filter((g) => g.accounts.length);
  const total = shown.reduce((s, g) => s + g.accounts.reduce((t, a) => t + (a.balance_cents ?? 0), 0), 0) * sign;
  if (!shown.length) return null;
  return (
    <section aria-label={title}>
      <div className="sec-head"><h2>{title}</h2><span className="note amt">{formatCents(total)}</span></div>
      <div className="card holdings">
        {shown.map((g) => (
          <div key={g.label} className="acc-group">
            <h3><span>{g.label}</span><span className="amt">{formatCents(g.accounts.reduce((s, a) => s + (a.balance_cents ?? 0), 0) * sign)}</span></h3>
            {g.accounts.map((a) => <Account key={a.id} a={a} sign={sign} onSaved={onSaved} />)}
          </div>
        ))}
        <div className="total-row"><span>Total {sign > 0 ? "you own" : "you owe"}</span><span className="amt">{formatCents(total)}</span></div>
      </div>
    </section>
  );
}

function Account({ a, sign, onSaved }: { a: AccountRow; sign: 1 | -1; onSaved: (m: string) => void }) {
  const qc = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: (cents: number) => api.post(`/api/accounts/${a.id}/balance`, { balance: centsToInput(cents), date: todayIso() }),
    onSuccess: (_, cents) => { setEditing(false); onSaved(`${a.name} updated to ${formatCents(cents)}`); void qc.invalidateQueries(); },
  });
  const weeks = a.as_of ? Math.round(daysBetween(a.as_of, todayIso()) / 7) : null;
  const sub = a.manual
    ? a.as_of ? `Entered by you on ${formatDay(a.as_of)}${a.stale && weeks ? `, ${weeks} weeks ago` : ""}` : "No balance entered yet"
    : a.status === "healthy" ? `${a.institution} · updated ${timeAgo(a.last_synced_at)}`
    : `${a.institution} · as of ${formatDay(a.as_of)}, ${a.status === "login_required" ? "sign-in expired" : "connection needs attention"}`;
  const stale = a.stale || (!a.manual && a.status !== "healthy");
  return (
    <div className="acc">
      <span className="mono" style={{ background: CLASS_COLORS[a.class] }} aria-hidden="true">{(a.manual ? a.name : a.institution).slice(0, 1)}</span>
      <span className="who"><b>{a.name}{a.mask ? ` ··${a.mask}` : ""}</b><small className={stale ? "stale" : ""}>{sub}</small></span>
      <span className="bal">
        {a.balance_cents === null ? <span className="muted">–</span> : <span className="amt">{formatCents(a.balance_cents * sign)}</span>}
        {a.manual && !editing ? <button type="button" className="link-btn" onClick={() => { setText(""); setErr(null); setEditing(true); }}>{a.as_of ? "Update" : "Add balance"}</button> : null}
      </span>
      {editing ? (
        <form className="acc-form" onSubmit={(e) => {
          e.preventDefault();
          const v = parseDollars(text);
          if (v === null) { setErr("Enter an amount like 12,345.67"); return; }
          setErr(null); save.mutate(v);
        }}>
          <label>New balance <span>$<input className="money-in" autoFocus inputMode="decimal" placeholder="12,345.67" value={text} onChange={(e) => setText(e.target.value)} aria-invalid={Boolean(err)} /></span></label>
          <span className="muted small">as of today</span>
          <button className="small" disabled={save.isPending}>{save.isPending ? "Saving…" : "Save"}</button>
          <button type="button" className="link-btn" onClick={() => setEditing(false)}>Cancel</button>
          {err ? <span className="neg small">{err}</span> : null}
          {save.isError ? <ErrorBox error={save.error} /> : null}
        </form>
      ) : null}
    </div>
  );
}

function Connections({ accounts }: { accounts: AccountRow[] }) {
  const { linked, manual } = connections(accounts);
  return (
    <section aria-labelledby="conn-h">
      <div className="sec-head"><h2 id="conn-h">Connections</h2><a className="small" href="/link">Connect another bank</a></div>
      <ul className="conns">
        {linked.map((c) => {
          const ok = c.status === "healthy";
          return (
            <li key={c.institution} className={`card conn ${ok ? "" : "attn"}`}>
              <span className="dot" aria-hidden="true" />
              <div role={ok ? undefined : "alert"}>
                <b>{c.institution}</b>
                <span className="s">{ok ? `${c.count} account${c.count === 1 ? "" : "s"} · synced ${timeAgo(c.last)}` : c.status === "login_required" ? "Sign-in expired. New transactions are paused." : "This connection needs attention."}</span>
              </div>
              {ok ? <span className="pill good">Up to date</span> : <a className="btn small" href="/link">Reconnect</a>}
            </li>
          );
        })}
        {manual.length ? (
          <li className="card conn manual">
            <span className="dot" aria-hidden="true" />
            <div><b>Entered by you</b><span className="s">{manual.map((a) => a.name).join(", ")} · updated by hand</span></div>
            <span className="pill">Manual</span>
          </li>
        ) : null}
      </ul>
    </section>
  );
}

const TRIGGER: Record<string, string> = { cron: "automatic", api: "by you", cli: "from the command line" };

function SyncPanel({ onDone }: { onDone: (m: string) => void }) {
  const qc = useQueryClient();
  const runs = useQuery({ queryKey: ["sync-runs"], queryFn: () => api.get<SyncRun[]>("/api/sync/runs", { limit: 5 }) });
  const sync = useMutation({
    mutationFn: () => api.post<{ run_id: number; status: string }>("/api/sync"),
    onSuccess: (r) => { onDone(r.status === "ok" ? "Updated just now" : `Update finished: ${r.status}`); void qc.invalidateQueries(); },
  });
  return (
    <section className="card sync" aria-labelledby="sync-h">
      <div className="row">
        <div><h2 id="sync-h">Update now</h2><span className="small muted">Runs automatically every day around {syncTime()}.</span></div>
        <button type="button" className="secondary small" onClick={() => sync.mutate()} disabled={sync.isPending}>{sync.isPending ? "Syncing…" : "Sync now"}</button>
      </div>
      {sync.isPending ? <p className="small muted" role="status">Fetching new transactions, sorting them and matching transfers. This can take a minute.</p> : null}
      {sync.isError ? <ErrorBox error={sync.error} /> : null}
      {runs.data?.length ? (
        <details className="history">
          <summary>Recent updates</summary>
          <ul>
            {runs.data.map((r) => (
              <li key={r.id}><span>{timeAgo(r.started_at)} · {TRIGGER[r.trigger] ?? r.trigger}</span><span className={r.status === "ok" ? "" : r.status === "running" ? "muted" : "neg"}>{r.status === "ok" ? "Done" : r.status === "running" ? "Running" : "Didn't finish"}</span></li>
            ))}
          </ul>
        </details>
      ) : null}
    </section>
  );
}
