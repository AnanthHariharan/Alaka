import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { AuthStub, type Auth } from "../auth";

afterEach(() => { vi.unstubAllGlobals(); });

const actions = () => ({ signIn: vi.fn(async () => {}), signOut: vi.fn(async () => {}) });
const signedOut: Auth = { status: "signedOut", problem: null, ...actions() };
const signedIn: Auth = { status: "signedIn", user: { name: "Asha", email: "asha@example.com", isAdmin: false }, problem: null, ...actions() };
const LANDING = /all your accounts, balanced in one quiet ledger/i;

function renderApp(auth: Auth, route: string) {
  const fetch = vi.fn(async () => new Response("{}", { status: 404 }));
  vi.stubGlobal("fetch", fetch);
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[route]}><AuthStub value={auth}><App /></AuthStub></MemoryRouter>
    </QueryClientProvider>,
  );
  return fetch;
}

describe("Landing page", () => {
  it("is what a signed-out visitor sees at the home address, and it asks the server for nothing", () => {
    const fetch = renderApp(signedOut, "/");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(LANDING);
    expect(screen.getByRole("heading", { name: "What alakā can and can't do" })).toBeInTheDocument();
    expect(screen.getByText("Move, send or spend money")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /example household/i })).toBeInTheDocument();
    expect(fetch).not.toHaveBeenCalled();
    expect(document.title).toBe("alakā");
  });

  it("deeper links still go straight to sign-in when signed out", () => {
    renderApp(signedOut, "/cash-flow");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Sign in");
  });

  it("a signed-in person at the home address gets the app, not the landing page", () => {
    renderApp(signedIn, "/");
    expect(screen.queryByText(LANDING)).not.toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Main" })).toBeInTheDocument();
  });

  it("/welcome shows the landing page to anyone, signed in or not", () => {
    renderApp(signedIn, "/welcome");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(LANDING);
  });

  it("Sign in leads to the sign-in page, and the sign-in page links back", async () => {
    renderApp(signedOut, "/");
    await userEvent.click(screen.getAllByRole("link", { name: "Sign in" })[0]!);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Sign in");
    await userEvent.click(screen.getByRole("link", { name: "What is alakā?" }));
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(LANDING);
  });
});

describe("Offline note", () => {
  const goOnline = (on: boolean) => {
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(on);
    window.dispatchEvent(new Event(on ? "online" : "offline"));
  };
  afterEach(() => { vi.restoreAllMocks(); });

  it("shows when the app opens with no connection", () => {
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    renderApp(signedIn, "/");
    expect(screen.getByText(/you're offline/i)).toBeInTheDocument();
  });

  it("appears when the connection drops and goes away when it returns", async () => {
    const { act } = await import("@testing-library/react");
    renderApp(signedIn, "/");
    expect(screen.queryByText(/you're offline/i)).not.toBeInTheDocument();
    act(() => goOnline(false));
    expect(screen.getByText(/you're offline/i)).toBeInTheDocument();
    act(() => goOnline(true));
    expect(screen.queryByText(/you're offline/i)).not.toBeInTheDocument();
  });
});
