import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, api, buildQuery } from "./api";

afterEach(() => vi.unstubAllGlobals());

/** The ApiError a call rejects with. Fails the test if the call unexpectedly succeeds. */
async function failure(p: Promise<unknown>): Promise<ApiError> {
  try { await p; } catch (e) { return e as ApiError; }
  throw new Error("expected the request to fail");
}

function stub(status: number, body: unknown, raw = false) {
  const f = vi.fn(async () => new Response(raw ? String(body) : JSON.stringify(body), { status }));
  vi.stubGlobal("fetch", f);
  return f;
}

describe("buildQuery", () => {
  it("repeats array params and skips empty values", () => {
    expect(buildQuery({ account_id: [1, 2], month: "2026-03", x: undefined, y: null, z: "" })).toBe("?account_id=1&account_id=2&month=2026-03");
    expect(buildQuery({})).toBe("");
    expect(buildQuery()).toBe("");
  });
  it("encodes special characters", () => expect(buildQuery({ q: "a b&c" })).toBe("?q=a+b%26c"));
});

describe("request", () => {
  it("sends same-origin credentials and JSON only when there is a body", async () => {
    const f = stub(200, { ok: true });
    await api.get("/api/health");
    expect(f).toHaveBeenCalledWith("/api/health", expect.objectContaining({ method: "GET", credentials: "same-origin", headers: undefined, body: undefined }));
    await api.post("/api/sync", { a: 1 });
    expect(f).toHaveBeenLastCalledWith("/api/sync", expect.objectContaining({ method: "POST", headers: { "content-type": "application/json" }, body: '{"a":1}' }));
  });

  it("returns parsed JSON", async () => {
    stub(200, { total: 5 });
    expect(await api.get<{ total: number }>("/x")).toEqual({ total: 5 });
  });

  it.each([
    [429, {}, /too many requests/i], [403, { detail: "Cross-origin request blocked" }, /cross-origin/i], [409, { detail: "a refresh is already running" }, /already running/],
    [500, { detail: "internal secret detail" }, /server hit a problem/i], [404, { detail: "item not found" }, /item not found/],
  ])("maps HTTP %i to a readable error", async (status, body, msg) => {
    stub(status, body);
    const err = await failure(api.get("/x"));
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(status);
    expect(err.message).toMatch(msg);
  });

  it("never shows server error details to the user on a 5xx", async () => {
    stub(500, { detail: "psycopg.errors.UndefinedTable: relation \"secret\"" });
    const err = await failure(api.get("/x"));
    expect(err.message).not.toMatch(/psycopg|secret/);
  });

  it("copes with an empty or non-JSON error body", async () => {
    stub(502, "<html>bad gateway</html>", true);
    expect((await failure(api.get("/x"))).status).toBe(502);
  });

  it("reports a network failure clearly", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));
    const err = await failure(api.get("/x"));
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(0);
    expect(err.message).toMatch(/could not reach/i);
  });
});
