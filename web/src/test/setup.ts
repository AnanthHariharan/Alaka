import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

afterEach(() => { cleanup(); sessionStorage.clear(); }); // sessionStorage holds the after-sign-in page; never leak it between tests

// jsdom has no ResizeObserver; Recharts' ResponsiveContainer needs one.
class RO { observe() {} unobserve() {} disconnect() {} }
(globalThis as unknown as { ResizeObserver: unknown }).ResizeObserver = RO;
