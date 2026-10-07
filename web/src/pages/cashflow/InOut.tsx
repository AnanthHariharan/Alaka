import { useQuery } from "@tanstack/react-query";
import { api } from "../../api";
import { MonthBars } from "../../components/charts";
import { Async } from "../../components/ui";
import { currentMonth, formatWhole, monthEnd, monthLabel, monthShort, shiftMonth, todayIso } from "../../format";
import type { CashflowRow } from "../../types";

/** Averages and saving rate over whole months only, so a month in progress doesn't drag them down. */
export function flowStats(rows: CashflowRow[], now = currentMonth()) {
  const full = rows.filter((r) => r.month !== now);
  const kept = full.reduce((s, r) => s + r.net, 0);
  const inn = full.reduce((s, r) => s + r.income + r.reimbursements, 0);
  return { months: full.length, average: full.length ? Math.round(kept / full.length) : null, rate: inn > 0 ? Math.round((kept / inn) * 100) : null };
}

const signed = (c: number) => `${c > 0 ? "+" : c < 0 ? "−" : ""}${formatWhole(Math.abs(c))}`;

export default function InOut({ month }: { month: string }) {
  const end = month === currentMonth() ? todayIso() : monthEnd(month);
  const q = useQuery({ queryKey: ["cashflow", shiftMonth(month, -5), end], queryFn: () => api.get<CashflowRow[]>("/api/insights/cashflow", { start: `${shiftMonth(month, -5)}-01`, end }) });
  return (
    <div className="tab-body">
      <Async q={q}>
        {(rows) => {
          const cur = rows.find((r) => r.month === month);
          const st = flowStats(rows);
          return (
            <>
              <div className="card strip">
                <div>
                  <div className="k">Kept in {monthLabel(month).replace(/ \d{4}$/, "")}</div>
                  <div className={`v amt ${cur && cur.net < 0 ? "neg" : "pos"}`}>{cur ? signed(cur.net) : "–"}</div>
                  <div className="h">{cur ? <>In <span className="amt">{formatWhole(cur.income + cur.reimbursements)}</span> · out <span className="amt">{formatWhole(cur.spending)}</span></> : "No activity"}</div>
                </div>
                <div>
                  <div className="k">Average month</div>
                  <div className={`v amt ${st.average !== null && st.average < 0 ? "neg" : "pos"}`}>{st.average === null ? "–" : signed(st.average)}</div>
                  <div className="h">{st.months ? `Over the last ${st.months} full month${st.months === 1 ? "" : "s"}` : "Needs a full month of data"}</div>
                </div>
                <div>
                  <div className="k">Saving rate</div>
                  <div className="v">{st.rate === null ? "–" : `${st.rate}%`}</div>
                  <div className="h">Of what came in, kept</div>
                </div>
              </div>
              <section className="card trend" aria-label="Money kept each month">
                <div className="sec-head"><h2>Kept each month</h2><span className="note">Income and money paid back, minus spending</span></div>
                <MonthBars signed label="Kept each month" active={month} data={rows.map((r) => ({ month: r.month, cents: r.net, partial: r.month === currentMonth() }))} />
              </section>
              <section>
                <div className="sec-head"><h2>Month by month</h2><span className="note">Transfers, card payments and investing aren't counted</span></div>
                <div className="table-wrap">
                  <table className="flow">
                    <thead><tr><th>Month</th><th className="num">In</th><th className="num">Out</th><th className="num">Kept</th></tr></thead>
                    <tbody>
                      {[...rows].reverse().map((r) => (
                        <tr key={r.month} className={r.month === month ? "current" : ""}>
                          <td>{monthShort(r.month)} {r.month.slice(0, 4)}{r.month === currentMonth() ? <> <span className="pill">so far</span></> : null}
                            {r.unresolved_count ? <span className="muted small"> · {r.unresolved_count} still being sorted</span> : null}</td>
                          <td className="num">{formatWhole(r.income + r.reimbursements)}</td>
                          <td className="num">{formatWhole(r.spending)}</td>
                          <td className={`num kept ${r.net < 0 ? "neg" : "pos"}`}>{signed(r.net)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </section>
            </>
          );
        }}
      </Async>
    </div>
  );
}
