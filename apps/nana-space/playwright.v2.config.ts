import { defineConfig } from "@playwright/test";
import { chromiumLaunchOptions } from "./scripts/playwright-browser";
export default defineConfig({
  testDir: "./tests",
  testMatch: "v2.spec.ts",
  workers: 1,
  retries: 0,
  timeout: 45000,
  reporter: [["list"], ["json", { outputFile: "test-results/v2-report.json" }]],
  use: {
    baseURL: "https://127.0.0.1:18445",
    ignoreHTTPSErrors: true,
    headless: true,
    launchOptions: chromiumLaunchOptions,
  },
  projects: [
    { name: "desktop", use: { viewport: { width: 1440, height: 1000 } } },
    {
      name: "android-web",
      use: {
        viewport: { width: 390, height: 844 },
        isMobile: true,
        hasTouch: true,
      },
    },
    {
      name: "small-phone-web",
      use: {
        viewport: { width: 320, height: 740 },
        isMobile: true,
        hasTouch: true,
      },
    },
  ],
});
