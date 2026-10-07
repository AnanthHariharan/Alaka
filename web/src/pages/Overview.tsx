import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../api";
import { Alert, Async, Bar, Metric, Money, PageHeader, Table } from "../components/ui";
import { formatCents, formatDateTime, titleCase } from "../format";
import type { Overview as OverviewData, UnusualTx } from "../types";

const CLASS_LABEL: Record<string, string> = { cash: "Cash", investment: "Investments", retirement: "Retirement", hsa: "HSA", credit: "Credit card debt" };

export default function Overview() {
  const q = useQuery({ queryKey: ["overview"], queryFn: () => api.get<OverviewData>("/api/insights/overview") });
  return (
    <>
      <PageHeader title="Overview" />
      <Async q={q}>{(o) => <Body o={o} />}</Async>
    </>
  );
}

function Body({ o }: { o: OverviewData }) {
  const { month: m, budget: b, net_worth: nw } = o;
  const unusual = useQuery({
    queryKey: ["unusual", m.label],
    queryFn: () => api.get<UnusualTx[]>("/api/insights/unusual", { start: `${m.label}-01`, min_score: 1.0, limit: 5 }),
  });
  const pct = b.total_budget ? (b.spent_in_budgeted / b.total_budget) * 100 : 0;
  const pace = (b.days_elapsed / b.days_in_month) * 100;
  return (
    <>
      <div className="grid g4">
        <Metric label="Net worth" value={formatCents(nw.total)} />
        <Metric label={`Spending ${m.label}`} value={formatCents(m.net)} hint="After refunds. Transfers and card payments excluded." />
        <Metric label="Cash flow this month" value={<Money cents={m.cash_flow} signed />} hint="Income + reimbursements − spending" />
        <Metric label="Waiting for review" value={o.review.total} hint={`${o.review.needs_review} need review · ${o.review.flagged} flagged`} />
      </div>

      <div className="card" style={{ marginTop: 14 }}>
        {b.total_budget ? (
          <>
            <div className="row between">
              <strong>Budget</strong>
              <span className="muted small">{formatCents(b.spent_in_budgeted)} of {formatCents(b.total_budget)} ({pct.toFixed(0)}%) · {pace.toFixed(0)}% of the month gone</span>
            </div>
            <div style={{ marginTop: 8 }}><Bar label="Budget used this month" pct={pct} tone={pct > 100 ? "bad" : pct > pace + 10 ? "warn" : undefined} pace={pace} /></div>
          </>
        ) : (
          <span className="muted">No budgets set yet. <Link to="/budgets">Add them on the Budgets page.</Link></span>
        )}
      </div>

      <p className="muted small">
        {Object.entries(nw.by_class).filter(([, v]) => v).map(([k, v]) => `${CLASS_LABEL[k] ?? titleCase(k)} ${formatCents(v)}`).join(" · ")}
      </p>
      {m.unresolved.count > 0 ? (
        <Alert kind="warn">{m.unresolved.count} transactions this month await review (spending among them: {formatCents(m.unresolved.spending_cents)}), so totals may move. <Link to="/review">Review them</Link></Alert>
      ) : null}
      {o.connections_needing_attention.map((c) => (
        <Alert key={c.institution} kind="bad">{c.institution} needs attention ({c.status}). <Link to="/accounts">Go to Accounts</Link> to reconnect.</Alert>
      ))}
      {nw.stale_manual.length ? <Alert kind="warn">Manual balances not updated in over a month: {nw.stale_manual.join(", ")}. <Link to="/accounts">Update</Link></Alert> : null}
      {nw.missing.length ? <Alert kind="warn">No balance yet for: {nw.missing.join(", ")}</Alert> : null}
      <p className="muted small">
        {o.last_sync ? `Last refresh: ${o.last_sync.status} at ${formatDateTime(o.last_sync.finished_at)} (${o.last_sync.trigger})` : "No sync has run yet."}
      </p>

      <h2>Most unusual purchases this month</h2>
      <Async q={unusual}>
        {(rows) =>
          rows.length === 0 ? (
            <p className="muted">Nothing unusual.</p>
          ) : (
            <Table>
              <thead><tr><th>Date</th><th>Merchant</th><th className="num">Amount</th><th className="num">Typical</th><th className="num">Score</th><th>Category</th></tr></thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id}>
                    <td>{r.date}</td><td>{r.merchant}</td><td className="num">{formatCents(r.amount_cents)}</td>
                    <td className="num">{formatCents(r.typical_cents)}</td><td className="num">{r.score.toFixed(2)}</td><td>{r.category ? titleCase(r.category) : "–"}</td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )
        }
      </Async>
    </>
  );
}
