import streamlit as st
from api import get
from fmt import CLASS_LABEL, mm, money

st.title("Overview")
o = get("/api/insights/overview")
m, b, nw = o["month"], o["budget"], o["net_worth"]

c1, c2, c3, c4 = st.columns(4)
c1.metric("Net worth", money(nw["total"]))
c2.metric(f"Spending {m['label']}", money(m["net"]), help="Gross spending minus refunds. Transfers and card payments excluded.")
c3.metric("Cash flow this month", money(m["cash_flow"]), help="Income + reimbursements - spending (net of refunds).")
c4.metric("Waiting for review", o["review"]["total"], help=f"{o['review']['needs_review']} need review, {o['review']['flagged']} flagged")

if b["total_budget"]:
    pct = b["spent_in_budgeted"] / b["total_budget"]
    pace = b["days_elapsed"] / b["days_in_month"]
    st.progress(min(pct, 1.0), text=f"Budget: {mm(b['spent_in_budgeted'])} of {mm(b['total_budget'])} ({pct:.0%}) · {pace:.0%} of the month gone")
else:
    st.info("No budgets set yet. Add them on the Budgets page.")

st.caption(f"Net worth: " + " · ".join(f"{CLASS_LABEL[k]} {mm(v)}" for k, v in nw["by_class"].items() if v))
if m["unresolved"]["count"]:
    st.caption(f"{m['unresolved']['count']} transactions this month await review (spending among them: {mm(m['unresolved']['spending_cents'])}), so totals may move.")
for a in o["connections_needing_attention"]:
    st.warning(f"{a['institution']} needs attention ({a['status']}). Go to Accounts → Reconnect.")
if nw["stale_manual"]:
    st.warning("Manual balances not updated in over a month: " + ", ".join(nw["stale_manual"]))
if nw["missing"]:
    st.warning("No balance yet for: " + ", ".join(nw["missing"]))
ls = o["last_sync"]
st.caption(f"Last refresh: {ls['status']} at {str(ls['finished_at'])[:16].replace('T', ' ')} ({ls['trigger']})" if ls else "No sync has run yet.")

st.subheader("Most unusual purchases this month")
u = get("/api/insights/unusual", start=f"{m['label']}-01", min_score=1.0, limit=5)
if u:
    st.dataframe([{"date": x["date"], "merchant": x["merchant"], "amount": money(x["amount_cents"]), "typical": money(x["typical_cents"]),
                   "score": x["score"], "category": x["category"]} for x in u], hide_index=True, use_container_width=True)
else:
    st.caption("Nothing unusual.")
