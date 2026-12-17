import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// Em desenvolvimento, `npm run dev` repassa /api ao servidor local (HTTPS autoassinado).
export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: { outDir: "../server/danhub/static", emptyOutDir: true, chunkSizeWarningLimit: 800 },
  server: {
    host: true,
    proxy: { "/api": { target: "https://127.0.0.1:8443", secure: false, ws: true } },
  },
});
