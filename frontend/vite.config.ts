import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// The browser only ever talks to its own origin; /api is forwarded to the backend.
const api = process.env.API_URL ?? "http://localhost:8000";

// Keep the same as in nginx.conf. Serving the preview with it lets the browser tests prove it breaks nothing.
const policy =
  "default-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; " +
  "form-action 'self'; frame-ancestors 'none'";

export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": api } },
  preview: {
    port: 4173,
    proxy: { "/api": api },
    headers: { "Content-Security-Policy": policy },
  },
  build: { sourcemap: true, chunkSizeWarningLimit: 900 },
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
    setupFiles: ["./src/test-setup.ts"],
    restoreMocks: true,
    coverage: { include: ["src/**"], exclude: ["src/landing/**", "src/**/*.test.*"] },
  },
});
