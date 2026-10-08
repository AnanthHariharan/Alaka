import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "./api";
import { AuthProvider, useAuth } from "./auth";
import Settings from "./pages/Accuracy";

// A stand-in for the Supabase client: tests drive the auth-state callback and read what was asked of it.
type Cb = (event: string, session: { access_token: string } | null) => void;
const sb = vi.hoisted(() => {
  const o = {
    cb: null as null | ((event: string, session: { access_token: string } | null) => void),
    getSession: vi.fn(async () => ({ data: { session: { access_token: "tok-1" } as { access_token: string } | null } })),
    refreshSession: vi.fn(async () => ({ data: { session: { access_token: "tok-2" } as { access_token: string } | null } })),
    signOut: vi.fn(async () => ({})),
    signInWithOAuth: vi.fn(async () => ({ error: null as null | Error })),
    opts: undefined as unknown,
  };
  return o;
});
vi.mock("@supabase/supabase-js", () => ({
  createClient: (_url: string, _key: string, opts: unknown) => {
    sb.opts = opts;
    return { auth: {
      onAuthStateChange: (cb: Cb) => { sb.cb = cb; return { data: { subscription: { unsubscribe: vi.fn() } } }; },
      getSession: sb.getSession, refreshSession: sb.refreshSession, signOut: sb.signOut, signInWithOAuth: sb.signInWithOAuth,
    } };
  },
}));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });
const ASHA = { id: 1, email: "asha@example.com", name: "Asha" };

function Probe() {
  const a = useAuth();
  return (
    <div>
      <p data-testid="s">{a.status}{a.status === "signedIn" ? `:${a.user.email}` : ""}|{a.problem ?? "none"}</p>
      <button onClick={() => void a.signIn({ chooseAccount: true })}>in</button>
      <button onClick={() => void a.signOut()}>out</button>
    </div>
  );
}
function mount(ui = <Probe />) {
  const client = new QueryClient();
  client.setQueryData(["from-before"], 1);
  render(<QueryClientProvider client={client}><MemoryRouter><AuthProvider>{ui}</AuthProvider></MemoryRouter></QueryClientProvider>);
  return client;
}
const state = () => screen.getByTestId("s").textContent;
const session = (t: string) => sb.cb!("INITIAL_SESSION", { access_token: t });
const started = () => waitFor(() => expect(sb.cb).not.toBeNull());

beforeEach(() => { vi.stubEnv("VITE_AUTH", "supabase"); sb.cb = null; vi.clearAllMocks(); });
afterEach(() => { vi.unstubAllEnvs(); vi.unstubAllGlobals(); });

describe("real sign-in (VITE_AUTH=supabase)", () => {
  it("configures the client to keep the session, refresh it and read the return from Google", async () => {
    vi.stubGlobal("fetch", vi.fn());
    mount(); await started();
    expect(sb.opts).toMatchObject({ auth: { persistSession: true, autoRefreshToken: true, detectSessionInUrl: true } });
  });

  it("no session: signed out, no problem", async () => {
    vi.stubGlobal("fetch", vi.fn());
    mount(); await started();
    expect(state()).toBe("loading|none");
    sb.cb!("INITIAL_SESSION", null);
    await waitFor(() => expect(state()).toBe("signedOut|none"));
  });

  it("a session the backend knows: signed in, and /api/me got the bearer token", async () => {
    const f = vi.fn(async (_url: string, _init?: RequestInit) => json(200, ASHA)); vi.stubGlobal("fetch", f);
    mount(); await started(); session("tok-1");
    await waitFor(() => expect(state()).toBe("signedIn:asha@example.com|none"));
    expect(f).toHaveBeenCalledWith("/api/me", expect.objectContaining({ headers: { authorization: "Bearer tok-1" } }));
  });

  it("not_invited: says so, and signs out of Supabase so the next click can pick another account", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(403, { detail: "not_invited" })));
    const qc = mount(); await started(); session("tok-1");
    await waitFor(() => expect(state()).toBe("signedOut|not_invited"));
    expect(sb.signOut).toHaveBeenCalledWith({ scope: "local" });
    expect(qc.getQueryData(["from-before"])).toBeUndefined(); // cache emptied
  });

  it("401 then a good refresh: tries once more with the new pass and signs in", async () => {
    const f = vi.fn<(u: string, i?: RequestInit) => Promise<Response>>().mockResolvedValueOnce(json(401, { detail: "session_expired" })).mockResolvedValueOnce(json(200, ASHA));
    vi.stubGlobal("fetch", f);
    mount(); await started(); session("old");
    await waitFor(() => expect(state()).toBe("signedIn:asha@example.com|none"));
    expect(sb.refreshSession).toHaveBeenCalledOnce();
    expect(f).toHaveBeenLastCalledWith("/api/me", expect.objectContaining({ headers: { authorization: "Bearer tok-2" } }));
  });

  it("401 and the refresh does not help: session_expired", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(401, { detail: "unauthorized" })));
    sb.refreshSession.mockResolvedValueOnce({ data: { session: null } });
    mount(); await started(); session("old");
    await waitFor(() => expect(state()).toBe("signedOut|session_expired"));
    expect(sb.signOut).toHaveBeenCalled();
  });

  it("any other error: failed", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(500, { detail: "boom" })));
    mount(); await started(); session("tok-1");
    await waitFor(() => expect(state()).toBe("signedOut|failed"));
  });

  it("a network error: failed", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("offline"); }));
    mount(); await started(); session("tok-1");
    await waitFor(() => expect(state()).toBe("signedOut|failed"));
  });

  it("signIn() asks for Google with the app's own address, and the account picker on request", async () => {
    vi.stubGlobal("fetch", vi.fn());
    mount(); await started();
    await userEvent.click(screen.getByText("in"));
    expect(sb.signInWithOAuth).toHaveBeenCalledWith({ provider: "google", options: { redirectTo: window.location.origin, queryParams: { prompt: "select_account" } } });
  });

  it("a failed redirect start shows 'failed'", async () => {
    vi.stubGlobal("fetch", vi.fn());
    sb.signInWithOAuth.mockResolvedValueOnce({ error: new Error("x") });
    mount(); await started();
    await userEvent.click(screen.getByText("in"));
    await waitFor(() => expect(state()).toBe("loading|failed"));
  });

  it("signOut() clears the session and the cached data", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(200, ASHA)));
    const qc = mount(); await started(); session("tok-1");
    await waitFor(() => expect(state()).toContain("signedIn"));
    await userEvent.click(screen.getByText("out"));
    await waitFor(() => expect(state()).toBe("signedOut|none"));
    expect(sb.signOut).toHaveBeenCalled();
    expect(qc.getQueryData(["from-before"])).toBeUndefined();
  });

  it("every API call carries the bearer token; a 401 signs out as session_expired", async () => {
    const f = vi.fn(async (url: string, _init?: RequestInit) => (url === "/api/me" ? json(200, ASHA) : url === "/api/bad" ? json(401, { detail: "unauthorized" }) : json(200, { ok: 1 })));
    vi.stubGlobal("fetch", f);
    mount(); await started(); session("tok-1");
    await waitFor(() => expect(state()).toContain("signedIn"));
    await api.get("/api/a"); await api.post("/api/b", { x: 1 }); await api.put("/api/c", { y: 2 });
    for (const path of ["/api/a", "/api/b", "/api/c"]) {
      const call = f.mock.calls.find((c) => c[0] === path)!;
      expect((call[1] as RequestInit).headers).toMatchObject({ authorization: "Bearer tok-1" });
    }
    await expect(api.get("/api/bad")).rejects.toMatchObject({ status: 401, message: "You have been signed out. Please sign in again." });
    await waitFor(() => expect(state()).toBe("signedOut|session_expired"));
  });

  it("a 403 not_invited from an API call explains itself and signs out", async () => {
    const f = vi.fn(async (url: string, _init?: RequestInit) => (url === "/api/me" ? json(200, ASHA) : json(403, { detail: "not_invited" })));
    vi.stubGlobal("fetch", f);
    mount(); await started(); session("tok-1");
    await waitFor(() => expect(state()).toContain("signedIn"));
    await expect(api.get("/api/x")).rejects.toMatchObject({ status: 403, message: "This Google account isn't on the invitation list." });
    await waitFor(() => expect(state()).toBe("signedOut|not_invited"));
  });

  it("never puts the token in the address bar or the cache keys", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(200, ASHA)));
    window.history.replaceState(null, "", "/?code=abc123");
    const qc = mount(); await started(); session("tok-1");
    await waitFor(() => expect(state()).toContain("signedIn"));
    expect(window.location.href).not.toMatch(/code=|access_token|tok-1/);
    expect(JSON.stringify(qc.getQueryCache().getAll().map((q) => q.queryKey))).not.toContain("tok-1");
  });

  it("an error from Google on return: failed, and the error is scrubbed from the address", async () => {
    vi.stubGlobal("fetch", vi.fn());
    window.history.replaceState(null, "", "/?error=access_denied&error_description=nope");
    mount(); await started();
    sb.cb!("INITIAL_SESSION", null);
    await waitFor(() => expect(state()).toBe("signedOut|failed"));
    expect(window.location.search).toBe("");
  });
});

describe("rollout flag", () => {
  it("off: the mock, signed in, no Supabase and no network", async () => {
    vi.stubEnv("VITE_AUTH", "");
    const f = vi.fn(); vi.stubGlobal("fetch", f);
    mount();
    expect(state()).toBe("signedIn:demo@example.com|none");
    await new Promise((r) => setTimeout(r, 20));
    expect(sb.cb).toBeNull();
    expect(f).not.toHaveBeenCalled();
  });

  it("off: API calls carry no Authorization header", async () => {
    vi.stubEnv("VITE_AUTH", "");
    const f = vi.fn(async (_url: string, _init?: RequestInit) => json(200, {})); vi.stubGlobal("fetch", f);
    mount();
    await api.get("/api/a");
    expect((f.mock.calls[0]![1] as RequestInit).headers).toBeUndefined();
  });
});

describe("Settings account block", () => {
  it("shows name, email and Sign out when real sign-in is on, and signing out works", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => (url === "/api/me" ? json(200, ASHA) : json(500, {}))));
    mount(<Settings />); await started(); session("tok-1");
    expect(await screen.findByText("asha@example.com")).toBeInTheDocument();
    expect(screen.getByText("Asha")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(sb.signOut).toHaveBeenCalled());
  });

  it("is hidden while the build runs on the mock", () => {
    vi.stubEnv("VITE_AUTH", "");
    vi.stubGlobal("fetch", vi.fn(async () => json(500, {})));
    mount(<Settings />);
    expect(screen.queryByRole("button", { name: "Sign out" })).not.toBeInTheDocument();
  });
});
