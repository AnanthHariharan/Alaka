// Money is integer cents everywhere. These helpers never touch floating point for amounts.

export function formatCents(cents: number | null | undefined): string {
  if (cents === null || cents === undefined) return "–";
  const sign = cents < 0 ? "-" : "";
  const abs = Math.abs(Math.trunc(cents));
  const dollars = Math.floor(abs / 100).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${sign}$${dollars}.${String(abs % 100).padStart(2, "0")}`;
}

/** "1,234.5" / "$12" / "0.07" -> cents, or null if it is not a valid non-negative dollar amount. String parsing only. */
export function parseDollars(input: string): number | null {
  const m = /^\$?\s*(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?$/.exec(input.trim());
  if (!m) return null;
  const dollars = Number((m[1] ?? "").replace(/,/g, ""));
  const cents = Number((m[2] ?? "").padEnd(2, "0"));
  const total = dollars * 100 + cents;
  return Number.isSafeInteger(total) ? total : null;
}

/** For editing: 150000 -> "1500.00". */
export function centsToInput(cents: number): string {
  return formatCents(cents).replace(/[$,]/g, "");
}

export function formatPct(p: number | null | undefined, digits = 0): string {
  return p === null || p === undefined ? "–" : `${p.toFixed(digits)}%`;
}

export function formatConf(x: number | null | undefined): string {
  return x === null || x === undefined ? "" : x.toFixed(2);
}

export function titleCase(s: string): string {
  return s.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
}

export function formatDateTime(iso: string | null | undefined): string {
  return iso ? iso.slice(0, 16).replace("T", " ") : "–";
}

export function currentMonth(d = new Date()): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

/** The last `n` months ending at `from`, newest first, as YYYY-MM. */
export function recentMonths(n: number, from = new Date()): string[] {
  const out: string[] = [];
  for (let i = 0; i < n; i++) out.push(currentMonth(new Date(from.getFullYear(), from.getMonth() - i, 1)));
  return out;
}

// ---------- people-friendly formats (display only) ----------

/** Whole dollars for headline figures: 104049 -> "$1,040". Exact cents stay available via formatCents. */
export function formatWhole(cents: number | null | undefined): string {
  if (cents === null || cents === undefined) return "–";
  const sign = cents < 0 ? "-" : "";
  const dollars = Math.round(Math.abs(cents) / 100).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${sign}$${dollars}`;
}

/** Short figures for summaries: 17679382 -> "$176.8k", 312000000 -> "$3.1M". Under $10,000 stays whole dollars. */
export function formatCompact(cents: number | null | undefined): string {
  if (cents === null || cents === undefined) return "–";
  const abs = Math.abs(cents) / 100;
  if (abs < 10_000) return formatWhole(cents);
  const sign = cents < 0 ? "-" : "";
  const [n, unit] = abs >= 1_000_000 ? [abs / 1_000_000, "M"] : [abs / 1_000, "k"];
  return `${sign}$${n.toFixed(1).replace(/\.0$/, "")}${unit}`;
}

/** "2026-10-03" -> a local Date (no UTC shift). */
export function parseDay(iso: string): Date {
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  return new Date(y as number, (m as number) - 1, d as number);
}

/** "2026-10-03" -> "Oct 3". */
export function formatDay(iso: string | null | undefined): string {
  return iso ? parseDay(iso).toLocaleDateString("en-US", { month: "short", day: "numeric" }) : "–";
}

/** "2026-10-03" -> "Saturday, Oct 3". */
export function formatWeekday(iso: string | null | undefined): string {
  return iso ? parseDay(iso).toLocaleDateString("en-US", { weekday: "long", month: "short", day: "numeric" }) : "–";
}

/** Server timestamps are naive UTC. -> "just now", "12 minutes ago", "2 hours ago", "yesterday", "3 days ago". */
export function timeAgo(iso: string | null | undefined, now = new Date()): string {
  if (!iso) return "never";
  const t = Date.parse(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}Z`);
  if (Number.isNaN(t)) return "–";
  const mins = Math.max(0, Math.round((now.getTime() - t) / 60_000));
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} minute${mins === 1 ? "" : "s"} ago`;
  const hours = Math.round(mins / 60);
  if (hours < 24) return `${hours} hour${hours === 1 ? "" : "s"} ago`;
  const days = Math.round(hours / 24);
  return days === 1 ? "yesterday" : `${days} days ago`;
}

/** Whole days between two YYYY-MM-DD dates (b - a). */
export function daysBetween(a: string, b: string): number {
  return Math.round((parseDay(b).getTime() - parseDay(a).getTime()) / 86_400_000);
}

/** Category and flow-type keys in plain words. */
const LABELS: Record<string, string> = {
  food_and_drink: "Food and drink", subscriptions_and_software: "Subscriptions", health_and_wellness: "Health",
  gifts_and_giving: "Gifts and giving", cash_and_p2p: "Cash and payments to people", other: "Other",
  internal_transfer: "Moving my own money", credit_card_payment: "Card payment", investment_activity: "Investing",
  reimbursement: "Paid back to me", refund: "Refund", income: "Income", spending: "Spending",
};
export function label(key: string | null | undefined): string {
  return key ? LABELS[key] ?? titleCase(key) : "–";
}

// ---------- months (YYYY-MM) ----------

/** "2026-10" + n months -> "2026-12". */
export function shiftMonth(month: string, n: number): string {
  const [y, m] = month.split("-").map(Number);
  return currentMonth(new Date(y as number, (m as number) - 1 + n, 1));
}

/** Last day of a month as YYYY-MM-DD. */
export function monthEnd(month: string): string {
  const [y, m] = month.split("-").map(Number);
  return `${month}-${String(new Date(y as number, m as number, 0).getDate()).padStart(2, "0")}`;
}

/** "October so far" for the current month, otherwise "September 2026". */
export function monthLabel(month: string, now = new Date()): string {
  const [y, m] = month.split("-").map(Number);
  const name = new Date(y as number, (m as number) - 1, 1).toLocaleDateString("en-US", { month: "long" });
  return month === currentMonth(now) ? `${name} so far` : `${name} ${y}`;
}

/** "2026-10" -> "Oct". */
export function monthShort(month: string): string {
  const [y, m] = month.split("-").map(Number);
  return new Date(y as number, (m as number) - 1, 1).toLocaleDateString("en-US", { month: "short" });
}

/** Today as YYYY-MM-DD in local time. */
export function todayIso(now = new Date()): string {
  return `${currentMonth(now)}-${String(now.getDate()).padStart(2, "0")}`;
}

/** A server timestamp -> "Oct 3, 2026" (naive timestamps are UTC, as in timeAgo). */
export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "–";
  const t = Date.parse(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}Z`);
  return Number.isNaN(t) ? "–" : new Date(t).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });
}
