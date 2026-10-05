import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const api = "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    // Dev only: forward server-side routes to the FastAPI app (`alaka serve`). In production everything is one origin.
    proxy: { "/api": api, "/link": api, "/oauth-return": api, "/static": api },
  },
  build: { outDir: "dist", sourcemap: false, target: "es2022" },
  test: { environment: "jsdom", globals: true, setupFiles: ["./src/test/setup.ts"], css: false },
});
