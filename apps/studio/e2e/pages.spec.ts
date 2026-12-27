import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { expect, test } from "./studio.ts";

const MACHINE = "?device=sim-arm-01";
const PAGES: Record<string, string[]> = {
  dashboard: ["/"], devices: ["overview", "driver", "firmware", "history", "diagnostics", "safety"].map((t) => `/devices/${MACHINE}&tab=${t}`).concat("/devices/?device=uno-1&tab=sensors", "/devices/?add=1"),
  workspace: ["operate", "ask", "state", "cameras", "environment", "replay"].map((t) => `/workspace/${MACHINE}&tab=${t}`), tasks: ["/tasks/"], console: ["program", "events", "logs", "api", "examples"].map((t) => `/console/?tab=${t}`),
  applications: ["/apps/", "/apps/?app=warehouse-navigation"], fleet: ["/fleet/", "/fleet/?add=1"], settings: ["general", "machines", "safety", "network", "storage", "privacy", "models", "security", "updates", "backup", "diagnostics"].map((t) => `/settings/?tab=${t}`),
};

/** Nothing sticks out, and nothing keeps somebody from reading or using it. */
async function check(page: Page, paths: string[]) {
  for (const path of paths) {
    for (const [width, height, scheme] of [[1440, 900, "light"], [820, 1100, "dark"], [400, 800, "light"]] as const) {
      await page.setViewportSize({ width, height });
      await page.emulateMedia({ colorScheme: scheme, reducedMotion: "reduce" });
      await page.goto(path);
      await expect(page.getByRole("contentinfo")).toBeVisible();
      await expect(page.getByText("Loading", { exact: true })).toHaveCount(0);
      const where = `${path} at ${width} ${scheme}`, wide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
      expect.soft(wide, `${where}: nothing sticks out`).toBeLessThanOrEqual(0);
      const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"]).analyze();
      expect.soft(violations.map((v) => `${v.id} (${v.impact}): ${v.nodes.slice(0, 3).map((n) => `${n.target.join(" ")} ${n.failureSummary?.split("\n").slice(1, 2).join("").trim()}`).join(" | ")}`), where).toEqual([]);
    }
  }
}

for (const [name, paths] of Object.entries(PAGES)) {
  test(`${name}: readable for everybody, at every width, light and dark`, async ({ page, service, expected }) => {
    test.setTimeout(180_000);
    expected.push(/^404 GET \/api\/v1\/apps\/console-admin$/);
    await service.ready("sim-arm-01");
    await service.ready("uno-1");
    await check(page, paths);
  });
}

test("fleet with a member: readable for everybody, at every width, light and dark", async ({ page, member }) => {
  await check(page, [`/fleet/?computer=${member.id}`]);
});
