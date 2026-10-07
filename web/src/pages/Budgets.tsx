import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api } from "../api";
import { Alert, Async, Bar, ErrorBox, PageHeader } from "../components/ui";
import { centsToInput, formatCents, formatPct, parseDollars, recentMonths, titleCase } from "../format";
import type { BudgetStatus, ReviewOptions } from "../types";

/** What to save: only the categories whose text changed. Blank = remove the budget. Invalid text is reported, not sent. */
export function budgetChanges(current: Record<string, number>, edits: Record<string, string>) {
  const puts: { category: string; monthly: string | null }[] = [];
  const errors: Record<string, string> = {};
  for (const [category, text] of Object.entries(edits)) {
    const was = current[category] !== undefined ? centsToInput(current[category] as number) : "";
    const t = text.trim();
    if (t === was) continue;
    if (t === "") { puts.push({ category, monthly: null }); continue; }
    const cents = parseDollars(t);
    if (cents === null) { errors[category] = "Enter a dollar amount like 600 or 1,250.50"; continue; }
    puts.push({ category, monthly: centsToInput(cents) });
  }
  return { puts, errors };
}

export default function Budgets() {
  const qc = useQueryClient();
  const months = recentMonths(9);
  const [month, setMonth] = useState(months[0] as string);
  const status = useQuery({ queryKey: ["budget-status", month], queryFn: () => api.get<BudgetStatus>("/api/budgets/status", { month }) });
  const budgets = useQuery({ queryKey: ["budgets"], queryFn: () => api.get<Record<string, number>>("/api/budgets") });
  const options = useQuery({ queryKey: ["review-options"], queryFn: () => api.get<ReviewOptions>("/api/review/options") });
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});

  useEffect(() => {
    if (budgets.data && options.data) {
      setEdits(Object.fromEntries(options.data.categories.map((c) => [c, budgets.data[c] !== undefined ? centsToInput(budgets.data[c] as number) : ""])));
    }
  }, [budgets.data, options.data]);

  const save = useMutation({
    mutationFn: async () => {
      const { puts, errors: errs } = budgetChanges(budgets.data ?? {}, edits);
      setErrors(errs);
      if (Object.keys(errs).length) throw new Error("Fix the highlighted amounts first.");
      for (const p of puts) await api.put(`/api/budgets/${p.category}`, { monthly: p.monthly });
      return puts.length;
    },
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ["budgets"] }); void qc.invalidateQueries({ queryKey: ["budget-status"] }); void qc.invalidateQueries({ queryKey: ["overview"] }); },
  });

  return (
    <>
      <PageHeader title="Budgets" subtitle="Spent = gross − refunds − reimbursements attributed to the category." />
      <label>Month <select value={month} onChange={(e) => setMonth(e.target.value)}>{months.map((m) => <option key={m}>{m}</option>)}</select></label>
      <Async q={status}>
        {(s) => {
          const pct = s.total_budget ? (s.spent_in_budgeted / s.total_budget) * 100 : 0;
          return (
            <div className="stack" style={{ marginTop: 12 }}>
              {s.total_budget ? (
                <div className="card">
                  <div className="row between"><strong>Total</strong><span className="muted small">{formatCents(s.spent_in_budgeted)} of {formatCents(s.total_budget)} ({pct.toFixed(0)}%) · day {s.days_elapsed} of {s.days_in_month}</span></div>
                  <div style={{ marginTop: 8 }}><Bar label="Total budget used" pct={pct} tone={pct > 100 ? "bad" : undefined} pace={(s.days_elapsed / s.days_in_month) * 100} /></div>
                </div>
              ) : null}
              <p className="muted small">All spending this month: {formatCents(s.spent_total)}{s.unattributed ? ` · ${formatCents(s.unattributed)} is unattributed (refunds or spending without a category)` : ""}</p>
              {s.rows.map((r) => (
                <div key={r.category} className="card">
                  <div className="row between">
                    <strong>{titleCase(r.category)}</strong>
                    {r.budget ? (
                      <span className="small">{formatCents(r.spent)} of {formatCents(r.budget)} ({formatPct(r.pct)}) · {r.over ? <span className="neg">over budget</span> : r.projected_over ? <span style={{ color: "var(--warn)" }}>on pace for {formatCents(r.projected)}</span> : `${formatCents(r.remaining)} left`}</span>
                    ) : <span className="muted small">{formatCents(r.spent)} · no budget</span>}
                  </div>
                  {r.budget ? <div style={{ marginTop: 8 }}><Bar label={`${titleCase(r.category)} budget used`} pct={r.pct ?? 0} tone={r.over ? "bad" : r.projected_over ? "warn" : undefined} pace={(s.days_elapsed / s.days_in_month) * 100} /></div> : null}
                </div>
              ))}
            </div>
          );
        }}
      </Async>

      <h2>Set monthly budgets</h2>
      <p className="muted small">Leave blank for no budget.</p>
      <div className="card stack">
        {(options.data?.categories ?? []).map((c) => (
          <div key={c} className="row between">
            <label htmlFor={`b-${c}`}>{titleCase(c)}</label>
            <span>
              $<input id={`b-${c}`} className="money" inputMode="decimal" value={edits[c] ?? ""} placeholder="–" aria-invalid={Boolean(errors[c])}
                      onChange={(e) => setEdits({ ...edits, [c]: e.target.value })} />
              {errors[c] ? <span className="neg small"> {errors[c]}</span> : null}
            </span>
          </div>
        ))}
        <div className="row">
          <button onClick={() => save.mutate()} disabled={save.isPending}>{save.isPending ? "Saving…" : "Save budgets"}</button>
          {save.isSuccess ? <Alert kind="good">Saved.</Alert> : null}
        </div>
        {save.isError ? <ErrorBox error={save.error} /> : null}
      </div>
    </>
  );
}
