import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { Async, Bar, PageHeader } from "../components/ui";
import { PrivacyToggle } from "../components/privacy";
import { daysBetween, formatCents, formatCompact, formatDay, formatWhole, label, parseDay, timeAgo } from "../format";
import type { MonthSummary, NetWorth, NetWorthPoint, Overview as OverviewData, Subscriptions, UnusualTx } from "../types";

const CLASS_LABEL: Record<string, string> = { cash: "Cash", investment: "Investments", retirement: "Retirement", hsa: "HSA", credit: "Cards" };

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

/** The same stretch of last month: Oct 1–7 -> Sep 1–7 (clamped, so Mar 31 -> Feb 28). */
export function samePointLastMonth(asOf: string): { start: string; end: string } {
  const d = parseDay(asOf);
  const start = new Date(d.getFullYear(), d.getMonth() - 1, 1);
  const last = new Date(d.getFullYear(), d.getMonth(), 0).getDate();
  return { start: iso(start), end: iso(new Date(start.getFullYear(), start.getMonth(), Math.min(d.getDate(), last))) };
}

/** Budget pace in words. Positive gap = spending ahead of an even pace. */
export function paceText(spent: number, budget: number, elapsed: number, days: number): string {
  const gap = spent - Math.round((budget * elapsed) / days);
  if (Math.abs(gap) < Math.max(1000, budget * 0.02)) return "Right on an even pace.";
  return gap > 0 ? `About ${formatWhole(gap)} ahead of an even pace.` : `About ${formatWhole(-gap)} under an even pace.`;
}

/** Net worth change over roughly the last month, using only points where every account type has data. */
export function monthChange(points: NetWorthPoint[]): { delta: number; since: string } | null {
  const ok = points.filter((p) => p.complete);
  const latest = ok[ok.length - 1];
  if (!latest) return null;
  const before = [...ok].reverse().find((p) => daysBetween(p.date, latest.date) >= 28);
  return before ? { delta: latest.total - before.total, since: before.date } : null;
}

export interface CategoryRow { category: string; cents: number; change: number | null }
/** This month's spending by category (after refunds), biggest first, with the change from the same point last month. */
export function categoryRows(now: MonthSummary | undefined, before: MonthSummary | undefined, limit = 6): CategoryRow[] {
  if (!now) return [];
  return Object.entries(now.by_category)
    .filter(([, v]) => v.net > 0)
    .sort((a, b) => b[1].net - a[1].net)
    .slice(0, limit)
    .map(([category, v]) => ({ category, cents: v.net, change: before ? v.net - (before.by_category[category]?.net ?? 0) : null }));
}

export default function Overview() {
  const q = useQuery({ queryKey: ["overview"], queryFn: () => api.get<OverviewData>("/api/insights/overview") });
  return (
    <>
      <div className="page-top">
        <span className="eyebrow">{new Date().toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric" })}</span>
        <PrivacyToggle />
      </div>
      <PageHeader title="Overview" />
      <Async q={q}>{(o) => <Body o={o} />}</Async>
    </>
  );
}

function Body({ o }: { o: OverviewData }) {
  const { month: m, budget: b, net_worth: nw } = o;
  const monthStart = `${m.label}-01`;
  const prev = samePointLastMonth(o.as_of);
  const networth = useQuery({ queryKey: ["networth"], queryFn: () => api.get<NetWorth>("/api/insights/networth") });
  const series = useQuery({ queryKey: ["networth-series"], queryFn: () => api.get<NetWorthPoint[]>("/api/insights/networth/series") });
  const now = useQuery({ queryKey: ["spending-range", monthStart, o.as_of], queryFn: () => api.get<MonthSummary[]>("/api/insights/spending", { start: monthStart, end: o.as_of }) });
  const before = useQuery({ queryKey: ["spending-range", prev.start, prev.end], queryFn: () => api.get<MonthSummary[]>("/api/insights/spending", { start: prev.start, end: prev.end }) });
  const unusual = useQuery({ queryKey: ["unusual", m.label], queryFn: () => api.get<UnusualTx[]>("/api/insights/unusual", { start: monthStart, min_score: 1.0, limit: 5 }) });
  const subs = useQuery({ queryKey: ["subscriptions"], queryFn: () => api.get<Subscriptions>("/api/insights/subscriptions") });

  const change = series.data ? monthChange(series.data) : null;
  const rows = categoryRows(now.data?.[0], before.data?.[0]);
  const cashIn = m.cash_flow + m.net;
  const classes = Object.entries(nw.by_class).filter(([, v]) => v);

  return (
    <div className="ov">
      <div className="ov-col">
        <section className="card worth" aria-label="Net worth">
          <div>
            <div className="k">Net worth</div>
            <div className="v amt" title={formatCents(nw.total)}>{formatCompact(nw.total)}</div>
            {change && Math.abs(change.delta) < 100 ? <div className="delta flat">Unchanged since {formatDay(change.since)}</div> : change ? (
              <div className={`delta ${change.delta < 0 ? "down" : ""}`}>
                {change.delta > 0 ? "↑" : "↓"} <span className="amt">{formatWhole(Math.abs(change.delta))}</span> since {formatDay(change.since)}
              </div>
            ) : null}
          </div>
          {series.data ? <Sparkline points={series.data} /> : null}
          <div className="src">
            {classes.map(([k, v]) => <span key={k}>{CLASS_LABEL[k] ?? label(k)} <span className="amt" title={formatCents(v)}>{formatCompact(v)}</span></span>)}
          </div>
        </section>

        <section className="card pair" aria-label="This month">
          <div>
            {b.total_budget ? (
              <>
                <div className="k">Budgeted spending</div>
                <div className="v"><span className="amt">{formatWhole(b.spent_in_budgeted)}</span> <small>of <span className="amt">{formatWhole(b.total_budget)}</span></small></div>
                <div className="pace-wrap">
                  <Bar label="Budget used this month" pct={(b.spent_in_budgeted / b.total_budget) * 100} pace={(b.days_elapsed / b.days_in_month) * 100}
                       tone={b.spent_in_budgeted > b.total_budget ? "bad" : b.spent_in_budgeted > (b.total_budget * b.days_elapsed) / b.days_in_month ? "warn" : undefined} />
                </div>
                <p><span className="amt">{paceText(b.spent_in_budgeted, b.total_budget, b.days_elapsed, b.days_in_month)}</span> The line marks where an even pace would be today.</p>
              </>
            ) : (
              <>
                <div className="k">Spent this month</div>
                <div className="v amt">{formatWhole(m.net)}</div>
                <p>No budgets set yet. <Link to="/cash-flow/budgets">Add budgets</Link> to see your pace through the month.</p>
              </>
            )}
          </div>
          <div>
            <div className="k">Kept so far</div>
            <div className={`v amt ${m.cash_flow < 0 ? "neg" : "pos"}`}>{m.cash_flow > 0 ? "+" : ""}{formatWhole(m.cash_flow)}</div>
            <p>In <span className="amt">{formatWhole(cashIn)}</span> · out <span className="amt">{formatWhole(m.net)}</span>, after refunds. Transfers and card payments aren't counted.</p>
          </div>
        </section>

        <section aria-labelledby="where-h">
          <div className="sec-head"><h2 id="where-h">Where it's going</h2><span className="note">vs. the same days last month</span></div>
          {now.isPending ? <div className="skeleton" style={{ height: 180 }} /> : rows.length === 0 ? (
            <p className="muted">No spending recorded this month yet.</p>
          ) : (
            <ul className="card cats">
              {rows.map((r) => {
                const flag = unusual.data?.find((u) => u.category === r.category);
                return (
                  <li key={r.category}>
                    <Link to="/cash-flow">
                      <span className="name">{label(r.category)}</span>
                      <span className="bar-mini"><i style={{ width: `${(r.cents / (rows[0]?.cents || 1)) * 100}%` }} /></span>
                      <span className="amt-col"><b className="amt">{formatWhole(r.cents)}</b><Change cents={r.change} /></span>
                      {flag ? <span className="flag">{unusualText(flag, r.cents)}</span> : null}
                    </Link>
                  </li>
                );
              })}
            </ul>
          )}
        </section>
      </div>

      <div className="ov-col">
        <section aria-labelledby="needs-h">
          <NeedsYou o={o} accounts={networth.data?.accounts} />
        </section>
        <section aria-labelledby="soon-h">
          <ComingUp subs={subs.data} today={o.as_of} />
        </section>
      </div>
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

function unusualText(u: UnusualTx, categoryCents: number): ReactNode {
  const ratio = u.typical_cents ? u.amount_cents / u.typical_cents : null;
  const usual = ratio && ratio >= 2 ? `, about ${Math.round(ratio)}× your usual` : u.typical_cents ? `, usually ${formatWhole(u.typical_cents)}` : "";
  const lead = u.amount_cents >= categoryCents / 2 ? "Mostly one purchase" : "Includes an unusual purchase";
  return <>{lead}: {u.merchant}, <span className="amt">{formatCents(u.amount_cents)}</span>{usual}</>;
}

function Sparkline({ points }: { points: NetWorthPoint[] }) {
  const ok = points.filter((p) => p.complete);
  if (ok.length < 2) return null;
  const step = Math.max(1, Math.ceil(ok.length / 24));
  const pts = ok.filter((_, k) => k % step === 0 || k === ok.length - 1);
  const W = 260, H = 84, pad = 6;
  const lo = Math.min(...pts.map((p) => p.total)), hi = Math.max(...pts.map((p) => p.total));
  const x = (k: number) => pad + (k / (pts.length - 1)) * (W - pad * 2);
  const y = (v: number) => pad + (hi === lo ? 0.5 : 1 - (v - lo) / (hi - lo)) * (H - pad * 2 - 6);
  const line = pts.map((p, k) => `${k ? "L" : "M"}${x(k).toFixed(1)} ${y(p.total).toFixed(1)}`).join(" ");
  const end = pts[pts.length - 1] as NetWorthPoint;
  const first = pts[0] as NetWorthPoint;
  return (
    <svg className="spark" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`Net worth from ${formatCompact(first.total)} on ${formatDay(first.date)} to ${formatCompact(end.total)} on ${formatDay(end.date)}`}>
      <path d={`${line} L${x(pts.length - 1).toFixed(1)} ${H} L${x(0).toFixed(1)} ${H} Z`} className="spark-fill" />
      <path d={line} className="spark-line" />
      <circle cx={x(pts.length - 1)} cy={y(end.total)} r={8} className="spark-halo" />
      <circle cx={x(pts.length - 1)} cy={y(end.total)} r={4} className="spark-dot" />
    </svg>
  );
}

interface Need { key: string; tone: "act" | "attn" | "later"; title: ReactNode; detail: ReactNode; action: ReactNode }

function NeedsYou({ o, accounts }: { o: OverviewData; accounts: NetWorth["accounts"] | undefined }) {
  const needs: Need[] = [];
  if (o.review.total > 0) {
    const n = o.review.total;
    needs.push({ key: "review", tone: "act", title: `Sort ${n} new transaction${n === 1 ? "" : "s"}`,
      detail: `About ${Math.max(1, Math.round(n * 0.3))} minute${n * 0.3 >= 1.5 ? "s" : ""}. Totals firm up after.`,
      action: <Link className="btn small" to="/review">Start</Link> });
  }
  for (const c of o.connections_needing_attention) {
    needs.push({ key: `conn-${c.institution}`, tone: "attn",
      title: c.status === "login_required" ? `${c.institution} needs you to sign in again` : `${c.institution} needs attention`,
      detail: "New transactions from it are paused until you reconnect.", action: <a className="btn small secondary" href="/link">Reconnect</a> });
  }
  if (o.last_sync && o.last_sync.status !== "ok" && o.last_sync.status !== "running") {
    needs.push({ key: "sync", tone: "attn", title: "The last update didn't finish", detail: `Tried ${timeAgo(o.last_sync.finished_at)}.`,
      action: <Link className="btn small secondary" to="/wealth">See accounts</Link> });
  }
  const stale = (accounts ?? []).filter((a) => a.manual && a.stale);
  const staleNames = new Set(stale.map((a) => a.name));
  for (const a of stale) {
    const weeks = a.as_of ? Math.round(daysBetween(a.as_of, o.as_of) / 7) : null;
    needs.push({ key: `stale-${a.id}`, tone: "later", title: weeks ? `Your ${a.name} balance is ${weeks} weeks old` : `Your ${a.name} balance needs updating`,
      detail: a.as_of ? `Last entered ${formatDay(a.as_of)}` : "No balance entered yet", action: <Link className="btn small secondary" to="/wealth">Update</Link> });
  }
  for (const name of o.net_worth.stale_manual.filter((n) => !staleNames.has(n))) {
    needs.push({ key: `stale-${name}`, tone: "later", title: `Your ${name} balance needs updating`, detail: "It's more than a month old.",
      action: <Link className="btn small secondary" to="/wealth">Update</Link> });
  }
  for (const name of o.net_worth.missing) {
    needs.push({ key: `missing-${name}`, tone: "later", title: `No balance yet for ${name}`, detail: "It isn't counted in your net worth.",
      action: <Link className="btn small secondary" to="/wealth">Add</Link> });
  }
  return (
    <>
      <div className="sec-head"><h2 id="needs-h">Needs you</h2><span className="note">{needs.length ? `${needs.length} thing${needs.length === 1 ? "" : "s"}` : ""}</span></div>
      {needs.length === 0 ? (
        <div className="card need-none">Nothing needs you. Everything is up to date{o.last_sync ? ` as of ${timeAgo(o.last_sync.finished_at)}` : ""}.</div>
      ) : (
        <ul className="needs">
          {needs.map((n) => (
            <li key={n.key} className={`card need ${n.tone}`}>
              <span className="dot" aria-hidden="true" />
              <div role={n.tone === "attn" ? "alert" : undefined}><b>{n.title}</b><span>{n.detail}</span></div>
              {n.action}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

function ComingUp({ subs, today }: { subs: Subscriptions | undefined; today: string }) {
  const next = (subs?.subscriptions ?? [])
    .filter((s) => s.active && s.next_expected >= today)
    .sort((a, b) => a.next_expected.localeCompare(b.next_expected))
    .slice(0, 4);
  return (
    <>
      <div className="sec-head"><h2 id="soon-h">Coming up</h2><span className="note">recurring charges</span></div>
      {!subs ? <div className="skeleton" style={{ height: 120 }} /> : next.length === 0 ? (
        <p className="muted small">No recurring charges expected soon.</p>
      ) : (
        <ul className="card upcoming">
          {next.map((s) => {
            const d = parseDay(s.next_expected);
            return (
              <li key={`${s.merchant}-${s.account}`}>
                <span className="day"><b>{d.getDate()}</b><span>{d.toLocaleDateString("en-US", { month: "short" })}</span></span>
                <span className="what">{s.merchant}<span>{s.cadence[0]?.toUpperCase()}{s.cadence.slice(1)} · {s.account}</span></span>
                <b className="amt">{formatCents(s.last_amount_cents)}</b>
              </li>
            );
          })}
        </ul>
      )}
    </>
  );
}
