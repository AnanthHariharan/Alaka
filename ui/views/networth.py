import pandas as pd
import streamlit as st
from api import get
from fmt import CLASS_LABEL, dollars, mm, money

st.title("Net worth")
nw = get("/api/insights/networth")
st.metric("Net worth today", money(nw["total"]))
cols = st.columns(len(nw["by_class"]))
for col, (k, v) in zip(cols, nw["by_class"].items()):
    col.metric(CLASS_LABEL[k], money(v))
st.caption("Investment, retirement and HSA balances count here and never in cash flow. Credit card debt is negative.")
if nw["stale_manual"]:
    st.warning("Manual balances older than a month: " + ", ".join(nw["stale_manual"]) + " (update them on Accounts).")

series = get("/api/insights/networth/series")
df = pd.DataFrame([{"date": p["date"], **{CLASS_LABEL[k]: (None if v is None else dollars(v)) for k, v in p["by_class"].items()}} for p in series]).set_index("date")
st.subheader("Over time, by type")
st.line_chart(df)
st.caption("Cash and credit history is derived from your transactions. Investment, retirement and HSA values only exist from "
           "the first balance snapshot (Plaid syncing or a manual entry), so those lines start later. Nothing is extrapolated.")

st.subheader("Accounts")
st.dataframe([{"institution": a["institution"], "account": f"{a['name']} ··{a['mask'] or ''}", "type": CLASS_LABEL[a["class"]],
               "balance": money(a["balance_cents"]), "as of": a["as_of"], "stale": "⚠️" if a["stale"] else ""} for a in nw["accounts"]],
             hide_index=True, use_container_width=True)
