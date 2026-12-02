import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev: React on :5173, API calls proxied to FastAPI on :8000
// Prod: `npm run build` -> dist/ is served by FastAPI itself (same origin, no CORS)
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": "http://localhost:8000",
      "/health": "http://localhost:8000",
      "/ready": "http://localhost:8000",
    },
  },
  build: { outDir: "dist", sourcemap: false },
});