import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";

export default defineConfig(({ mode }) => {
  // The name on the browser tab and home screen, shown before the house answers.
  process.env.VITE_HOME_NAME ??= loadEnv(mode, process.cwd(), "VITE_").VITE_HOME_NAME ?? "Home";
  return {
    plugins: [react()],
    server: { proxy: { "/api": { target: `http://localhost:${process.env.PORT ?? 8000}`, ws: true } } },
  };
});
