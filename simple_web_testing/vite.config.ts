import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const apiTarget = process.env.DR_DOOM_API ?? "http://127.0.0.1:8000";
const devApiTarget = process.env.DR_DOOM_DEV_API ?? "http://127.0.0.1:8001";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5174,
    proxy: {
      "/api": apiTarget,
      "/health": apiTarget,
      "/dev-api": devApiTarget,
    },
  },
});
