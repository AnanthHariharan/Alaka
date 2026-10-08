import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { AuthStub, type Auth, type AuthProblem } from "../auth";

afterEach(() => { vi.unstubAllEnvs(); vi.unstubAllGlobals(); });

const actions = () => ({ signIn: vi.fn(async () => {}), signOut: vi.fn(async () => {}) });
const signedOut = (problem: AuthProblem = null): Auth => ({ status: "signedOut", problem, ...actions() });
const signedIn: Auth = { status: "signedIn", user: { name: "Asha", email: "asha@example.com", isAdmin: false }, problem: null, ...actions() };

function renderApp(auth: Auth, route: string | { pathname: string; state: unknown } = "/sign-in") {
  vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 404 })));
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[route]}><AuthStub value={auth}><App /></AuthStub></MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("Sign in page", () => {
  it("default: one heading, the privacy line, a real Google button, no alert", () => {
    renderApp(signedOut());
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Sign in");
    expect(screen.getByText(/private and open by invitation only/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign in with Google" })).toBeEnabled();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(document.title).toBe("Sign in · alakā");
  });

  it("clicking the button starts sign-in, and while it runs the button is disabled and busy", async () => {
    let finish!: () => void;
    const auth = { ...signedOut(), signIn: vi.fn(() => new Promise<void>((r) => { finish = r; })) };
    renderApp(auth);
    await userEvent.click(screen.getByRole("button", { name: "Sign in with Google" }));
    expect(auth.signIn).toHaveBeenCalledOnce();
    const busy = screen.getByRole("button", { name: "Signing in…" });
    expect(busy).toBeDisabled();
    expect(busy).toHaveAttribute("aria-busy", "true");
    finish();
    expect(await screen.findByRole("button", { name: "Sign in with Google" })).toBeEnabled();
  });

  it.each([
    ["not_invited", /isn't on the invitation list/i, /ask whoever invited you/i, "Use a different Google account"],
    ["failed", /didn't go through/i, /try again/i, "Try again"],
    ["session_expired", /signed out/i, /session ended/i, "Sign in with Google"],
  ] as const)("%s: says so in a live region and offers the right button", (problem, lead, text, button) => {
    renderApp(signedOut(problem));
    const live = document.querySelector("[aria-live]")!;
    expect(live).toHaveAttribute("aria-live", "polite");
    expect(live).toHaveTextContent(lead);
    expect(live).toHaveTextContent(text);
    expect(screen.getByRole("button", { name: button })).toBeEnabled();
  });

  it("'Use a different Google account' asks Google for the account picker", async () => {
    const auth = signedOut("not_invited");
    renderApp(auth);
    await userEvent.click(screen.getByRole("button", { name: "Use a different Google account" }));
    expect(auth.signIn).toHaveBeenCalledWith({ chooseAccount: true });
  });

  it("signed in: leaves /sign-in for the app, or for the page the visitor first asked for", () => {
    renderApp(signedIn, { pathname: "/sign-in", state: { from: "/nowhere-special" } });
    expect(screen.queryByRole("heading", { name: "Sign in" })).not.toBeInTheDocument();
    expect(screen.getByText(/page not found/i)).toBeInTheDocument();
  });

  it("signed out: any other route goes to /sign-in", () => {
    renderApp(signedOut(), "/cash-flow");
    expect(screen.getByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
  });

  it("loading shows the loading skeleton, not the form", () => {
    renderApp({ status: "loading", problem: null, ...actions() });
    expect(screen.getByLabelText("Loading")).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("dev preview: ?state= shows each state with no auth at all", () => {
    renderApp(signedIn, "/sign-in?state=not_invited");
    expect(screen.getByText(/isn't on the invitation list/i)).toBeInTheDocument();
  });

  it("dev preview: ?state=busy shows the busy button", () => {
    renderApp(signedOut(), "/sign-in?state=busy");
    expect(screen.getByRole("button", { name: "Signing in…" })).toBeDisabled();
  });

  it("production: the ?state= parameter is ignored", () => {
    vi.stubEnv("DEV", false);
    renderApp(signedOut(), "/sign-in?state=not_invited");
    expect(screen.queryByText(/isn't on the invitation list/i)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign in with Google" })).toBeEnabled();
  });
});
