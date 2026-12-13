import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      // `make dev` runs the backend on :8000. The backend refuses a mutating
      // request whose Origin does not match Host (AGENTS.md, "API"), so this
      // proxy must preserve the browser's Host header. That is the only reason
      // `changeOrigin` is spelled out.
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: false,
      },
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: "./src/setupTests.ts",
  },
});
