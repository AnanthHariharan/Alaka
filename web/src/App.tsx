import { useQuery } from "@tanstack/react-query";
import { lazy, Suspense, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { Link, Navigate, NavLink, Route, Routes, useLocation } from "react-router-dom";
import { api } from "./api";
import { HOME_IN_APP, pendingDestination, useAuth } from "./auth";
import { AskButton, AssistantPanel, useAssistant } from "./components/assistant";
import { Alert, Loading, NotFound } from "./components/ui";
import Landing from "./pages/Landing";
import Overview from "./pages/Overview";
import SignIn from "./pages/SignIn";
import { timeAgo } from "./format";
import type { Overview as OverviewData, ReviewCount } from "./types";

// Each page loads on demand, so the charting library is only downloaded on pages that draw charts.
const CashFlow = lazy(() => import("./pages/CashFlow"));
const Wealth = lazy(() => import("./pages/Wealth"));
const Review = lazy(() => import("./pages/Review"));
const Settings = lazy(() => import("./pages/Accuracy"));
const People = lazy(() => import("./pages/People"));

const icon = (d: ReactNode) => <svg className="i" viewBox="0 0 24 24" aria-hidden="true">{d}</svg>;
const ICONS = {
  overview: icon(<><circle cx="12" cy="12" r="4" /><path d="M12 2.5v2.2M12 19.3v2.2M2.5 12h2.2M19.3 12h2.2M5.3 5.3l1.6 1.6M17.1 17.1l1.6 1.6M5.3 18.7l1.6-1.6M17.1 6.9l1.6-1.6" /></>),
  cashflow: icon(<><rect x="3" y="6" width="18" height="12" rx="2" /><circle cx="12" cy="12" r="2.6" /><path d="M6.5 9.5v5M17.5 9.5v5" /></>),
  wealth: icon(<path d="M3 19h18M5 19V10l7-5 7 5v9M9 19v-5h6v5" />),
  inbox: icon(<><path d="M3 13l2.5-7.5A2 2 0 0 1 7.4 4h9.2a2 2 0 0 1 1.9 1.5L21 13v5a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" /><path d="M3 13h5l1.5 2.5h5L16 13h5" /></>),
  settings: icon(<><circle cx="12" cy="12" r="3" /><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M4.9 19.1L7 17M17 7l2.1-2.1" /></>),
};

const NAV = [
  { to: HOME_IN_APP, label: "Overview", icon: ICONS.overview },
  { to: "/cash-flow", label: "Cash flow", icon: ICONS.cashflow },
  { to: "/wealth", label: "Wealth", icon: ICONS.wealth },
  { to: "/review", label: "Inbox", icon: ICONS.inbox, badge: true },
];

// Addresses from before the four-section layout keep working.
const MOVED: Record<string, string> = {
  "/spending": "/cash-flow", "/budgets": "/cash-flow/budgets", "/subscriptions": "/cash-flow/recurring",
  "/net-worth": "/wealth", "/accounts": "/wealth", "/accuracy": "/settings", "/inbox": "/review",
};
function Moved({ to }: { to: string }) {
  const { search } = useLocation();
  return <Navigate to={{ pathname: to, search }} replace />;
}

/**
 * One page per address: / is home, /sign-in signs in, /overview and the rest are the app.
 * Home and sign-in live outside the shell, so a signed-out visitor never triggers a data query.
 */
export default function App() {
  const auth = useAuth();
  const location = useLocation();
  if (location.pathname === "/sign-in") return <SignIn />;
  if (location.pathname === "/welcome") return <Navigate to="/" replace />; // the landing page's address before it moved to /
  if (location.pathname === "/") return <Home />;
  if (auth.status === "loading") return <Loading />;
  if (auth.status === "signedOut") {
    return <Navigate to="/sign-in" replace state={{ from: location.pathname + location.search + location.hash }} />;
  }
  return <Shell />;
}

function subscribeOnline(cb: () => void) {
  window.addEventListener("online", cb);
  window.addEventListener("offline", cb);
  return () => { window.removeEventListener("online", cb); window.removeEventListener("offline", cb); };
}

/** The installed app can open with no connection. Say so, instead of leaving the page on its loading placeholders. */
function OfflineNote() {
  const online = useSyncExternalStore(subscribeOnline, () => navigator.onLine);
  if (online) return null;
  return <Alert kind="info">You're offline. Your figures will load as soon as you're connected again.</Alert>;
}

/** Google sends people back to the root after sign-in. If a sign-in is under way, finish it; otherwise show home. */
function Home() {
  const auth = useAuth();
  if (!pendingDestination()) return <Landing />;
  if (auth.status === "loading") return <Loading />;
  if (auth.status === "signedIn") return <Navigate to={pendingDestination(true) ?? HOME_IN_APP} replace />;
  return <Navigate to="/sign-in" replace />; // it failed or was abandoned: the sign-in page explains which
}

function Shell() {
  const count = useQuery({ queryKey: ["review-count"], queryFn: () => api.get<ReviewCount>("/api/review/count") });
  const overview = useQuery({ queryKey: ["overview"], queryFn: () => api.get<OverviewData>("/api/insights/overview") });
  const sync = overview.data?.last_sync;
  const waiting = count.data?.total ?? 0;
  const canAsk = useAssistant();
  const [asking, setAsking] = useState(false);
  const opener = useRef<HTMLElement | null>(null);
  const toggleAsk = (e: { currentTarget: HTMLElement }) => { opener.current = e.currentTarget; setAsking((a) => !a); };
  const closeAsk = () => { setAsking(false); opener.current?.focus(); };
  return (
    <div className={asking ? "layout asking" : "layout"}>
      <header className="mobile-head">
        <Link to={HOME_IN_APP} className="brand" aria-label="alakā, overview">alakā</Link>
        <span className="row">
          {canAsk ? <AskButton open={asking} onClick={toggleAsk} label="Ask" /> : null}
          <NavLink to="/settings" className="settings-link" aria-label="Settings">{ICONS.settings}</NavLink>
        </span>
      </header>
      <nav className="nav" aria-label="Main">
        <Link to={HOME_IN_APP} className="brand" aria-label="alakā, overview">alakā</Link>
        {NAV.map((n) => (
          <NavLink key={n.to} to={n.to} className="main-link">
            {n.icon}<span className="label">{n.label}</span>
            {n.badge && waiting > 0 ? <span className="badge" aria-label={`${waiting} waiting`}>{waiting}</span> : null}
          </NavLink>
        ))}
        <div className="nav-spacer" />
        {canAsk ? <AskButton open={asking} onClick={toggleAsk}><span className="label">Ask</span></AskButton> : null}
        <NavLink to="/settings" className="side-only">{ICONS.settings}<span className="label">Settings</span></NavLink>
        {sync ? <div className="nav-foot"><b>Updated {timeAgo(sync.finished_at)}</b>{sync.status === "ok" ? "Synced automatically each day" : "The last update didn't finish"}</div> : null}
      </nav>
      <main>
        <OfflineNote />
        <Suspense fallback={<Loading />}>
        <Routes>
          <Route path="/overview" element={<Overview />} />
          <Route path="/cash-flow/*" element={<CashFlow />} />
          <Route path="/wealth" element={<Wealth />} />
          <Route path="/review" element={<Review />} />
          <Route path="/settings" element={<Settings />} />
          <Route path="/settings/people" element={<People />} />
          {Object.entries(MOVED).map(([from, to]) => <Route key={from} path={from} element={<Moved to={to} />} />)}
          <Route path="*" element={<NotFound />} />
        </Routes>
        </Suspense>
      </main>
      {asking ? <AssistantPanel onClose={closeAsk} /> : null}
    </div>
  );
}
