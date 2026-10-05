// Categorical colours for charts. Mid-luminance so they read on both the light and dark backgrounds.
export const CATEGORY_COLORS: Record<string, string> = {
  housing: "#4e79a7", food_and_drink: "#f28e2b", transportation: "#59a14f", shopping: "#b07aa1",
  subscriptions_and_software: "#76b7b2", health_and_wellness: "#e15759", travel: "#edc948", entertainment: "#ff9da7",
  education: "#9c755f", gifts_and_giving: "#7fa7d9", financial: "#bab0ac", cash_and_p2p: "#d37295", other: "#8cd17d",
  "(unattributed)": "#8a8a8a",
};
export const CLASS_COLORS: Record<string, string> = {
  cash: "#4e79a7", investment: "#59a14f", retirement: "#b07aa1", hsa: "#edc948", credit: "#e15759", total: "#9aa0a6",
};

export function categoryColor(name: string): string {
  const known = CATEGORY_COLORS[name];
  if (known) return known;
  let h = 0;
  for (const c of name) h = (h * 31 + c.charCodeAt(0)) % 360;
  return `hsl(${h} 45% 55%)`;
}
