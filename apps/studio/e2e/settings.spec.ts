import { alert, button, expect, heading, test } from "./studio.ts";

test("units and colours belong to the person and stay after a reload", async ({ page, service }) => {
  await service.ready("sim-arm-01");
  await page.goto("/workspace/?device=sim-arm-01&tab=state");
  await expect(page.getByRole("tabpanel")).toContainText("mm");
  await page.goto("/settings/");
  await page.getByRole("radio", { name: "Metres", exact: true }).click();
  await page.getByRole("radio", { name: "Radians" }).click();
  await page.getByRole("radio", { name: "Dark" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.goto("/workspace/?device=sim-arm-01&tab=state");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(page.getByRole("tabpanel")).toContainText("rad");
  await expect(page.getByRole("tabpanel")).not.toContainText("mm");
  await page.goto("/settings/");
  for (const name of ["Millimetres", "Degrees", "Light"]) await page.getByRole("radio", { name }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
});

test("a setting of the runtime is checked, saved and used", async ({ page, service }) => {
  await page.goto("/settings/?tab=machines");
  const field = page.getByLabel("Time to confirm a stop"), old = await field.inputValue();
  await field.fill("-5");
  await expect(field).toHaveAttribute("aria-invalid", "true");
  await expect(button(page, "Save")).toBeDisabled();
  await field.fill("2500");
  await button(page, "Save").click();
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  const value = async () => (await service.api("GET", "settings")).find((s: { key: string }) => s.key === "runtime.cancel_grace_ms").value;
  expect(await value()).toBe(2500);
  await field.fill(old);
  await field.press("Enter");
  await expect.poll(value).toBe(Number(old));
});

test("the storage page counts real files, and records are kept as long as chosen", async ({ page, service }) => {
  await page.goto("/settings/?tab=storage");
  const { parts } = await service.api("GET", "system/storage");
  await expect(page.getByRole("meter")).toHaveCount(parts.length);
  const audit = page.getByLabel("Audit log");
  await audit.fill("5");
  await expect(button(page, "Save")).toBeDisabled(); // nobody can shorten it to hide something
  await audit.fill("400");
  await button(page, "Save").click();
  await expect(page.getByText(/^Saved\. Older records/)).toBeVisible();
  expect((await service.api("GET", "system/storage")).retention_days.audit).toBe(400);
});

test("a backup brings back what was changed after it", async ({ page, service, expected }) => {
  test.setTimeout(90_000);
  expected.push(/^503 GET /); // the runtime is off while its files are replaced
  await page.goto("/settings/?tab=backup");
  await button(page, "Back up now").click();
  await expect(page.getByText("The backup is ready")).toBeVisible();
  const row = page.getByRole("row", { name: /By hand/ }).first();
  await expect(row).toBeVisible();
  const [file] = await Promise.all([page.waitForEvent("download"), row.getByRole("link", { name: "Download" }).click()]);
  expect(file.suggestedFilename()).toMatch(/\.(zip|tar\.gz|ybak)$/);

  await service.api("POST", "devices", { id: "later-1", driver: "virtual-uno", config: {}, auto_connect: false });
  await row.getByRole("button", { name: "Restore" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Restore" }).click();
  await expect(page.getByText("The backup was restored")).toBeVisible({ timeout: 40_000 });
  await expect.poll(async () => (await service.api("GET", "devices")).map((d: { id: string }) => d.id)).not.toContain("later-1");
  await expect(page.getByRole("row", { name: /Before restore/i })).toBeVisible(); // the state before it was kept as well
  for (const b of await service.api("GET", "system/backups")) await service.api("DELETE", `system/backups/${b.name}`);
});

test("diagnostics, network and models show what this computer has", async ({ page, service }) => {
  await page.goto("/settings/?tab=diagnostics");
  await expect(page.getByText("Runtime", { exact: true }).first()).toBeVisible();
  const [report] = await Promise.all([page.waitForEvent("download"), page.getByRole("link", { name: "Download the report" }).click()]);
  expect(report.suggestedFilename()).toMatch(/\.zip$/);
  await page.goto("/settings/?tab=network");
  await expect(page.getByText("Only this computer")).toBeVisible();
  await page.goto("/settings/?tab=models");
  await expect(heading(page, /model/i).first()).toBeVisible();
  await button(page, /Measure/).first().click();
  await expect(page.getByText(/ms/).first()).toBeVisible();
  await page.goto("/settings/?tab=privacy");
  const chosen = page.getByRole("radiogroup", { name: "Who interprets requests" }).getByRole("radio", { checked: true });
  await expect(chosen).toContainText("Ready"); // the offline one, so that nothing leaves this computer unasked
  expect((await service.api("GET", "ai/settings")).provider).toBe("offline");
});

test("the runtime restarts from Studio, but not while something runs", async ({ page, service, expected }) => {
  expected.push(/^409 POST \/api\/v1\/system\/restart$/, /^503 /);
  await service.ready("sim-rover-01", 0.5);
  const task = await service.start("sim-rover-01", "base.navigate_to", { destination: "station_c" });
  await page.goto("/settings/?tab=machines");
  await button(page, "Restart").click();
  await expect(alert(page).first()).toContainText(/running/);
  await service.api("POST", `tasks/${task.id}/cancel`);
  await service.idle();
  const before = (await service.api("GET", "system")).runtime.pid;
  await button(page, "Restart").click();
  await expect(page.getByText("The runtime has restarted")).toBeVisible({ timeout: 30_000 });
  expect((await service.api("GET", "system")).runtime.pid).not.toBe(before);
});
