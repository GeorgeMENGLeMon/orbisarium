import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    fs: { strict: true },
    proxy: {
      "/api": {
        target: process.env.WORKBENCH_API_URL || "http://127.0.0.1:8173",
        changeOrigin: false,
      },
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}", "lessons/**/*.test.tsx"],
  },
});
