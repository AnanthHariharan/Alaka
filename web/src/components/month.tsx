import { useSearchParams } from "react-router-dom";
import { currentMonth, monthLabel, shiftMonth } from "../format";

/** The month a page shows, kept in the address (?month=YYYY-MM) so it survives reloads and tab switches. */
export function useMonth(): [string, (m: string) => void] {
  const [params, setParams] = useSearchParams();
  const now = currentMonth();
  const raw = params.get("month");
  const month = raw && /^\d{4}-\d{2}$/.test(raw) && raw <= now ? raw : now;
  const set = (m: string) => setParams((p) => { const n = new URLSearchParams(p); if (m === now) n.delete("month"); else n.set("month", m); return n; }, { replace: true });
  return [month, set];
}

export function MonthSwitcher({ month, onChange, earliest }: { month: string; onChange: (m: string) => void; earliest?: string }) {
  const now = currentMonth();
  const min = earliest ?? shiftMonth(now, -24);
  return (
    <div className="month" role="group" aria-label="Month">
      <button type="button" aria-label="Previous month" disabled={month <= min} onClick={() => onChange(shiftMonth(month, -1))}>
        <svg className="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M15 18l-6-6 6-6" /></svg>
      </button>
      <span aria-live="polite">{monthLabel(month)}</span>
      <button type="button" aria-label="Next month" disabled={month >= now} onClick={() => onChange(shiftMonth(month, 1))}>
        <svg className="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 18l6-6-6-6" /></svg>
      </button>
    </div>
  );
}
