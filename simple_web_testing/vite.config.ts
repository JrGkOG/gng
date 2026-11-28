import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const apiTarget = process.env.DR_DOOM_API ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5174,
    proxy: {
      "/api": apiTarget,
      "/health": apiTarget,
    },
  },
  test: {
    environment: "node",
  },
});
