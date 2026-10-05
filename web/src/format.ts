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
