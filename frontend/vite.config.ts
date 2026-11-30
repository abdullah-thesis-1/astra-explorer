import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// During development the website runs on :5173 and forwards /api calls to the FastAPI server on :8000.
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": "http://localhost:8000" } },
});
