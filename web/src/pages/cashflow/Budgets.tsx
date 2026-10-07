import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../../api";
import { useToast } from "../../components/toast";
import { Async, ErrorBox } from "../../components/ui";
import { centsToInput, currentMonth, formatWhole, label, parseDollars } from "../../format";
import type { BudgetRow, BudgetStatus } from "../../types";

/** A budget's state in words. `current` = the month is still in progress. */
export function budgetStatus(r: BudgetRow, current: boolean): { text: string; tone: "pos" | "up" | "neg" | "muted" } {
  if (r.budget === null) return { text: "No budget", tone: "muted" };
  if (r.over) return { text: `${formatWhole(r.spent - r.budget)} over`, tone: "neg" };
  // Exactly used up (rent paid on the 1st): the server's straight-line projection would wrongly say "heading over".
  if (r.budget - r.spent < 100) return { text: "Used in full", tone: "muted" };
  if (!current) return r.budget - r.spent < 100 ? { text: "Right on budget", tone: "pos" } : { text: `${formatWhole(r.budget - r.spent)} left over`, tone: "pos" };
  if (r.projected_over) return { text: `Heading ${formatWhole(r.projected - r.budget)} over`, tone: "up" };
  return { text: `On pace · ${formatWhole(r.budget - r.spent)} left`, tone: "pos" };
}

export default function Budgets({ month }: { month: string }) {
  const q = useQuery({ queryKey: ["budget-status", month], queryFn: () => api.get<BudgetStatus>("/api/budgets/status", { month }) });
  const [toast, show] = useToast();
  return (
    <div className="tab-body">
      <Async q={q}>{(s) => <Body s={s} onSaved={show} />}</Async>
      {toast}
    </div>
  );
}

function Body({ s, onSaved }: { s: BudgetStatus; onSaved: (msg: string) => void }) {
  const current = s.month === currentMonth();
  const budgeted = s.rows.filter((r) => r.budget !== null);
  const without = s.rows.filter((r) => r.budget === null && r.spent > 0);
  const left = s.total_budget - s.spent_in_budgeted;
  const daysLeft = s.days_in_month - s.days_elapsed;
  const pace = (s.days_elapsed / s.days_in_month) * 100;
  return (
    <>
      {s.total_budget ? (
        <div className="card strip">
          <div><div className="k">Budgeted</div><div className="v amt">{formatWhole(s.total_budget)}</div><div className="h">Across {budgeted.length} categor{budgeted.length === 1 ? "y" : "ies"}</div></div>
          <div><div className="k">Spent in them</div><div className="v amt">{formatWhole(s.spent_in_budgeted)}</div>
            <div className="h">{Math.round((s.spent_in_budgeted / s.total_budget) * 100)}% used{current ? ` · day ${s.days_elapsed} of ${s.days_in_month}` : ""}</div></div>
          <div><div className="k">{current ? "Left this month" : "Left over"}</div><div className={`v amt ${left >= 0 ? "pos" : "neg"}`}>{formatWhole(left)}</div>
            <div className="h">{current && left > 0 && daysLeft > 0 ? <>About <span className="amt">{formatWhole(left / daysLeft)}</span> a day for the rest of the month</> : left < 0 ? "Over budget overall" : "Unspent budget for the month"}</div></div>
        </div>
      ) : null}

      <section>
        <div className="sec-head"><h2>Budgets</h2><span className="note">{current ? "The line marks an even pace for today. " : ""}Select an amount to change it.</span></div>
        {budgeted.length === 0 ? (
          <div className="card empty">No budgets yet. Add one below for the categories you want to keep an eye on.</div>
        ) : (
          <ul className="card budgets">
            {budgeted.map((r) => {
              const st = budgetStatus(r, current);
              const tone = r.over ? "bad" : current && r.projected_over && r.budget !== null && r.budget - r.spent >= 100 ? "warn" : "";
              return (
                <li key={r.category}>
                  <span className="name">{label(r.category)}</span>
                  <span className={`status ${st.tone}`}>{st.text}</span>
                  <div className="meter" role="progressbar" aria-label={`${label(r.category)} budget used`} aria-valuenow={Math.round(Math.min(100, r.pct ?? 0))} aria-valuemin={0} aria-valuemax={100}>
                    <div className={`fill ${tone}`} style={{ width: `${Math.min(100, r.pct ?? 0)}%` }} />
                    {current ? <div className="mark" style={{ left: `${pace}%` }} /> : null}
                  </div>
                  <div className="of"><span className="amt">{formatWhole(r.spent)}</span> of <BudgetAmount category={r.category} cents={r.budget as number} onSaved={onSaved} /> a month</div>
                </li>
              );
            })}
          </ul>
        )}
      </section>

      {without.length ? (
        <section>
          <div className="sec-head"><h2>Spending without a budget</h2></div>
          <ul className="nobudget">
            {without.map((r) => <li key={r.category}>{label(r.category)} <span className="muted amt">{formatWhole(r.spent)}</span><BudgetAmount category={r.category} cents={null} onSaved={onSaved} /></li>)}
          </ul>
        </section>
      ) : null}
      {s.unattributed ? <p className="muted small"><span className="amt">{formatWhole(s.unattributed)}</span> of spending isn't in a category yet, so no budget counts it.</p> : null}
    </>
  );
}

/** Shows the amount as a button; selecting it turns it into a field. Enter or leaving saves, Escape cancels, blank removes. */
function BudgetAmount({ category, cents, onSaved }: { category: string; cents: number | null; onSaved: (msg: string) => void }) {
  const qc = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: (monthly: string | null) => api.put(`/api/budgets/${category}`, { monthly }),
    onSuccess: (_, monthly) => {
      setEditing(false);
      onSaved(monthly === null ? `${label(category)} budget removed` : `${label(category)} budget set to ${formatWhole(parseDollars(monthly) ?? 0)} a month`);
      for (const k of ["budget-status", "budgets", "overview"]) void qc.invalidateQueries({ queryKey: [k] });
    },
  });
  const commit = () => {
    const t = text.trim();
    if (t === (cents === null ? "" : centsToInput(cents))) { setEditing(false); return; }
    if (t === "") { if (cents !== null) save.mutate(null); else setEditing(false); return; }
    const v = parseDollars(t);
    if (v === null || v === 0) { setErr("Enter an amount like 600 or 1,250.50"); return; }
    setErr(null);
    save.mutate(centsToInput(v));
  };
  if (!editing) {
    return cents === null
      ? <button type="button" className="secondary small" onClick={() => { setText(""); setEditing(true); }}>Add budget</button>
      : <button type="button" className="edit amt" aria-label={`Change the ${label(category)} budget, now ${formatWhole(cents)}`} onClick={() => { setText(centsToInput(cents)); setEditing(true); }}>{formatWhole(cents)}</button>;
  }
  return (
    <span className="edit-wrap">
      $<input className="money-in" autoFocus inputMode="decimal" aria-label={`Monthly budget for ${label(category)}`} aria-invalid={Boolean(err)} value={text} placeholder="600"
              onChange={(e) => setText(e.target.value)} onBlur={commit}
              onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); commit(); } if (e.key === "Escape") { setErr(null); setEditing(false); } }} />
      {err ? <span className="neg small"> {err}</span> : null}
      {save.isError ? <ErrorBox error={save.error} /> : null}
    </span>
  );
}
