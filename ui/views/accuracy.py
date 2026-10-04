import pandas as pd
import streamlit as st
from api import get

st.title("Accuracy")
who = st.radio("Labels from", ["All", "ananth", "assistant"], horizontal=True)
r = get("/api/accuracy", **({} if who == "All" else {"labeled_by": who}))
st.caption(f"{r['labeled']} confirmed labels. {r['note']}")

def table(d):
    return pd.DataFrame([{"confidence band": k, "labels": v["n"], "correct": v["correct"],
                          "accuracy": None if v["accuracy"] is None else round(v["accuracy"] * 100, 1)} for k, v in d.items()])

c1, c2 = st.columns(2)
c1.subheader("Jev · Layer 1 (type)"); c1.dataframe(table(r["jev_layer1"]), hide_index=True, use_container_width=True)
c2.subheader("Jev · Layer 2 (category)"); c2.dataframe(table(r["jev_layer2"]), hide_index=True, use_container_width=True)

st.subheader("Baseline: Plaid's own categories (mapped to yours)")
pb = r["plaid_baseline"]
st.dataframe(pd.DataFrame([{"measure": k.replace("_", " "), "labels": v["n"], "correct": v["correct"],
                            "accuracy": None if v["accuracy"] is None else round(v["accuracy"] * 100, 1)} for k, v in pb.items()]),
             hide_index=True, use_container_width=True)

st.subheader("Who settles each transaction, by month")
h = pd.DataFrame(r["handling_over_time"])
if not h.empty:
    st.bar_chart(h.set_index("month")[["rule", "jev", "ananth", "assistant"]])
