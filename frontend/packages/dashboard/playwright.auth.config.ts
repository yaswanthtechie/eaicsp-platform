import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  testMatch: "dashboard.auth.spec.ts",
  retries: 1,

  use: {
    baseURL: "http://localhost:5173",
    headless: true,
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
  },

  webServer: {
    command: "npm run dev -- --host localhost --port 5173 --strictPort",
    url: "http://localhost:5173",
    reuseExistingServer: false,
    timeout: 120_000,
    env: {
        VITE_USE_MOCK_AUTH: "false",
        VITE_AUTH_BASE_URL: "",
        VITE_USE_MOCK_WS: "true",
        VITE_ALERTS_WS_URL: "ws://localhost:8080",
    },
  },

  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
});