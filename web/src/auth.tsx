import type { SupabaseClient } from "@supabase/supabase-js";
import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { registerSession, type SessionProblem } from "./session";
import { SUPABASE_KEY, SUPABASE_URL } from "./supabase-config";

export interface AuthUser { name: string; email: string; isAdmin: boolean }
/** Why the visitor is looking at the sign-in page instead of the app. null when nothing went wrong. */
export type AuthProblem = "not_invited" | "failed" | "session_expired" | null;

interface AuthActions {
  /** Starts Google sign-in. `chooseAccount` asks Google to show the account picker instead of reusing the last account. */
  signIn: (options?: { chooseAccount?: boolean }) => Promise<void>;
  signOut: () => Promise<void>;
  problem: AuthProblem;
}
export type Auth = AuthActions & (
  | { status: "loading" }
  | { status: "signedOut" }
  | { status: "signedIn"; user: AuthUser }
);

const AuthContext = createContext<Auth | null>(null);

export function useAuth(): Auth {
  const auth = useContext(AuthContext);
  if (!auth) throw new Error("useAuth must be used inside <AuthProvider>");
  return auth;
}

// The mock is an ordinary person unless VITE_AUTH_MOCK_ADMIN=1 (so tests and the dev server can see the owner-only pages).
const mockUser = (): AuthUser => ({ name: "Demo User", email: "demo@example.com", isAdmin: import.meta.env.VITE_AUTH_MOCK_ADMIN === "1" });

/**
 * Real Google sign-in through Supabase only when the build says so (VITE_AUTH=supabase). Otherwise the mock below, which
 * is signed in and makes no network calls: production keeps behaving as it did until the owner flips the flag.
 */
export const realAuthOn = () => import.meta.env.VITE_AUTH === "supabase";

export function AuthProvider({ children }: { children: ReactNode }) {
  return realAuthOn() ? <SupabaseAuthProvider>{children}</SupabaseAuthProvider> : <MockAuthProvider>{children}</MockAuthProvider>;
}

/** Mock implementation: no network. Signed in unless VITE_AUTH_MOCK=signedout. */
function MockAuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(import.meta.env.VITE_AUTH_MOCK === "signedout" ? null : mockUser());
  const signIn = useCallback(async () => { setUser(mockUser()); }, []);
  const signOut = useCallback(async () => { setUser(null); }, []);
  const value = useMemo<Auth>(
    () => (user ? { status: "signedIn", user, problem: null, signIn, signOut } : { status: "signedOut", problem: null, signIn, signOut }),
    [user, signIn, signOut],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

type Me = { ok: true; user: AuthUser } | { ok: false; status: number; detail?: string };

/** Asks the backend who this pass belongs to. Uses plain fetch (not api.ts) so a rejection here never loops back into sign-out. */
async function fetchMe(token: string): Promise<Me> {
  try {
    const res = await fetch("/api/me", { headers: { authorization: `Bearer ${token}` }, credentials: "same-origin" });
    const body = (await res.json().catch(() => null)) as { name?: string; email?: string; is_admin?: boolean; detail?: unknown } | null;
    if (res.ok && body && typeof body.email === "string") return { ok: true, user: { name: body.name || body.email, email: body.email, isAdmin: body.is_admin === true } };
    return { ok: false, status: res.status, detail: typeof body?.detail === "string" ? body.detail : undefined };
  } catch {
    return { ok: false, status: 0 };
  }
}

/** Google or Supabase can send the visitor back with an error, or leave a code in the address. Neither may stay in the URL. */
function tidyAddress(): boolean {
  const q = new URLSearchParams(window.location.search);
  const h = new URLSearchParams(window.location.hash.replace(/^#/, ""));
  const failed = q.has("error") || q.has("error_description") || h.has("error") || h.has("error_description");
  if (failed || q.has("code") || h.has("access_token") || h.has("refresh_token")) {
    window.history.replaceState(window.history.state, "", window.location.pathname);
  }
  return failed;
}

type State = { status: "loading" } | { status: "signedOut" } | { status: "signedIn"; user: AuthUser };

function SupabaseAuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [state, setState] = useState<State>({ status: "loading" });
  const [problem, setProblem] = useState<AuthProblem>(null);
  const client = useRef<SupabaseClient | null>(null);
  const ready = useRef<Promise<SupabaseClient> | null>(null);
  const current = useRef<string | null>(null); // access token of the session already checked with the backend

  const fail = useCallback((p: AuthProblem, signOutOf?: SupabaseClient) => {
    current.current = null;
    queryClient.clear(); // nothing from a previous person may linger in the cache
    setProblem(p);
    setState({ status: "signedOut" });
    // Local scope: just forget the pass here. The next click can then pick another Google account.
    if (signOutOf) void signOutOf.auth.signOut({ scope: "local" });
  }, [queryClient]);

  // A session exists: find out whether the backend knows this person.
  const check = useCallback(async (sb: SupabaseClient, token: string) => {
    let me = await fetchMe(token);
    if (!me.ok && me.status === 401) {
      // One refresh, then one more try, before calling it expired.
      const { data } = await sb.auth.refreshSession();
      token = data.session?.access_token ?? "";
      me = token ? await fetchMe(token) : me;
    }
    if (me.ok) { current.current = token; setProblem(null); setState({ status: "signedIn", user: me.user }); return; }
    if (me.status === 403 && me.detail === "not_invited") return fail("not_invited", sb);
    if (me.status === 401) return fail("session_expired", sb);
    fail("failed", sb);
  }, [fail]);

  useEffect(() => {
    let live = true;
    let unsubscribe: (() => void) | undefined;
    const setup = (async () => {
      const { createClient } = await import("@supabase/supabase-js");
      const sb = createClient(SUPABASE_URL, SUPABASE_KEY, { auth: { persistSession: true, autoRefreshToken: true, detectSessionInUrl: true, flowType: "pkce" } });
      client.current = sb;
      return sb;
    })();
    ready.current = setup;
    setup.then((sb) => {
      if (!live) return;
      const returnedWithError = tidyAddress();
      registerSession({
        token: async () => (await sb.auth.getSession()).data.session?.access_token ?? null,
        rejected: (p: SessionProblem) => fail(p, sb),
      });
      const { data } = sb.auth.onAuthStateChange((event, session) => {
        // Never call back into supabase from inside this handler (it deadlocks); hop out first.
        setTimeout(() => {
          if (!live) return;
          if (event === "SIGNED_OUT") { current.current = null; setState({ status: "signedOut" }); return; }
          if (!session) {
            if (event === "INITIAL_SESSION") { if (returnedWithError) setProblem("failed"); setState({ status: "signedOut" }); }
            return;
          }
          if (event === "TOKEN_REFRESHED") return; // the same person; api.ts reads the fresh token on each call
          tidyAddress();
          if (session.access_token !== current.current) void check(sb, session.access_token);
        }, 0);
      });
      unsubscribe = () => data.subscription.unsubscribe();
    }).catch(() => { if (live) fail("failed"); });
    return () => { live = false; unsubscribe?.(); registerSession(null); };
  }, [check, fail]);

  const signIn = useCallback(async (options?: { chooseAccount?: boolean }) => {
    setProblem(null);
    try {
      const sb = await ready.current!;
      const { error } = await sb.auth.signInWithOAuth({
        provider: "google",
        options: { redirectTo: window.location.origin, queryParams: options?.chooseAccount ? { prompt: "select_account" } : undefined },
      });
      if (error) setProblem("failed");
    } catch {
      setProblem("failed");
    }
  }, []);

  const signOut = useCallback(async () => {
    const sb = client.current;
    current.current = null;
    queryClient.clear();
    setProblem(null);
    setState({ status: "signedOut" });
    if (sb) await sb.auth.signOut();
  }, [queryClient]);

  const value = useMemo<Auth>(() => ({ ...state, problem, signIn, signOut }) as Auth, [state, problem, signIn, signOut]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

/** Where signed-in people land by default. */
export const HOME_IN_APP = "/overview";

// Google always returns people to the site root (the redirect URL Supabase allows). So when sign-in starts, the page
// to open afterwards is noted for this tab, and the root forwards there once the sign-in has settled.
const DEST_KEY = "alaka.afterSignIn";
const DEST_TTL_MS = 15 * 60 * 1000;
const safePath = (p: unknown): p is string => typeof p === "string" && p.startsWith("/") && !p.startsWith("//");

export function rememberDestination(path: string | undefined) {
  try { sessionStorage.setItem(DEST_KEY, JSON.stringify({ path: safePath(path) ? path : HOME_IN_APP, at: Date.now() })); } catch { /* storage blocked: the root just shows home */ }
}
/** The noted page, if a sign-in started in this tab recently. `take` also forgets it. */
export function pendingDestination(take = false): string | null {
  try {
    const raw = sessionStorage.getItem(DEST_KEY);
    if (take) sessionStorage.removeItem(DEST_KEY);
    const d = raw ? (JSON.parse(raw) as { path?: unknown; at?: unknown }) : null;
    return d && safePath(d.path) && typeof d.at === "number" && Date.now() - d.at < DEST_TTL_MS ? d.path : null;
  } catch { return null; }
}

/** For tests and the real provider's own tests: supply a fixed auth value. */
export function AuthStub({ value, children }: { value: Auth; children: ReactNode }) {
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
