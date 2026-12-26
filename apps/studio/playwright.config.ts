import { defineConfig } from "@playwright/test";

// The tests use the Chrome of this computer. Set PLAYWRIGHT_CHANNEL to use another one.
const mac = process.platform === "darwin";

/** Each worker starts a YantraStack of its own, with simulated machines, in a temporary folder. Two fit into 8 GB of memory. */
export default defineConfig({
  testDir: "e2e",
  outputDir: "test-results",
  timeout: 60_000,
  expect: { timeout: 10_000 },
  workers: Number(process.env["E2E_WORKERS"] ?? 2),
  forbidOnly: !!process.env["CI"],
  reporter: process.env["CI"] ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    channel: process.env["PLAYWRIGHT_CHANNEL"] ?? "chrome",
    actionTimeout: 10_000,
    viewport: { width: 1440, height: 900 },
    colorScheme: "light",
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
    // The 3D view needs WebGL: with the graphics processor on a Mac, in software elsewhere.
    launchOptions: { args: mac ? ["--enable-gpu", "--use-angle=metal"] : ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"] },
  },
});
