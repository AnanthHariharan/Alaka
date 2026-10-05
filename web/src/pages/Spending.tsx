import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api";
import { Alert, Async, PageHeader, Table } from "../components/ui";
import { formatCents, titleCase } from "../format";
import { categoryColor } from "../palette";
import type { DrillTx, MonthSummary, NetWorth } from "../types";

type Basis = "gross" | "net" | "net_of_reimbursed";
const BASES: { key: Basis; label: string }[] = [
  { key: "gross", label: "Gross" },
  { key: "net", label: "Net of refunds" },
  { key: "net_of_reimbursed", label: "Net of reimbursements" },
];

/** Turn the API's per-month summaries into one chart row per month, with a column per category (dollars, display only). */
export function pivotSpending(months: MonthSummary[], basis: Basis) {
  const totals = new Map<string, number>();
  const rows = months.map((m) => {
    const row: Record<string, number | string> = { month: m.month };
    for (const [cat, v] of Object.entries(m.by_category)) {
      row[cat] = v[basis] / 100;
      totals.set(cat, (totals.get(cat) ?? 0) + v[basis]);
    }
    return row;
  });
  const categories = [...totals.entries()].sort((a, b) => b[1] - a[1]).map(([c]) => c);
  return { rows, categories };
}

export function monthTotal(m: MonthSummary, basis: Basis): number {
  return basis === "gross" ? m.gross : basis === "net" ? m.net : m.net_of_reimbursements;
}

export default function Spending() {
  const [accounts, setAccounts] = useState<number[]>([]);
  const [basis, setBasis] = useState<Basis>("net");
  const [month, setMonth] = useState<string | null>(null);
  const [category, setCategory] = useState<string | null>(null);

  const nw = useQuery({ queryKey: ["networth"], queryFn: () => api.get<NetWorth>("/api/insights/networth") });
  const spending = useQuery({ queryKey: ["spending", accounts], queryFn: () => api.get<MonthSummary[]>("/api/insights/spending", { account_id: accounts }) });
  const selectable = (nw.data?.accounts ?? []).filter((a) => ["cash", "credit", "hsa"].includes(a.class) && !a.manual);

  return (
    <>
      <PageHeader title="Spending" subtitle="Transfers and card payments are excluded. Pick a month below and click a category to see its transactions." />
      <div className="row" role="group" aria-label="Accounts">
        {selectable.map((a) => {
          const on = accounts.includes(a.id);
          return (
            <label key={a.id} className={`chip ${on ? "on" : ""}`}>
              <input type="checkbox" checked={on} onChange={() => setAccounts(on ? accounts.filter((x) => x !== a.id) : [...accounts, a.id])} />
              {a.institution} · {a.name}
            </label>
          );
        })}
        {accounts.length ? <button className="secondary" onClick={() => setAccounts([])}>All accounts</button> : null}
      </div>
      <div className="row" style={{ margin: "12px 0" }} role="radiogroup" aria-label="Basis">
        {BASES.map((b) => (
          <label key={b.key} className={`chip ${basis === b.key ? "on" : ""}`}>
            <input type="radio" name="basis" checked={basis === b.key} onChange={() => setBasis(b.key)} /> {b.label}
          </label>
        ))}
      </div>
      <Async q={spending}>
        {(months) => {
          const { rows, categories } = pivotSpending(months, basis);
          const active = month ?? months[months.length - 1]?.month ?? "";
          const sel = months.find((m) => m.month === active);
          return (
            <>
              <div className="card chartbox">
                <ResponsiveContainer>
                  <BarChart data={rows}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--line)" />
                    <XAxis dataKey="month" stroke="var(--muted)" fontSize={12} />
                    <YAxis stroke="var(--muted)" fontSize={12} tickFormatter={(v: number) => `$${v.toLocaleString()}`} />
                    <Tooltip formatter={(v) => formatCents(Math.round(Number(v) * 100))} contentStyle={{ background: "var(--panel)", border: "1px solid var(--line)" }} />
                    <Legend wrapperStyle={{ fontSize: 12 }} />
                    {categories.map((c) => <Bar isAnimationActive={false} key={c} dataKey={c} name={titleCase(c)} stackId="s" fill={categoryColor(c)} />)}
                  </BarChart>
                </ResponsiveContainer>
              </div>
              <p className="muted small">Monthly totals: {months.map((m) => `${m.month} ${formatCents(monthTotal(m, basis))}`).join(" · ")}</p>

              <h2>Category detail</h2>
              <div className="row"><label>Month <select value={active} onChange={(e) => { setMonth(e.target.value); setCategory(null); }}>
                {[...months].reverse().map((m) => <option key={m.month} value={m.month}>{m.month}</option>)}
              </select></label></div>
              {sel && sel.unresolved.count > 0 ? <Alert kind="warn">{sel.unresolved.count} transactions in {active} still await review.</Alert> : null}
              <div style={{ marginTop: 10 }}>
                <Table>
                  <thead><tr><th>Category</th><th className="num">Gross</th><th className="num">Refunds</th><th className="num">Net</th><th className="num">Reimbursed</th></tr></thead>
                  <tbody>
                    {Object.entries(sel?.by_category ?? {}).sort((a, b) => b[1].gross - a[1].gross).map(([c, v]) => (
                      <tr key={c} className={`clickable ${category === c ? "selected" : ""}`} onClick={() => setCategory(category === c ? null : c)} tabIndex={0}
                          onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setCategory(category === c ? null : c); } }} aria-selected={category === c}>
                        <td>{titleCase(c)}</td><td className="num">{formatCents(v.gross)}</td><td className="num">{formatCents(v.refunds)}</td>
                        <td className="num">{formatCents(v.net)}</td><td className="num">{formatCents(v.reimbursed)}</td>
                      </tr>
                    ))}
                  </tbody>
                </Table>
              </div>
              {category ? <Drill month={active} category={category} accounts={accounts} /> : null}
            </>
          );
        }}
      </Async>
    </>
  );
}

function Drill({ month, category, accounts }: { month: string; category: string; accounts: number[] }) {
  const q = useQuery({ queryKey: ["drill", month, category, accounts], queryFn: () => api.get<DrillTx[]>("/api/insights/transactions", { month, category, account_id: accounts }) });
  return (
    <>
      <h2>{titleCase(category)} · {month}</h2>
      <Async q={q}>
        {(rows) => (
          <Table>
            <thead><tr><th>Date</th><th>Merchant</th><th className="num">Amount</th><th>Type</th><th>Account</th><th>Status</th></tr></thead>
            <tbody>
              {rows.map((t) => (
                <tr key={t.id}><td>{t.date}</td><td>{t.merchant}</td><td className="num">{formatCents(t.amount_cents)}</td><td>{t.flow_type}</td><td>{t.account}</td><td>{t.status}</td></tr>
              ))}
            </tbody>
          </Table>
        )}
      </Async>
    </>
  );
}
