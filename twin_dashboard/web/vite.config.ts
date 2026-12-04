import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The dev server proxies API and WebSocket calls to the Python server.
const backend = process.env.TWIN_BACKEND ?? "http://127.0.0.1:8090";

export default defineConfig({
  plugins: [react()],
  server: {
    port: Number(process.env.TWIN_WEB_PORT ?? 5180),
    host: true,
    proxy: {
      "/api": backend,
      "/ws": { target: backend.replace(/^http/, "ws"), ws: true },
    },
  },
  build: { chunkSizeWarningLimit: 2000 },
});
