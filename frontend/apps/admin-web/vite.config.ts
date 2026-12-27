import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5276,
    proxy: {
      "/api": { target: process.env.SALEBOT_API_TARGET || "http://127.0.0.1:8100", changeOrigin: true },
      "/ws": { target: process.env.SALEBOT_API_TARGET || "http://127.0.0.1:8100", ws: true },
    },
  },
});
