from datetime import date

import pandas as pd
import streamlit as st
from api import get, put
from fmt import mm, money

st.title("Budgets")
today = date.today()
months = [f"{today.year:04d}-{today.month:02d}"] + [f"{(today.replace(day=1) - pd.DateOffset(months=i)):%Y-%m}" for i in range(1, 9)]
month = st.selectbox("Month", months)
s = get("/api/budgets/status", month=month)

if s["total_budget"]:
    pct = s["spent_in_budgeted"] / s["total_budget"]
    st.progress(min(pct, 1.0), text=f"{mm(s['spent_in_budgeted'])} of {mm(s['total_budget'])} ({pct:.0%}) · day {s['days_elapsed']} of {s['days_in_month']}")
st.caption(f"All spending this month: {mm(s['spent_total'])} (net of refunds and attributed reimbursements)"
           + (f" · {mm(s['unattributed'])} is unattributed (refunds/spending without a category)" if s["unattributed"] else ""))

for r in s["rows"]:
    c1, c2 = st.columns([3, 2])
    if r["budget"]:
        c1.progress(min(r["pct"] / 100, 1.0), text=f"{r['category'].replace('_', ' ')}: {mm(r['spent'])} of {mm(r['budget'])} ({r['pct']:.0f}%)")
        note = "🔴 over budget" if r["over"] else ("🟠 on pace to exceed: " + mm(r["projected"]) if r["projected_over"] else f"{mm(r['remaining'])} left")
        c2.caption(note)
    else:
        c1.caption(f"{r['category'].replace('_', ' ')}: {mm(r['spent'])} · no budget")

st.subheader("Set monthly budgets")
current = get("/api/budgets")
cats = get("/api/review/options")["categories"]
edit = pd.DataFrame({"category": cats, "monthly budget ($)": [f"{current[c] / 100:.2f}" if c in current else "" for c in cats]})
new = st.data_editor(edit, hide_index=True, use_container_width=True, disabled=["category"], key="budget_editor")
if st.button("Save budgets", type="primary"):
    errs = 0
    for c, v in zip(new["category"], new["monthly budget ($)"]):
        old = f"{current[c] / 100:.2f}" if c in current else ""
        if (v or "").strip() != old:
            try:
                put(f"/api/budgets/{c}", {"monthly": (v or "").strip() or None})
            except RuntimeError as e:
                errs += 1; st.error(f"{c}: {e}")
    if not errs:
        st.success("Saved."); st.rerun()
