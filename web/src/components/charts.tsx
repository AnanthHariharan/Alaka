import { useSyncExternalStore } from "react";
import { formatWhole, monthShort } from "../format";

/** True on phone-width screens. Charts are drawn narrower there instead of being scaled down, so labels stay readable. */
export function useNarrow(query = "(max-width: 820px)"): boolean {
  return useSyncExternalStore(
    (cb) => { const m = window.matchMedia?.(query); m?.addEventListener("change", cb); return () => m?.removeEventListener("change", cb); },
    () => window.matchMedia?.(query).matches ?? false,
    () => false,
  );
}

export interface MonthBar { month: string; cents: number; partial?: boolean }

/** One bar per month, the selected month in full colour and the rest faded. With `signed`, bars grow up or down from a
 *  zero line (positive emerald, negative vermilion) and labels carry a sign. Drawn as plain SVG so it themes with CSS. */
export function MonthBars({ data, active, signed = false, label }: { data: MonthBar[]; active: string; signed?: boolean; label: string }) {
  const narrow = useNarrow();
  if (!data.length) return null;
  const W = narrow ? 360 : 640, H = signed ? 200 : 170, bottom = 24, top = 22, gap = narrow ? 8 : 18;
  const bw = (W - gap * (data.length - 1)) / data.length;
  const peak = Math.max(1, ...data.map((d) => Math.abs(d.cents)));
  const span = H - top - bottom - (signed ? 18 : 0);
  const zero = signed ? top + span * (Math.max(0, ...data.map((d) => d.cents)) / (Math.max(0, ...data.map((d) => d.cents)) + Math.max(0, ...data.map((d) => -d.cents)) || 1)) : H - bottom;
  const scale = signed ? span / (Math.max(0, ...data.map((d) => d.cents)) + Math.max(0, ...data.map((d) => -d.cents)) || 1) : span / peak;
  const text = (c: number) => (signed ? (c > 0 ? "+" : c < 0 ? "−" : "") : "") + formatWhole(Math.abs(c));
  return (
    <svg className="chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${label}: ${data.map((d) => `${monthShort(d.month)} ${text(d.cents)}`).join(", ")}`}>
      {signed ? <line x1={0} x2={W} y1={zero} y2={zero} className="zero" /> : null}
      {data.map((d, k) => {
        const h = Math.max(2, Math.abs(d.cents) * scale);
        const x = k * (bw + gap);
        const y = d.cents >= 0 ? zero - h : zero;
        const on = d.month === active;
        return (
          <g key={d.month} className={`${d.cents < 0 ? "neg" : "pos"} ${on ? "on" : ""} ${d.partial ? "partial" : ""}`}>
            <rect x={x} y={y} width={bw} height={h} rx={3} />
            <text x={x + bw / 2} y={d.cents >= 0 ? y - 6 : y + h + 15} textAnchor="middle" className="val amt">{text(d.cents)}</text>
            <text x={x + bw / 2} y={H - 6} textAnchor="middle">{monthShort(d.month)}{d.partial && !narrow ? " so far" : ""}</text>
          </g>
        );
      })}
    </svg>
  );
}
