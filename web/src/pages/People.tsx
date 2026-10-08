import { useQuery } from "@tanstack/react-query";
import { useSearchParams, Link } from "react-router-dom";
import { api, ApiError } from "../api";
import { useAuth } from "../auth";
import { formatDate, timeAgo } from "../format";
import { Loading, NotFound, PageHeader } from "../components/ui";

// Exactly what GET /api/admin/users returns, and nothing more: no balances, no bank names.
export interface Person {
  id: number; name: string; email: string; joined: string; is_admin: boolean; is_you: boolean;
  banks: number; needs_attention: number; last_synced_at: string | null;
}

/** Dev builds only: /settings/people?preview=people|empty|forbidden|error shows each state without a server. */
const PREVIEW: Record<string, Person[]> = {
  people: [
    { id: 1, name: "Ananth", email: "ananth@example.com", joined: "2026-03-02T10:00:00", is_admin: true, is_you: true, banks: 5, needs_attention: 0, last_synced_at: new Date(Date.now() - 3 * 3600_000).toISOString() },
    { id: 2, name: "Meena", email: "meena@example.com", joined: "2026-10-05T18:20:00", is_admin: false, is_you: false, banks: 2, needs_attention: 1, last_synced_at: new Date(Date.now() - 2 * 86400_000).toISOString() },
    { id: 3, name: "Ravi", email: "ravi.with.a.rather.long.address@example.com", joined: "2026-10-06T09:00:00", is_admin: false, is_you: false, banks: 0, needs_attention: 0, last_synced_at: null },
  ],
  empty: [],
};
function previewFetch(kind: string | null): (() => Promise<Person[]>) | null {
  if (!import.meta.env.DEV || !kind) return null;
  if (kind === "forbidden") return async () => { throw new ApiError(403, "admin_only"); };
  if (kind === "error") return async () => { throw new ApiError(500, "The server hit a problem. Try again shortly."); };
  const rows = PREVIEW[kind];
  return rows ? async () => rows : null;
}

/** The owner first, then in the order people joined. */
export const inOrder = (rows: Person[]) =>
  [...rows].sort((a, b) => Number(b.is_admin) - Number(a.is_admin) || Date.parse(a.joined) - Date.parse(b.joined));

function Table({ rows }: { rows: Person[] }) {
  return (
    <div className="table-wrap">
      <table className="people">
        <thead>
          <tr><th scope="col">Name</th><th scope="col">Email</th><th scope="col">Joined</th><th scope="col" className="num">Banks linked</th><th scope="col">Connections</th><th scope="col">Last synced</th></tr>
        </thead>
        <tbody>
          {inOrder(rows).map((p) => (
            <tr key={p.id}>
              <th scope="row" data-label="Name">
                {p.name}
                {p.is_you || p.is_admin ? <span className="note"> ({[p.is_you ? "you" : null, p.is_admin ? "owner" : null].filter(Boolean).join(", ")})</span> : null}
              </th>
              <td data-label="Email" className="wrap">{p.email}</td>
              <td data-label="Joined">{formatDate(p.joined)}</td>
              <td data-label="Banks linked" className="num">{p.banks}</td>
              <td data-label="Connections" className="attention">{p.needs_attention > 0 ? `${p.needs_attention} ${p.needs_attention === 1 ? "needs" : "need"} a look` : null}</td>
              <td data-label="Last synced">{timeAgo(p.last_synced_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Body() {
  const [search] = useSearchParams();
  const preview = previewFetch(search.get("preview"));
  const q = useQuery({ queryKey: ["admin-users", preview ? search.get("preview") : null], queryFn: preview ?? (() => api.get<Person[]>("/api/admin/users")), retry: false });
  if (q.isPending) return <Loading />;
  if (q.isError) {
    const forbidden = q.error instanceof ApiError && q.error.status === 403;
    return <p className="alert warn" role={forbidden ? "status" : "alert"}>{forbidden ? "Only the owner can see this page." : "The list of people could not be loaded. Try again shortly."}{forbidden ? null : <> <button className="secondary" onClick={() => void q.refetch()}>Retry</button></>}</p>;
  }
  const n = q.data.length;
  return (
    <>
      <p className="people-count">{n === 0 ? "No one yet." : `${n} ${n === 1 ? "person" : "people"}`}</p>
      {n > 0 ? <Table rows={q.data} /> : null}
    </>
  );
}

export default function People() {
  const auth = useAuth();
  // The server's 403 is the real lock; this only keeps the page from existing for people who have no business here.
  if (auth.status !== "signedIn" || !auth.user.isAdmin) return <NotFound />;
  return (
    <>
      <div className="page-top"><Link to="/settings" className="eyebrow">Settings</Link></div>
      <PageHeader title="People" subtitle="Who has an account here and whether their bank connections look healthy. It never shows anyone's money." />
      <Body />
    </>
  );
}
