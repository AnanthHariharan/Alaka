from datetime import date

import streamlit as st
from api import BASE, get, post
from fmt import CLASS_LABEL, mm, money

st.title("Accounts")
nw = get("/api/insights/networth")
accts = nw["accounts"]

st.subheader("Connections")
seen = {}
for a in accts:
    if a["item_id"] is not None and a["item_id"] not in seen:
        seen[a["item_id"]] = a
for a in seen.values():
    c1, c2, c3 = st.columns([3, 2, 2])
    c1.markdown(f"**{a['institution']}**")
    ok = a["status"] == "healthy"
    c2.markdown(("🟢 healthy" if ok else f"🔴 {a['status']}") + (f" · synced {str(a['last_synced_at'])[:16].replace('T', ' ')}" if a["last_synced_at"] else ""))
    if not ok:
        c3.link_button("Reconnect", f"{BASE}/link", help="Opens the Link page; use Reconnect next to this institution (Plaid update mode)")
st.link_button("Link a new institution", f"{BASE}/link")

st.subheader("Sync")
if st.button("Sync now"):
    try:
        with st.spinner("Syncing, classifying and matching (can take a minute)…"):
            res = post("/api/sync")   # runs inline and returns when finished
        (st.success if res["status"] == "ok" else st.warning)(f"Finished: {res['status']}")
    except RuntimeError as e:         # e.g. a refresh is already running
        st.warning(str(e))
runs = get("/api/sync/runs", limit=5)
st.dataframe([{"when": str(r["started_at"])[:16].replace("T", " "), "trigger": r["trigger"], "status": r["status"]} for r in runs], hide_index=True)

st.subheader("Balances")
st.dataframe([{"institution": a["institution"], "account": f"{a['name']} ··{a['mask'] or ''}", "type": CLASS_LABEL[a["class"]],
               "balance": money(a["balance_cents"]), "as of": a["as_of"], "manual": "✎" if a["manual"] else "",
               "stale": "⚠️" if a["stale"] else ""} for a in accts], hide_index=True, use_container_width=True)

manual = [a for a in accts if a["manual"]]
if manual:
    st.subheader("Manual balances")
    st.caption("Enter each manual account's balance (about once a month). It counts toward net worth only.")
    with st.form("manual"):
        acct = st.selectbox("Account", manual, format_func=lambda a: f"{a['name']} (last: {mm(a['balance_cents'])} on {a['as_of'] or '-'})")
        amount = st.text_input("Balance in dollars", placeholder="12345.67")
        on = st.date_input("As of", value=date.today())
        if st.form_submit_button("Save balance"):
            try:
                post(f"/api/accounts/{acct['id']}/balance", {"balance": amount.replace(",", "").replace("$", "").strip(), "date": on.isoformat()})
                st.success("Saved."); st.rerun()
            except RuntimeError as e:
                st.error(str(e))
