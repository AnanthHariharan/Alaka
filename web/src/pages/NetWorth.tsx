import { useQuery } from "@tanstack/react-query";
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api";
import { Alert, Async, Metric, PageHeader, Pill, Table } from "../components/ui";
import { formatCents } from "../format";
import { CHART, CLASS_COLORS, dollars } from "../palette";
import type { AccountClass, NetWorth as NetWorthData, NetWorthPoint } from "../types";

const LABEL: Record<AccountClass, string> = { cash: "Cash", investment: "Investments", retirement: "Retirement", hsa: "HSA", credit: "Credit card debt" };
const CLASSES = Object.keys(LABEL) as AccountClass[];

/** Chart rows (dollars, display only). A class with no data at a date stays null so the line starts where data starts. */
export function seriesRows(points: NetWorthPoint[]) {
  return points.map((p) => {
    const row: Record<string, number | string | null> = { date: p.date };
    for (const c of CLASSES) row[c] = p.by_class[c] === null ? null : (p.by_class[c] as number) / 100;
    return row;
  });
}

export default function NetWorth() {
  const now = useQuery({ queryKey: ["networth"], queryFn: () => api.get<NetWorthData>("/api/insights/networth") });
  const series = useQuery({ queryKey: ["networth-series"], queryFn: () => api.get<NetWorthPoint[]>("/api/insights/networth/series") });
  return (
    <>
      <PageHeader title="Net worth" subtitle="Investment, retirement and HSA balances count here and never in cash flow. Credit card debt is negative." />
      <Async q={now}>
        {(nw) => (
          <>
            <div className="grid g4">
              <Metric label="Net worth today" value={formatCents(nw.total)} />
              {CLASSES.map((c) => <Metric key={c} label={LABEL[c]} value={formatCents(nw.by_class[c])} />)}
            </div>
            {nw.stale_manual.length ? <Alert kind="warn">Manual balances older than a month: {nw.stale_manual.join(", ")} (update them on Accounts).</Alert> : null}
            <h2>Over time, by type</h2>
            <Async q={series}>
              {(pts) => (
                <>
                  <div className="card chartbox">
                    <ResponsiveContainer>
                      <LineChart data={seriesRows(pts)}>
                        <CartesianGrid {...CHART.grid} />
                        <XAxis dataKey="date" {...CHART.axis} minTickGap={24} />
                        <YAxis {...CHART.yAxis} tickFormatter={dollars} />
                        <Tooltip formatter={(v) => formatCents(Math.round(Number(v) * 100))} {...CHART.tooltip} cursor={{ stroke: "var(--rule)" }} />
                        <Legend {...CHART.legend} />
                        {CLASSES.map((c) => <Line isAnimationActive={false} key={c} type="monotone" dataKey={c} name={LABEL[c]} stroke={CLASS_COLORS[c]} dot={false} activeDot={{ r: 4, strokeWidth: 0 }} connectNulls={false} strokeWidth={2} />)}
                      </LineChart>
                    </ResponsiveContainer>
                  </div>
                  <p className="muted small">Cash and credit history is derived from your transactions. Investment, retirement and HSA values only exist from their first balance snapshot, so those lines start later. Nothing is extrapolated.</p>
                </>
              )}
            </Async>
            <h2>Accounts</h2>
            <Table>
              <thead><tr><th>Institution</th><th>Account</th><th>Type</th><th className="num">Balance</th><th>As of</th><th></th></tr></thead>
              <tbody>
                {nw.accounts.map((a) => (
                  <tr key={a.id}><td>{a.institution}</td><td>{a.name}{a.mask ? ` ··${a.mask}` : ""}</td><td>{LABEL[a.class]}</td>
                    <td className="num">{formatCents(a.balance_cents)}</td><td>{a.as_of ?? "–"}</td><td>{a.stale ? <Pill kind="warn">stale</Pill> : null}</td></tr>
                ))}
              </tbody>
            </Table>
          </>
        )}
      </Async>
    </>
  );
}
