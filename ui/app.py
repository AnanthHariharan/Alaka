import streamlit as st

st.set_page_config(page_title="Alaka", page_icon="💠", layout="wide")
pages = [st.Page("views/review.py", title="Review", icon="✅", default=True),
         st.Page("views/accuracy.py", title="Accuracy", icon="🎯")]
try:
    from api import get
    n = get("/api/review/count")["total"]
    st.sidebar.metric("Waiting for review", n)
except Exception:
    st.sidebar.error("API not reachable. Run `alaka serve`.")
st.navigation(pages).run()
