import streamlit as st
from api import get
from fmt import money

st.title("Subscriptions")
st.caption("Recurring charges: same merchant, similar amount (±10%), regular interval. "
           "\"Jev agrees\" means Jev also judged most charges to be a subscription.")
r = get("/api/insights/subscriptions")
c1, c2 = st.columns(2)
c1.metric("Active, per month", money(r["active_monthly_cents"]))
c2.metric("Active, per year", money(r["active_yearly_cents"]))
only = st.checkbox("Only ones Jev agrees are subscriptions", value=False)
subs = [s for s in r["subscriptions"] if s["jev_confirmed"] or not only]
if not subs:
    st.info("No recurring charges detected yet.")
st.dataframe([{"merchant": s["merchant"], "every": s["cadence"], "charges": s["charges"], "last amount": money(s["last_amount_cents"]),
               "per month": money(s["monthly_cents"]), "per year": money(s["yearly_cents"]), "last charged": s["last_charge"],
               "next expected": s["next_expected"], "status": "active" if s["active"] else "lapsed",
               "Jev agrees": "✓" if s["jev_confirmed"] else "", "category": s["category"], "account": s["account"]} for s in subs],
             hide_index=True, use_container_width=True)
