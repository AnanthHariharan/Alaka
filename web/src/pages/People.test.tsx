import { screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { mockApi, renderPage } from "../test/helpers";
import type { Person } from "./People";

const ago = (ms: number) => new Date(Date.now() - ms).toISOString();
const ROWS: Person[] = [
  { id: 2, name: "Meena", email: "meena@example.com", joined: "2026-10-05T18:20:00", is_admin: false, is_you: false, banks: 2, needs_attention: 2, last_synced_at: ago(2 * 86400_000) },
  { id: 3, name: "Ravi", email: "ravi@example.com", joined: "2026-10-06T09:00:00", is_admin: false, is_you: false, banks: 0, needs_attention: 0, last_synced_at: null },
  { id: 1, name: "Ananth", email: "ananth@example.com", joined: "2026-03-02T10:00:00", is_admin: true, is_you: true, banks: 5, needs_attention: 0, last_synced_at: ago(3 * 3600_000) },
];
const shell = { "GET /api/review/count": { needs_review: 0, flagged: 0, total: 0 }, "GET /api/insights/overview": {} };

beforeEach(() => vi.stubEnv("VITE_AUTH_MOCK_ADMIN", "1"));
afterEach(() => { vi.unstubAllEnvs(); vi.unstubAllGlobals(); });

describe("People (owner only)", () => {
  it("admin: Settings links to People, and the page lists everyone, owner first then by joined", async () => {
    mockApi({ ...shell, "GET /api/admin/users": ROWS, "GET /api/accuracy": { overall: {} } });
    const { unmount } = renderPage(<App />, "/settings");
    expect(await screen.findByRole("link", { name: "People" })).toHaveAttribute("href", "/settings/people");
    unmount();

    mockApi({ ...shell, "GET /api/admin/users": ROWS });
    renderPage(<App />, "/settings/people");
    expect(await screen.findByRole("heading", { level: 1, name: "People" })).toBeInTheDocument();
    expect(await screen.findByText("3 people")).toBeInTheDocument();
    expect(screen.getByText(/never shows anyone's money/i)).toBeInTheDocument();
    const rows = screen.getAllByRole("row").slice(1);
    expect(rows.map((r) => within(r).getAllByRole("rowheader")[0]!.textContent)).toEqual(["Ananth (you, owner)", "Meena", "Ravi"]);
    const meena = within(rows[1]!);
    expect(meena.getByText("meena@example.com")).toBeInTheDocument();
    expect(meena.getByText("Oct 5, 2026")).toBeInTheDocument();
    expect(meena.getByText("2 need a look")).toBeInTheDocument();
    expect(meena.getByText("2 days ago")).toBeInTheDocument();
  });

  it("a person with no sync reads 'never'; 'needs a look' only shows when above zero", async () => {
    mockApi({ ...shell, "GET /api/admin/users": ROWS });
    renderPage(<App />, "/settings/people");
    await screen.findByText("3 people");
    const ravi = within(screen.getByText("Ravi").closest("tr")!);
    expect(ravi.getByText("never")).toBeInTheDocument();
    expect(ravi.queryByText(/need/)).not.toBeInTheDocument();
    expect(screen.getAllByText(/need.* a look/)).toHaveLength(1);
  });

  it("one connection says 'needs'", async () => {
    mockApi({ ...shell, "GET /api/admin/users": [{ ...ROWS[0]!, needs_attention: 1 }] });
    renderPage(<App />, "/settings/people");
    expect(await screen.findByText("1 needs a look")).toBeInTheDocument();
    expect(screen.getByText("1 person")).toBeInTheDocument();
  });

  it("names and emails are text, never HTML", async () => {
    mockApi({ ...shell, "GET /api/admin/users": [{ ...ROWS[0]!, name: "<img src=x onerror=alert(1)>", email: "<b>x</b>@example.com" }] });
    const { container } = renderPage(<App />, "/settings/people");
    expect(await screen.findByText(/<img src=x/)).toBeInTheDocument();
    expect(screen.getByText("<b>x</b>@example.com")).toBeInTheDocument();
    expect(container.querySelector("img, b")).toBeNull();
  });

  it("nobody yet", async () => {
    mockApi({ ...shell, "GET /api/admin/users": [] });
    renderPage(<App />, "/settings/people");
    expect(await screen.findByText("No one yet.")).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("a 403 from the server is a calm message, not a crash", async () => {
    mockApi({ ...shell, "GET /api/admin/users": { __status: 403, body: { detail: "admin_only" } } });
    renderPage(<App />, "/settings/people");
    expect(await screen.findByText("Only the owner can see this page.")).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("a server error offers a retry", async () => {
    mockApi({ ...shell, "GET /api/admin/users": { __status: 500, body: {} } });
    renderPage(<App />, "/settings/people");
    expect(await screen.findByRole("alert")).toHaveTextContent(/could not be loaded/i);
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });

  it("shows no balances or bank names, only the contract's fields", async () => {
    mockApi({ ...shell, "GET /api/admin/users": ROWS });
    renderPage(<App />, "/settings/people");
    await screen.findByText("3 people");
    expect(screen.queryByText(/\$/)).not.toBeInTheDocument();
    expect(screen.getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["Name", "Email", "Joined", "Banks linked", "Connections", "Last synced"]);
  });
});

describe("People for everyone else", () => {
  beforeEach(() => vi.unstubAllEnvs());

  it("no link in Settings, and typing the address gives Page not found with no admin request", async () => {
    const calls = mockApi({ ...shell, "GET /api/accuracy": { overall: {} } });
    const { unmount } = renderPage(<App />, "/settings");
    await screen.findByRole("heading", { name: "Settings" });
    expect(screen.queryByRole("link", { name: "People" })).not.toBeInTheDocument();
    unmount();
    renderPage(<App />, "/settings/people");
    expect(await screen.findByText(/page not found/i)).toBeInTheDocument();
    expect(calls.some((c) => c.path.includes("/api/admin"))).toBe(false);
  });
});
