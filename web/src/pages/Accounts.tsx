import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api";
import { Alert, Async, ErrorBox, PageHeader, Pill, Table } from "../components/ui";
import { formatCents, formatDateTime, parseDollars } from "../format";
import type { AccountClass, NetWorth, SyncRun } from "../types";

const LABEL: Record<AccountClass, string> = { cash: "Cash", investment: "Investments", retirement: "Retirement", hsa: "HSA", credit: "Credit card debt" };

export default function Accounts() {
  const qc = useQueryClient();
  const nw = useQuery({ queryKey: ["networth"], queryFn: () => api.get<NetWorth>("/api/insights/networth") });
  const runs = useQuery({ queryKey: ["sync-runs"], queryFn: () => api.get<SyncRun[]>("/api/sync/runs", { limit: 5 }) });
  const refreshAll = () => { void qc.invalidateQueries(); };
  const sync = useMutation({ mutationFn: () => api.post<{ run_id: number; status: string }>("/api/sync"), onSettled: refreshAll });

  return (
    <>
      <PageHeader title="Accounts" />
      <Async q={nw}>
        {(d) => {
          const items = new Map<number, (typeof d.accounts)[number]>();
          d.accounts.forEach((a) => { if (a.item_id !== null && !items.has(a.item_id)) items.set(a.item_id, a); });
          return (
            <>
              <h2>Connections</h2>
              <div className="stack">
                {[...items.values()].map((a) => (
                  <div key={a.item_id} className="card row between">
                    <div><strong>{a.institution}</strong> <Pill kind={a.status === "healthy" ? "good" : "bad"}>{a.status}</Pill>
                      <span className="muted small"> {a.last_synced_at ? `synced ${formatDateTime(a.last_synced_at)}` : ""}</span></div>
                    {a.status !== "healthy" ? <a className="btn secondary" href="/link">Reconnect</a> : null}
                  </div>
                ))}
                <div><a className="btn secondary" href="/link">Link a new institution</a></div>
              </div>

              <h2>Sync</h2>
              <div className="row">
                <button onClick={() => sync.mutate()} disabled={sync.isPending}>{sync.isPending ? "Syncing, classifying, matching…" : "Sync now"}</button>
                {sync.isSuccess ? <Alert kind={sync.data.status === "ok" ? "good" : "warn"}>Finished: {sync.data.status}</Alert> : null}
              </div>
              {sync.isError ? <ErrorBox error={sync.error} /> : null}
              <Async q={runs}>
                {(rs) => (
                  <div style={{ marginTop: 12 }}><Table>
                    <thead><tr><th>When</th><th>Trigger</th><th>Status</th></tr></thead>
                    <tbody>{rs.map((r) => <tr key={r.id}><td>{formatDateTime(r.started_at)}</td><td>{r.trigger}</td><td>{r.status}</td></tr>)}</tbody>
                  </Table></div>
                )}
              </Async>

              <h2>Balances</h2>
              <Table>
                <thead><tr><th>Institution</th><th>Account</th><th>Type</th><th className="num">Balance</th><th>As of</th><th></th></tr></thead>
                <tbody>
                  {d.accounts.map((a) => (
                    <tr key={a.id}><td>{a.institution}</td><td>{a.name}{a.mask ? ` ··${a.mask}` : ""}</td><td>{LABEL[a.class]}</td>
                      <td className="num">{formatCents(a.balance_cents)}</td><td>{a.as_of ?? "–"}</td><td>{a.manual ? <Pill>manual</Pill> : null}{a.stale ? <> <Pill kind="warn">stale</Pill></> : null}</td></tr>
                  ))}
                </tbody>
              </Table>
              <ManualBalance accounts={d.accounts.filter((a) => a.manual)} />
            </>
          );
        }}
      </Async>
    </>
  );
}

function ManualBalance({ accounts }: { accounts: NetWorth["accounts"] }) {
  const qc = useQueryClient();
  const [id, setId] = useState<number | null>(accounts[0]?.id ?? null);
  const [amount, setAmount] = useState("");
  const [date, setDate] = useState(new Date().toISOString().slice(0, 10));
  const [local, setLocal] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: (cents: number) => api.post(`/api/accounts/${id}/balance`, { balance: (cents / 100).toFixed(2), date }),
    onSuccess: () => { setAmount(""); void qc.invalidateQueries(); },
  });
  if (!accounts.length) return null;
  const chosen = id ?? accounts[0]?.id ?? null;
  return (
    <>
      <h2>Manual balances</h2>
      <p className="muted small">Enter each manual account's balance about once a month. It counts toward net worth only.</p>
      <form className="card stack" onSubmit={(e) => {
        e.preventDefault();
        const cents = parseDollars(amount);
        if (cents === null) { setLocal("Enter a dollar amount like 12345.67"); return; }
        setLocal(null); setId(chosen); save.mutate(cents);
      }}>
        <label>Account <select value={chosen ?? ""} onChange={(e) => setId(Number(e.target.value))}>
          {accounts.map((a) => <option key={a.id} value={a.id}>{a.name} (last: {formatCents(a.balance_cents)} on {a.as_of ?? "–"})</option>)}</select></label>
        <label>Balance in dollars <input className="money" inputMode="decimal" placeholder="12345.67" value={amount} onChange={(e) => setAmount(e.target.value)} /></label>
        <label>As of <input type="date" value={date} onChange={(e) => setDate(e.target.value)} /></label>
        <div className="row"><button disabled={save.isPending}>Save balance</button>{save.isSuccess ? <Alert kind="good">Saved.</Alert> : null}</div>
        {local ? <p className="neg small">{local}</p> : null}
        {save.isError ? <ErrorBox error={save.error} /> : null}
      </form>
    </>
  );
}
