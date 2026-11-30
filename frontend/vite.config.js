import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
// Everything goes through one origin, so a single https tunnel to port 5173 also works on a phone.
export default defineConfig({
  plugins: [react()],
  server: {
    host: true,
    allowedHosts: true,
    proxy: {
      "/api": "http://127.0.0.1:8000",
      "/ws": { target: "ws://127.0.0.1:8000", ws: true },
    },
  },
});
