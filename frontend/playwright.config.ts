import { defineConfig, devices } from "@playwright/test";

// Runs the built app against a real backend. `E2E_API_COMMAND` starts that backend; the tests expect
// its test models (LLM_PROVIDER=fake and so on), so they need no downloads and always get the same answers.
const api = "http://localhost:8010";

export default defineConfig({
  testDir: "e2e",
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: { baseURL: "http://localhost:4173", trace: "retain-on-failure", channel: "chrome" },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], channel: "chrome" } },
    { name: "phone", use: { ...devices["Pixel 7"], channel: "chrome" } },
  ],
  webServer: [
    {
      command: process.env.E2E_API_COMMAND ?? "uvicorn --factory app.main:create_app --port 8010",
      cwd: "../backend",
      url: `${api}/health/live`,
      timeout: 60_000,
    },
    {
      command: "pnpm build && pnpm preview",
      url: "http://localhost:4173",
      env: { API_URL: api },
      timeout: 120_000,
    },
  ],
});
