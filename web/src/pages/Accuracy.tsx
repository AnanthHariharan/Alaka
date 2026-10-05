import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api";
import { Async, PageHeader, Table } from "../components/ui";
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

export default function Accuracy() {
  const [who, setWho] = useState<(typeof WHO)[number]>("all");
  const q = useQuery({ queryKey: ["accuracy", who], queryFn: () => api.get<Data>("/api/accuracy", { labeled_by: who === "all" ? undefined : who }) });
  return (
    <>
      <PageHeader title="Accuracy" />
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
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--line)" />
                  <XAxis dataKey="month" stroke="var(--muted)" fontSize={12} /><YAxis stroke="var(--muted)" fontSize={12} allowDecimals={false} />
                  <Tooltip contentStyle={{ background: "var(--panel)", border: "1px solid var(--line)" }} /><Legend />
                  <Bar isAnimationActive={false} dataKey="rule" stackId="h" fill="#59a14f" /><Bar isAnimationActive={false} dataKey="jev" stackId="h" fill="#4e79a7" />
                  <Bar isAnimationActive={false} dataKey="ananth" stackId="h" fill="#f28e2b" /><Bar isAnimationActive={false} dataKey="assistant" stackId="h" fill="#b07aa1" />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </>
        )}
      </Async>
    </>
  );
}
