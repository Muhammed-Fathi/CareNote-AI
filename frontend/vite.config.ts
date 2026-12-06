import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

/**
 * Vite configuration for the synthetic demonstration frontend.
 *
 * The dev server proxies `/api`, `/health` and `/version` to the local FastAPI backend
 * so the browser only ever talks to one origin (no CORS configuration and no
 * hardcoded backend host in browser code).
 */
const BACKEND_ORIGIN = process.env["VITE_BACKEND_ORIGIN"] ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    host: "0.0.0.0",
    allowedHosts: [".e2b.app"],
    port: 5173,
    strictPort: true,
    proxy: {
      "/api": { target: BACKEND_ORIGIN, changeOrigin: true },
      "/health": { target: BACKEND_ORIGIN, changeOrigin: true },
      "/version": { target: BACKEND_ORIGIN, changeOrigin: true },
      "/openapi.json": { target: BACKEND_ORIGIN, changeOrigin: true },
    },
  },
  preview: {
    host: "0.0.0.0",
    allowedHosts: [".e2b.app"],
    port: 4173,
    // The Playwright smoke test loads the *production* build, so the preview
    // server needs the same API proxy as the dev server.
    proxy: {
      "/api": { target: BACKEND_ORIGIN, changeOrigin: true },
      "/health": { target: BACKEND_ORIGIN, changeOrigin: true },
      "/version": { target: BACKEND_ORIGIN, changeOrigin: true },
      "/openapi.json": { target: BACKEND_ORIGIN, changeOrigin: true },
    },
  },
  build: {
    outDir: "dist",
    sourcemap: false,
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./tests/setup.ts"],
    css: false,
    include: ["tests/**/*.test.{ts,tsx}"],
    exclude: ["tests/e2e/**"],
    restoreMocks: true,
  },
});
