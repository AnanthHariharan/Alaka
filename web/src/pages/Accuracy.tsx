import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api";
import { realAuthOn, useAuth } from "../auth";
import { Async, PageHeader, Table } from "../components/ui";
import { CHART, SERIES } from "../palette";
import type { Acc, Accuracy as Data } from "../types";

const WHO = ["all", "ananth", "assistant"] as const;

export function pctText(a: Acc): string {
  return a.accuracy === null ? "–" : `${(a.accuracy * 100).toFixed(1)}%`;
}

function Bands({ title, rows }: { title: string; rows: Record<string, Acc> }) {
  return (
    <div>
      <h2>{title}</h2>
      <Table>
        <thead><tr><th>Confidence band</th><th className="num">Labels</th><th className="num">Correct</th><th className="num">Accuracy</th></tr></thead>
        <tbody>{Object.entries(rows).map(([k, v]) => <tr key={k}><td>{k}</td><td className="num">{v.n}</td><td className="num">{v.correct}</td><td className="num">{pctText(v)}</td></tr>)}</tbody>
      </Table>
    </div>
  );
}

/** Who is signed in (hidden while the build runs on the mock, which has no real person to show), and the owner's link. */
function Account() {
  const auth = useAuth();
  const navigate = useNavigate();
  if (auth.status !== "signedIn") return null;
  const { user } = auth;
  return (
    <>
      {realAuthOn() ? (
        <>
          <h2>Signed in</h2>
          <p>{user.name !== user.email ? <><strong>{user.name}</strong> <span className="muted">{user.email}</span></> : <strong>{user.email}</strong>}</p>
          <button type="button" className="secondary" onClick={() => { navigate("/", { replace: true }); void auth.signOut(); }}>Sign out</button>
        </>
      ) : null}
      {user.isAdmin ? <p><Link to="/settings/people">People</Link> <span className="muted">who has an account here</span></p> : null}
    </>
  );
}

export default function Accuracy() {
  const [who, setWho] = useState<(typeof WHO)[number]>("all");
  const q = useQuery({ queryKey: ["accuracy", who], queryFn: () => api.get<Data>("/api/accuracy", { labeled_by: who === "all" ? undefined : who }) });
  return (
    <>
      <div className="page-top"><span className="eyebrow">Settings</span></div>
      <PageHeader title="Settings" />
      <Account />
      <h2>Sorting accuracy</h2>
      <p className="muted small">How often automatic sorting matched the answers you confirmed. It helps decide how much still needs a look in the Inbox.</p>
      <div className="row" role="radiogroup" aria-label="Labels from">
        {WHO.map((w) => <label key={w} className={`chip ${who === w ? "on" : ""}`}><input type="radio" checked={who === w} onChange={() => setWho(w)} /> {w === "all" ? "All labels" : w}</label>)}
      </div>
      <Async q={q}>
        {(d) => (
          <>
            <p className="muted small">{d.labeled} confirmed labels. {d.note}</p>
            <div className="grid g2">
              <Bands title="Jev · Layer 1 (type)" rows={d.jev_layer1} />
              <Bands title="Jev · Layer 2 (category)" rows={d.jev_layer2} />
            </div>
            <h2>Baseline: Plaid's own categories (mapped to yours)</h2>
            <Table>
              <thead><tr><th>Measure</th><th className="num">Labels</th><th className="num">Correct</th><th className="num">Accuracy</th></tr></thead>
              <tbody>{Object.entries(d.plaid_baseline).map(([k, v]) => <tr key={k}><td>{k.replace(/_/g, " ")}</td><td className="num">{v.n}</td><td className="num">{v.correct}</td><td className="num">{pctText(v)}</td></tr>)}</tbody>
            </Table>
            <h2>Who settles each transaction, by month</h2>
            <div className="card chartbox short">
              <ResponsiveContainer>
                <BarChart data={d.handling_over_time}>
                  <CartesianGrid {...CHART.grid} />
                  <XAxis dataKey="month" {...CHART.axis} /><YAxis {...CHART.yAxis} width={40} allowDecimals={false} />
                  <Tooltip {...CHART.tooltip} /><Legend {...CHART.legend} />
                  <Bar isAnimationActive={false} dataKey="rule" stackId="h" fill={SERIES.rule} maxBarSize={44} /><Bar isAnimationActive={false} dataKey="jev" stackId="h" fill={SERIES.jev} maxBarSize={44} />
                  <Bar isAnimationActive={false} dataKey="ananth" stackId="h" fill={SERIES.ananth} maxBarSize={44} /><Bar isAnimationActive={false} dataKey="assistant" stackId="h" fill={SERIES.assistant} maxBarSize={44} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </>
        )}
      </Async>
    </>
  );
}
