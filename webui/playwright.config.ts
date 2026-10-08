import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./tests/browser",
  fullyParallel: false,
  workers: 1,
  reporter: "list",
  use: {
    baseURL: "http://127.0.0.1:4178",
    channel: "chrome",
    headless: true,
    screenshot: "only-on-failure",
  },
  projects: [
    { name: "desktop", use: { viewport: { width: 1440, height: 1024 } } },
    { name: "tablet", use: { viewport: { width: 1024, height: 768 } } },
    { name: "compact", use: { viewport: { width: 876, height: 820 } } },
    { name: "narrow", use: { viewport: { width: 390, height: 844 } } },
  ],
  webServer: [
    {
      command: "python3 ../tests/workbench_browser_server.py",
      url: "http://127.0.0.1:8189/api/v1/workbench/timeline",
      reuseExistingServer: false,
    },
    {
      command:
        "WORKBENCH_API_URL=http://127.0.0.1:8189 npm run dev -- --port 4178 --strictPort",
      url: "http://127.0.0.1:4178",
      reuseExistingServer: false,
    },
  ],
});
