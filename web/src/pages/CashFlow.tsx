import { useQuery } from "@tanstack/react-query";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api";
import { Async, Metric, Money, PageHeader, Table } from "../components/ui";
import { formatCents } from "../format";
import { CHART, SERIES, dollars } from "../palette";
import type { CashflowRow } from "../types";

export default function CashFlow() {
  const q = useQuery({ queryKey: ["cashflow"], queryFn: () => api.get<CashflowRow[]>("/api/insights/cashflow") });
  return (
    <>
      <PageHeader title="Cash flow" subtitle="Income vs spending per month. Transfers, card payments and investment activity are excluded. Net = income + reimbursements − spending (after refunds)." />
      <Async q={q}>
        {(rows) => {
          const chart = rows.map((r) => ({ month: r.month, Income: (r.income + r.reimbursements) / 100, Spending: r.spending / 100 }));
          const total = rows.reduce((s, r) => s + r.net, 0);
          return (
            <>
              <div className="card chartbox">
                <ResponsiveContainer>
                  <BarChart data={chart}>
                    <CartesianGrid {...CHART.grid} />
                    <XAxis dataKey="month" {...CHART.axis} />
                    <YAxis {...CHART.yAxis} tickFormatter={dollars} />
                    <Tooltip formatter={(v) => formatCents(Math.round(Number(v) * 100))} {...CHART.tooltip} />
                    <Legend {...CHART.legend} />
                    <Bar isAnimationActive={false} dataKey="Income" fill={SERIES.income} maxBarSize={28} radius={[2, 2, 0, 0]} />
                    <Bar isAnimationActive={false} dataKey="Spending" fill={SERIES.spending} maxBarSize={28} radius={[2, 2, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
              <div className="grid g4" style={{ margin: "16px 0" }}><Metric label="Net cash flow, all months" value={<Money cents={total} signed />} /></div>
              <Table>
                <thead><tr><th>Month</th><th className="num">Income</th><th className="num">Reimbursements</th><th className="num">Spending</th><th className="num">Net</th><th className="num">Awaiting review</th></tr></thead>
                <tbody>
                  {[...rows].reverse().map((r) => (
                    <tr key={r.month}><td>{r.month}</td><td className="num">{formatCents(r.income)}</td><td className="num">{formatCents(r.reimbursements)}</td>
                      <td className="num">{formatCents(r.spending)}</td><td className="num"><Money cents={r.net} signed /></td><td className="num">{r.unresolved_count}</td></tr>
                  ))}
                </tbody>
              </Table>
            </>
          );
        }}
      </Async>
    </>
  );
}
