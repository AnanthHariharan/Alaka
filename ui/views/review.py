import streamlit as st
from api import get, post

st.title("Weekly review")
opts = get("/api/review/options")
cnt = get("/api/review/count")
c1, c2, c3 = st.columns(3)
c1.metric("Needs review", cnt["needs_review"]); c2.metric("Flagged", cnt["flagged"]); c3.metric("Total waiting", cnt["total"])

mode = st.radio("Show", ["Queue", "Audit sample (random auto-applied)"], horizontal=True, label_visibility="collapsed")
if mode == "Queue":
    items = get("/api/review/queue", limit=25)
else:
    n = st.slider("Sample size", 5, 50, 10)
    items = get("/api/review/audit", n=n)
if not items:
    st.success("Nothing waiting. 🎉")

for it in items:
    s = it["suggestion"]
    with st.container(border=True):
        top, right = st.columns([3, 2])
        top.markdown(f"**{it['merchant']}**  \n{it['date']} · {it['account']} · `{it['plaid_category']}`")
        right.markdown(f"### {it['amount']}")
        conf = " / ".join(f"{x:.2f}" for x in (s["flow_type_conf"], s["category_conf"]) if x is not None)
        tags = ", ".join(s["tags"]) if s["tags"] else ""
        st.markdown(f"Suggested: **{s['flow_type']}**" + (f" / **{s['category']}**" if s["category"] else "")
                    + f" · confidence {conf or '-'} · {s['source']}" + (f" · tags: {tags}" if tags else ""))
        if s["reason"]:
            st.caption(f"Why it's here: {s['reason']}")
        if it["always_ask_merchant"]:
            st.caption("Always-ask merchant")
        a, b = st.columns([1, 4])
        if a.button("✅ Accept", key=f"a{it['id']}"):
            try:
                post(f"/api/review/{it['id']}/accept"); st.rerun()
            except RuntimeError as e:
                st.error(str(e))
        with b.expander("✏️ Correct"):
            flow = st.selectbox("Type", opts["flow_types"], index=opts["flow_types"].index(s["flow_type"]), key=f"f{it['id']}")
            cat = None
            if flow == "spending":
                cats = opts["categories"]
                cat = st.selectbox("Category", cats, index=cats.index(s["category"]) if s["category"] in cats else 0, key=f"c{it['id']}")
            always = st.checkbox(f"Always apply to \"{it['merchant']}\"", key=f"r{it['id']}")
            reimb = st.checkbox("Reimbursable work expense", value="is_reimbursable" in s["tags"], key=f"t{it['id']}") if flow == "spending" else None
            if st.button("Save correction", key=f"s{it['id']}"):
                try:
                    r = post(f"/api/review/{it['id']}/correct", {"flow_type": flow, "category": cat, "always": always,
                                                                 "tags": {"is_reimbursable": reimb} if reimb is not None else None})
                    if r["rule_created"]:
                        st.toast(f"Rule saved for {r['rule_created']}")
                    st.rerun()
                except RuntimeError as e:
                    st.error(str(e))
