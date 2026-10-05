import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api";
import { Async, Metric, PageHeader, Pill, Table } from "../components/ui";
import { formatCents, titleCase } from "../format";
import type { Subscriptions as Data } from "../types";

export default function Subscriptions() {
  const q = useQuery({ queryKey: ["subscriptions"], queryFn: () => api.get<Data>("/api/insights/subscriptions") });
  const [onlyJev, setOnlyJev] = useState(false);
  return (
    <>
      <PageHeader title="Subscriptions" subtitle={'Recurring charges: same merchant, similar amount (±10%), regular interval. "Jev agrees" means Jev also judged most charges to be a subscription.'} />
      <Async q={q}>
        {(d) => {
          const rows = d.subscriptions.filter((s) => s.jev_confirmed || !onlyJev);
          return (
            <>
              <div className="grid g4">
                <Metric label="Active, per month" value={formatCents(d.active_monthly_cents)} />
                <Metric label="Active, per year" value={formatCents(d.active_yearly_cents)} />
              </div>
              <label className="chip" style={{ margin: "12px 0" }}><input type="checkbox" checked={onlyJev} onChange={(e) => setOnlyJev(e.target.checked)} /> Only ones Jev agrees are subscriptions</label>
              {rows.length === 0 ? <p className="muted">No recurring charges detected yet.</p> : (
                <Table>
                  <thead><tr><th>Merchant</th><th>Every</th><th className="num">Charges</th><th className="num">Last amount</th><th className="num">Per month</th><th className="num">Per year</th><th>Last charged</th><th>Next expected</th><th>Status</th><th>Jev</th><th>Category</th></tr></thead>
                  <tbody>
                    {rows.map((s) => (
                      <tr key={`${s.merchant}-${s.account}`}>
                        <td>{s.merchant}</td><td>{s.cadence}</td><td className="num">{s.charges}</td><td className="num">{formatCents(s.last_amount_cents)}</td>
                        <td className="num">{formatCents(s.monthly_cents)}</td><td className="num">{formatCents(s.yearly_cents)}</td><td>{s.last_charge}</td><td>{s.next_expected}</td>
                        <td><Pill kind={s.active ? "good" : undefined}>{s.active ? "active" : "lapsed"}</Pill></td><td>{s.jev_confirmed ? "✓" : ""}</td><td>{s.category ? titleCase(s.category) : "–"}</td>
                      </tr>
                    ))}
                  </tbody>
                </Table>
              )}
            </>
          );
        }}
      </Async>
    </>
  );
}
