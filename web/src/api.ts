// Same-origin JSON client. Sends the sign-in pass as a bearer token once real sign-in is on (see session.ts); the browser
// also attaches the Vercel Authentication cookie and an Origin header automatically.
import { sessionRejected, sessionToken } from "./session";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
    this.name = "ApiError";
  }
}

type Params = Record<string, string | number | boolean | undefined | null | Array<string | number>>;

export function buildQuery(params?: Params): string {
  if (!params) return "";
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "") continue;
    if (Array.isArray(v)) v.forEach((x) => q.append(k, String(x)));
    else q.append(k, String(v));
  }
  const s = q.toString();
  return s ? `?${s}` : "";
}

function friendly(status: number, detail: string | undefined): string {
  if (status === 429) return "Too many requests. Wait a minute and try again.";
  if (status === 401) return "You have been signed out. Please sign in again.";
  if (status === 403 && detail === "not_invited") return "This Google account isn't on the invitation list.";
  if (status === 403) return detail ?? "That request was blocked.";
  if (status === 409) return detail ?? "That conflicts with something already in progress.";
  if (status >= 500) return "The server hit a problem. Try again shortly.";
  return detail ?? `Request failed (${status}).`;
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let res: Response;
  const token = await sessionToken();
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["content-type"] = "application/json";
  if (token) headers.authorization = `Bearer ${token}`;
  try {
    res = await fetch(path, {
      method,
      credentials: "same-origin",
      headers: Object.keys(headers).length ? headers : undefined,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Could not reach the server. Check your connection.");
  }
  let data: unknown = null;
  try {
    data = await res.json();
  } catch {
    /* empty or non-JSON body */
  }
  if (!res.ok) {
    const detail = typeof (data as { detail?: unknown } | null)?.detail === "string" ? (data as { detail: string }).detail : undefined;
    if (token && res.status === 401) sessionRejected("session_expired");
    if (token && res.status === 403 && detail === "not_invited") sessionRejected("not_invited");
    throw new ApiError(res.status, friendly(res.status, detail));
  }
  return data as T;
}

export const api = {
  get: <T>(path: string, params?: Params) => request<T>("GET", path + buildQuery(params)),
  post: <T>(path: string, body?: unknown) => request<T>("POST", path, body ?? {}),
  put: <T>(path: string, body?: unknown) => request<T>("PUT", path, body ?? {}),
};
