import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import type { UseQueryResult } from "@tanstack/react-query";
import { formatCents } from "../format";

export function PageHeader({ title, subtitle }: { title: string; subtitle?: ReactNode }) {
  return (
    <header>
      <h1>{title}</h1>
      {subtitle ? <p className="sub">{subtitle}</p> : null}
    </header>
  );
}

export function Metric({ label, value, hint }: { label: string; value: ReactNode; hint?: ReactNode }) {
  return (
    <div className="card metric">
      <div className="label">{label}</div>
      <div className="value">{value}</div>
      {hint ? <div className="hint">{hint}</div> : null}
    </div>
  );
}

export function Money({ cents, signed = false }: { cents: number | null | undefined; signed?: boolean }) {
  const cls = signed && cents ? (cents < 0 ? "neg" : "pos") : undefined;
  return <span className={cls}>{formatCents(cents)}</span>;
}

export function Alert({ kind = "warn", children }: { kind?: "warn" | "bad" | "good" | "info"; children: ReactNode }) {
  return <div className={`alert ${kind}`} role={kind === "bad" ? "alert" : "status"}>{children}</div>;
}

export function Pill({ kind, children }: { kind?: "good" | "bad" | "warn"; children: ReactNode }) {
  return <span className={`pill ${kind ?? ""}`}>{children}</span>;
}

/** `pace` (0–100) draws a hairline where spending would sit if it kept step with the calendar. */
export function Bar({ pct, tone, label, pace }: { pct: number; tone?: "warn" | "bad"; label?: string; pace?: number }) {
  const w = Math.max(0, Math.min(100, pct));
  return (
    <div className={`bar ${tone ?? ""}`} role="progressbar" aria-label={label} aria-valuenow={Math.round(w)} aria-valuemin={0} aria-valuemax={100}>
      <div className="fill" style={{ width: `${w}%` }} />
      {pace !== undefined ? <span className="pace" style={{ left: `${Math.max(0, Math.min(100, pace))}%` }} title="Where you'd be at an even pace" /> : null}
    </div>
  );
}

export function Loading() {
  return (
    <div className="stack" aria-busy="true" aria-label="Loading">
      <div className="skeleton" style={{ width: "40%" }} />
      <div className="skeleton" />
      <div className="skeleton" style={{ width: "70%" }} />
    </div>
  );
}

export function ErrorBox({ error, retry }: { error: unknown; retry?: () => void }) {
  const msg = error instanceof Error ? error.message : "Something went wrong.";
  return (
    <Alert kind="bad">
      {msg} {retry ? <button className="secondary" onClick={retry}>Retry</button> : null}
    </Alert>
  );
}

/** Renders loading / error / data for a query, so pages only describe the happy path. */
export function Async<T>({ q, children }: { q: UseQueryResult<T>; children: (data: T) => ReactNode }) {
  if (q.isPending) return <Loading />;
  if (q.isError) return <ErrorBox error={q.error} retry={() => void q.refetch()} />;
  return <>{children(q.data)}</>;
}

export function Table({ children }: { children: ReactNode }) {
  return <div className="table-wrap"><table>{children}</table></div>;
}

export function NotFound() {
  return <p>Page not found. <Link to="/overview">Back to the overview</Link></p>;
}
