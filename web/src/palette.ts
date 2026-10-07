// Categorical colours for charts: muted jewel and earth tones that sit quietly on parchment and still read on the dark forest theme.
export const CATEGORY_COLORS: Record<string, string> = {
  housing: "#3e6a8a", food_and_drink: "#c47a35", transportation: "#5e8c61", shopping: "#8e5a86",
  subscriptions_and_software: "#4f9a92", health_and_wellness: "#b4574a", travel: "#c9a43e", entertainment: "#c97f92",
  education: "#8a6a4a", gifts_and_giving: "#7c8fb8", financial: "#6f7f86", cash_and_p2p: "#9a4a62", other: "#8fa867",
  "(unattributed)": "#a8a196",
};
export const CLASS_COLORS: Record<string, string> = {
  cash: "#4f9a92", investment: "#3e6a8a", retirement: "#8e5a86", hsa: "#c9a43e", credit: "#b4574a", total: "#7a7266",
};
/** Two-series and status colours: income/settled reads green, spending reads terracotta. */
export const SERIES = { income: "#2f8a68", spending: "#c0703f", rule: "#5e8c61", jev: "#3e6a8a", ananth: "#c9a43e", assistant: "#8e5a86" };

export function categoryColor(name: string): string {
  const known = CATEGORY_COLORS[name];
  if (known) return known;
  let h = 0;
  for (const c of name) h = (h * 31 + c.charCodeAt(0)) % 360;
  return `hsl(${h} 32% 50%)`;
}

/** Shared Recharts styling so every chart is drawn with the same hand. */
const tick = { fill: "var(--muted)", fontSize: 12, fontFamily: "var(--sans)" };
export const CHART = {
  grid: { stroke: "var(--line)", strokeDasharray: "2 4", vertical: false },
  axis: { stroke: "var(--line)", tick, tickLine: false, axisLine: { stroke: "var(--rule)" } },
  yAxis: { stroke: "var(--line)", tick, tickLine: false, axisLine: false, width: 72 },
  tooltip: {
    contentStyle: { background: "var(--panel)", border: "1px solid var(--rule)", fontFamily: "var(--sans)", fontSize: 13, color: "var(--fg)" },
    labelStyle: { fontFamily: "var(--sans)", fontSize: 13, fontWeight: 600, marginBottom: 4 },
    cursor: { fill: "var(--accent)", fillOpacity: 0.06 },
  },
  legend: { wrapperStyle: { fontSize: 12.5, fontFamily: "var(--sans)", paddingTop: 8 }, iconType: "circle" as const, iconSize: 8 },
};
export const dollars = (v: number) => `$${v.toLocaleString()}`;
