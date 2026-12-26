import { button, choose, expect, heading, test } from "./studio.ts";

test("a long task is followed, paused, continued and stopped", async ({ page, service }) => {
  await service.ready("sim-rover-01", 0.5);
  await service.start("sim-rover-01", "base.navigate_to", { destination: "station_c" });
  await page.goto("/tasks/?state=active");
  const row = page.getByRole("row", { name: /Navigate to/ });
  await expect(row).toBeVisible();
  await expect(row.getByRole("meter")).toBeVisible();
  await expect(page.getByRole("region", { name: "Machines in use" })).toContainText("sim-rover-01");
  await row.getByRole("button").click();
  const details = page.getByRole("complementary", { name: "Task" });
  await details.getByRole("button", { name: "Pause" }).click();
  await expect(details.getByText("Paused").first()).toBeVisible();
  const where = async () => (await service.api("GET", "devices/sim-rover-01/state?channels=base")).base.position.value.join();
  await expect.poll(async () => { const a = await where(); await new Promise((r) => setTimeout(r, 400)); return a === (await where()); }).toBe(true); // it stands still
  await details.getByRole("button", { name: "Continue" }).click();
  await expect(details.getByText("Running").first()).toBeVisible();
  await details.getByRole("button", { name: "Stop" }).click();
  await expect(details.getByText("Cancelled").first()).toBeVisible({ timeout: 20_000 });
  const last = (await service.api("GET", "tasks?device=sim-rover-01&limit=20")).items.find((t: { capability: string }) => t.capability === "base.navigate_to");
  expect(last.state).toBe("cancelled");
  await expect(details.getByRole("heading", { name: "Course" })).toBeVisible();
});

test("the history is filtered, and a finished task can be started again", async ({ page, service }) => {
  await service.ready("sim-arm-01");
  await service.run("sim-arm-01", "arm.home");
  await service.run("sim-arm-01", "arm.move_to", { target: { value: [9, 9, 9], unit: "m", frame: "world" } }).catch(() => {});
  await page.goto("/tasks/?device=sim-arm-01");
  const rows = page.getByRole("table", { name: "Tasks" }).getByRole("row");
  await expect(rows.nth(1)).toBeVisible();
  await page.getByRole("radio", { name: "Completed" }).click();
  await expect(rows.filter({ hasText: "Failed" })).toHaveCount(0);
  await page.getByRole("radio", { name: "All" }).click();
  await choose(page, "Machine", "sim-arm-01");
  await rows.filter({ hasText: /^Home/ }).first().getByRole("button").click();
  const details = page.getByRole("complementary", { name: "Task" });
  await expect(details.getByRole("heading", { name: "Home" })).toBeVisible();
  const count = (await service.api("GET", "tasks?device=sim-arm-01&limit=100")).items.length;
  await details.getByRole("button", { name: "Run again" }).click();
  await expect(details.getByText(/^Completed in/)).toBeVisible();
  expect((await service.api("GET", "tasks?device=sim-arm-01&limit=100")).items.length).toBe(count + 1); // a new task, not the old one repeated
  await page.keyboard.press("Escape");
  await expect(details).toHaveCount(0);
  await expect(heading(page, "Tasks")).toBeVisible();
  await expect(button(page, "Close the details")).toHaveCount(0);
});
