import streamlit as st

st.set_page_config(page_title="Alaka", page_icon="💠", layout="wide")
pages = [
    st.Page("views/overview.py", title="Overview", icon="🏠", default=True),
    st.Page("views/spending.py", title="Spending", icon="🧾"),
    st.Page("views/cashflow.py", title="Cash flow", icon="💸"),
    st.Page("views/networth.py", title="Net worth", icon="📈"),
    st.Page("views/budgets.py", title="Budgets", icon="🎯"),
    st.Page("views/subscriptions.py", title="Subscriptions", icon="🔁"),
    st.Page("views/accounts.py", title="Accounts", icon="🏦"),
    st.Page("views/review.py", title="Review", icon="✅"),
    st.Page("views/accuracy.py", title="Accuracy", icon="🧪"),
]
try:
    from api import get
    st.sidebar.metric("Waiting for review", get("/api/review/count")["total"])
except Exception:
    st.sidebar.error("API not reachable. Run `alaka ui`.")
st.navigation(pages).run()
