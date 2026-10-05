import pandas as pd
import streamlit as st
from api import get
from fmt import dollars, mm, money

st.title("Spending")
accounts = [a for a in get("/api/insights/networth")["accounts"] if a["class"] in ("cash", "credit", "hsa") and not a["manual"]]
labels = {a["id"]: f"{a['institution']} · {a['name']}" for a in accounts}
c1, c2 = st.columns([3, 2])
sel = c1.multiselect("Accounts", list(labels), format_func=labels.get, placeholder="All accounts")
basis = c2.radio("Show", ["Gross", "Net of refunds", "Net of reimbursements"], horizontal=True, index=1)
key = {"Gross": "gross", "Net of refunds": "net", "Net of reimbursements": "net_of_reimbursed"}[basis]

months = get("/api/insights/spending", account_id=sel)
rows = [{"month": m["month"], "category": c, "amount": dollars(v[key])} for m in months for c, v in m["by_category"].items()]
df = pd.DataFrame(rows)
if df.empty:
    st.info("No spending yet."); st.stop()
pivot = df.pivot_table(index="month", columns="category", values="amount", aggfunc="sum").fillna(0)
st.bar_chart(pivot, stack=True)
tot = {m["month"]: m for m in months}
st.caption("Monthly totals: " + " · ".join(f"{k} {mm(v['net'] if key == 'net' else v['gross'] if key == 'gross' else v['net_of_reimbursements'])}" for k, v in tot.items()))

st.subheader("Category detail")
month = st.selectbox("Month", [m["month"] for m in reversed(months)])
cats = tot[month]["by_category"]
table = pd.DataFrame([{"category": c, "gross": money(v["gross"]), "refunds": money(v["refunds"]), "net": money(v["net"]),
                       "reimbursed": money(v["reimbursed"]), "_sort": v["gross"]} for c, v in cats.items()]).sort_values("_sort", ascending=False).drop(columns="_sort")
st.caption("Click a category row to see its transactions.")
ev = st.dataframe(table, hide_index=True, use_container_width=True, on_select="rerun", selection_mode="single-row")
if ev.selection.rows:
    cat = table.iloc[ev.selection.rows[0]]["category"]
    tx = get("/api/insights/transactions", month=month, category=cat, account_id=sel)
    st.markdown(f"**{cat}** · {month} · {len(tx)} transactions")
    st.dataframe([{"date": t["date"], "merchant": t["merchant"], "amount": money(t["amount_cents"]), "type": t["flow_type"],
                   "account": t["account"], "status": t["status"]} for t in tx], hide_index=True, use_container_width=True)
if tot[month]["unresolved"]["count"]:
    st.caption(f"{tot[month]['unresolved']['count']} transactions in {month} still await review.")
