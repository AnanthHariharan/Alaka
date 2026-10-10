import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router-dom";
import { vi } from "vitest";
import { AuthProvider } from "../auth";

export interface Call { method: string; path: string; body: unknown }
type Handler = unknown | ((call: Call) => unknown | { __status: number; body: unknown });

/** Stub global fetch with a route table keyed "METHOD /path" (query string ignored). Records every call. */
export function mockApi(routes: Record<string, Handler>) {
  const calls: Call[] = [];
  vi.stubGlobal("fetch", vi.fn(async (input: string, init?: RequestInit) => {
    const url = String(input);
    const path = url.split("?")[0] as string;
    const method = init?.method ?? "GET";
    const call: Call = { method, path, body: init?.body ? JSON.parse(String(init.body)) : undefined };
    calls.push(call);
    const h = routes[`${method} ${path}`];
    if (h === undefined) return new Response(JSON.stringify({ detail: `no mock for ${method} ${path}` }), { status: 404 });
    const out = typeof h === "function" ? (h as (c: Call) => unknown)(call) : h;
    if (out && typeof out === "object" && "__status" in out) {
      const o = out as { __status: number; body: unknown };
      return new Response(JSON.stringify(o.body), { status: o.__status });
    }
    return new Response(JSON.stringify(out), { status: 200 });
  }));
  return calls;
}

export function renderPage(ui: ReactElement, route = "/overview") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 0 }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[route]}><AuthProvider>{ui}</AuthProvider></MemoryRouter>
    </QueryClientProvider>,
  );
}
