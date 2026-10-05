import pandas as pd
import streamlit as st
from api import get
from fmt import dollars, money

st.title("Cash flow")
st.caption("Income vs spending per month. Transfers, card payments and investment activity are excluded. "
           "Net = income + reimbursements - spending (net of refunds).")
cf = get("/api/insights/cashflow")
df = pd.DataFrame([{"month": r["month"], "Income": dollars(r["income"] + r["reimbursements"]), "Spending": dollars(r["spending"])} for r in cf]).set_index("month")
st.bar_chart(df, stack=False)
st.dataframe([{"month": r["month"], "income": money(r["income"]), "reimbursements": money(r["reimbursements"]),
               "spending": money(r["spending"]), "net": money(r["net"]), "awaiting review": r["unresolved_count"]} for r in reversed(cf)],
             hide_index=True, use_container_width=True)
tot = sum(r["net"] for r in cf)
st.metric("Net cash flow, all months", money(tot))
