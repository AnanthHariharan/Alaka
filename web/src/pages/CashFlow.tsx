import { NavLink, Route, Routes, useLocation } from "react-router-dom";
import { MonthSwitcher, useMonth } from "../components/month";
import { PrivacyToggle } from "../components/privacy";
import { PageHeader } from "../components/ui";
import Budgets from "./cashflow/Budgets";
import InOut from "./cashflow/InOut";
import Recurring from "./cashflow/Recurring";
import Spending from "./cashflow/Spending";

// One month, seen four ways. The month lives in the address, so switching tabs keeps it.
const TABS = [
  { path: "/cash-flow", label: "Spending" },
  { path: "/cash-flow/budgets", label: "Budgets" },
  { path: "/cash-flow/in-and-out", label: "In and out" },
  { path: "/cash-flow/recurring", label: "Recurring" },
];

export default function CashFlow() {
  const [month, setMonth] = useMonth();
  const { pathname, search } = useLocation();
  const recurring = pathname.startsWith("/cash-flow/recurring");
  return (
    <>
      <div className="page-top">
        <span className="eyebrow">Cash flow</span>
        <div className="tools">
          {recurring ? null : <MonthSwitcher month={month} onChange={setMonth} />}
          <PrivacyToggle />
        </div>
      </div>
      <PageHeader title="Cash flow" />
      <nav className="subnav" aria-label="Cash flow views">
        {TABS.map((t) => <NavLink key={t.path} to={{ pathname: t.path, search }} end>{t.label}</NavLink>)}
      </nav>
      <Routes>
        <Route index element={<Spending month={month} />} />
        <Route path="budgets" element={<Budgets month={month} />} />
        <Route path="in-and-out" element={<InOut month={month} />} />
        <Route path="recurring" element={<Recurring />} />
      </Routes>
    </>
  );
}
