import { useQuery } from "@tanstack/react-query";
import { api } from "../../api";
import { Async, Pill } from "../../components/ui";
import { formatCents, formatDay, formatWhole, label, parseDay } from "../../format";
import type { Subscription, Subscriptions } from "../../types";

const CADENCE: Record<string, string> = { weekly: "Weekly", monthly: "Monthly", yearly: "Yearly" };

export default function Recurring() {
  const q = useQuery({ queryKey: ["subscriptions"], queryFn: () => api.get<Subscriptions>("/api/insights/subscriptions") });
  return (
    <div className="tab-body">
      <Async q={q}>
        {(d) => {
          const active = d.subscriptions.filter((s) => s.active).sort((a, b) => a.next_expected.localeCompare(b.next_expected));
          const stopped = d.subscriptions.filter((s) => !s.active).sort((a, b) => b.last_charge.localeCompare(a.last_charge));
          const biggest = [...active].sort((a, b) => b.yearly_cents - a.yearly_cents)[0];
          return (
            <>
              <div className="card strip">
                <div><div className="k">Each month</div><div className="v amt">{formatCents(d.active_monthly_cents)}</div><div className="h">{active.length} active charge{active.length === 1 ? "" : "s"}</div></div>
                <div><div className="k">Each year</div><div className="v amt">{formatWhole(d.active_yearly_cents)}</div><div className="h">If nothing changes</div></div>
                <div><div className="k">Biggest</div><div className="v small-v">{biggest ? biggest.merchant : "–"}</div><div className="h">{biggest ? <><span className="amt">{formatWhole(biggest.yearly_cents)}</span> a year</> : ""}</div></div>
              </div>
              <section>
                <div className="sec-head"><h2>Next charges</h2><span className="note">Found from the same merchant charging a similar amount on a regular schedule</span></div>
                {active.length === 0 ? <div className="card empty">No recurring charges found yet.</div> : <ul className="card rec">{active.map((s) => <Row key={`${s.merchant}-${s.account}`} s={s} />)}</ul>}
              </section>
              {stopped.length ? (
                <section>
                  <div className="sec-head"><h2>Stopped</h2><span className="note">No charge arrived when one was expected</span></div>
                  <ul className="card rec stopped">{stopped.map((s) => <Row key={`${s.merchant}-${s.account}`} s={s} stopped />)}</ul>
                </section>
              ) : null}
            </>
          );
        }}
      </Async>
    </div>
  );
}

function Row({ s, stopped = false }: { s: Subscription; stopped?: boolean }) {
  const d = parseDay(stopped ? s.last_charge : s.next_expected);
  return (
    <li>
      <span className="day"><b>{d.getDate()}</b><span>{d.toLocaleDateString("en-US", { month: "short" })}</span></span>
      <span className="what">{s.merchant} {!stopped && !s.jev_confirmed ? <Pill kind="warn">Probably recurring</Pill> : null}
        <small>{CADENCE[s.cadence] ?? s.cadence} · {s.account}{stopped ? ` · last charged ${formatDay(s.last_charge)}, ${s.last_charge.slice(0, 4)}` : ""}{s.category ? ` · ${label(s.category)}` : ""}</small>
      </span>
      <span className="amt-col"><b className="amt">{formatCents(s.last_amount_cents)}</b><span className="amt">{formatWhole(s.yearly_cents)} a year</span></span>
    </li>
  );
}
