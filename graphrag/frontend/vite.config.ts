import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

// In development the agent API runs on :8080 (`make agent-dev`); in production
// nginx serves the build and proxies /api to the agent container.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "VITE_");
  return {
    plugins: [react()],
    base: env.VITE_BASENAME || "/",
    server: {
      proxy: { "/api": { target: env.VITE_AGENT_URL || "http://localhost:8080", changeOrigin: true } },
    },
  };
});
