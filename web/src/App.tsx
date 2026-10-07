import { useQuery } from "@tanstack/react-query";
import { lazy, Suspense } from "react";
import { Link, NavLink, Route, Routes } from "react-router-dom";
import { api } from "./api";
import { Loading } from "./components/ui";
import Overview from "./pages/Overview";
import type { ReviewCount } from "./types";

// Each page loads on demand, so the charting library is only downloaded on pages that draw charts.
const Spending = lazy(() => import("./pages/Spending"));
const CashFlow = lazy(() => import("./pages/CashFlow"));
const NetWorth = lazy(() => import("./pages/NetWorth"));
const Budgets = lazy(() => import("./pages/Budgets"));
const Subscriptions = lazy(() => import("./pages/Subscriptions"));
const Accounts = lazy(() => import("./pages/Accounts"));
const Review = lazy(() => import("./pages/Review"));
const Accuracy = lazy(() => import("./pages/Accuracy"));

const NAV = [
  { to: "/", label: "Overview", end: true },
  { to: "/spending", label: "Spending" },
  { to: "/cash-flow", label: "Cash flow" },
  { to: "/net-worth", label: "Net worth" },
  { to: "/budgets", label: "Budgets" },
  { to: "/subscriptions", label: "Subscriptions" },
  { to: "/accounts", label: "Accounts" },
  { to: "/review", label: "Review", badge: true },
  { to: "/accuracy", label: "Accuracy" },
];

// The day, written out as a ledger would date its page.
const today = () => new Date().toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });

export default function App() {
  const count = useQuery({ queryKey: ["review-count"], queryFn: () => api.get<ReviewCount>("/api/review/count") });
  return (
    <div className="layout">
      <nav className="nav" aria-label="Main">
        <Link to="/" className="brand" aria-label="alakā, overview">alakā</Link>
        {NAV.map((n) => (
          <NavLink key={n.to} to={n.to} end={n.end}>
            {n.label}
            {n.badge && count.data && count.data.total > 0 ? <span className="badge" aria-label={`${count.data.total} waiting`}>{count.data.total}</span> : null}
          </NavLink>
        ))}
        <div className="nav-foot">{today()}</div>
      </nav>
      <main>
        <Suspense fallback={<Loading />}>
        <Routes>
          <Route path="/" element={<Overview />} />
          <Route path="/spending" element={<Spending />} />
          <Route path="/cash-flow" element={<CashFlow />} />
          <Route path="/net-worth" element={<NetWorth />} />
          <Route path="/budgets" element={<Budgets />} />
          <Route path="/subscriptions" element={<Subscriptions />} />
          <Route path="/accounts" element={<Accounts />} />
          <Route path="/review" element={<Review />} />
          <Route path="/accuracy" element={<Accuracy />} />
          <Route path="*" element={<p>Page not found. <a href="/">Back to the overview</a></p>} />
        </Routes>
        </Suspense>
      </main>
    </div>
  );
}
