import { button, choose, expect, heading, test } from "./studio.ts";

test("the dashboard shows what the service knows, and connects a machine", async ({ page, service }) => {
  await service.api("POST", "devices/uno-1/disconnect");
  const online = async () => (await service.api("GET", "devices")).filter((d: { link: string }) => d.link === "online").length;
  const before = await online(), all = (await service.api("GET", "devices")).length;
  await page.goto("/");
  const machines = page.locator("section", { has: heading(page, "Machines") }).last();
  await expect(machines).toContainText(`${before} of ${all} online`);
  await machines.getByRole("listitem").filter({ hasText: "uno-1" }).getByRole("button", { name: "Connect" }).click();
  await expect(machines).toContainText(`${before + 1} of ${all} online`);
  expect(await online()).toBe(before + 1);

  const total = (await service.api("GET", "system")).host.memory_total_bytes / 2 ** 30;
  await expect(page.getByText(`of ${Math.round(total)}`, { exact: false }).first()).toBeVisible();
  await button(page, "Show as tables").click(); // the same numbers without a drawing
  await expect(page.getByRole("table").first()).toBeVisible();
  await expect(page.getByRole("status").filter({ hasText: "Runtime connected" })).toBeVisible();
  await expect(page.getByText("Physical motion off")).toBeVisible();
});

test("everything is reachable by typing", async ({ page }) => {
  await page.goto("/");
  await expect(heading(page, "Dashboard")).toBeVisible();
  await page.keyboard.press("ControlOrMeta+k");
  await page.keyboard.type("settings");
  await page.keyboard.press("Enter");
  await expect(heading(page, "Settings")).toBeVisible();
  await page.keyboard.press("ControlOrMeta+k");
  await page.keyboard.type("nothing has this name");
  await expect(page.getByText("Nothing matches")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("a machine is added, checked, looked at and removed", async ({ page, service }) => {
  await page.goto("/devices/?add=1");
  const dialog = page.getByRole("dialog");
  await choose(page, "Driver", /^sim-arm/);
  await choose(page, "Model", /scara/);
  await dialog.getByLabel("Name").fill("-Wrong");
  await expect(dialog.getByText("Use 2 to 63 small letters, digits and hyphens")).toBeVisible();
  await dialog.getByLabel("Name").fill("uno-1");
  await expect(dialog.getByText("This name is in use")).toBeVisible();
  await expect(button(page, "Add and connect")).toBeDisabled();
  await dialog.getByLabel("Name").fill("bench-arm");
  await button(page, "Add and connect").click();
  await expect(heading(page, "bench-arm")).toBeVisible();
  await expect(button(page, "Disconnect")).toBeVisible();
  await expect(page.getByText("It has not been compared with a physical machine.")).toBeVisible(); // simulated, and says so
  expect((await service.api("GET", "devices/bench-arm")).config).toEqual({ model: "scara" });

  await page.getByRole("tab", { name: "Diagnostics" }).click();
  await button(page, "Run the checks").click();
  await expect(button(page, "Run again")).toBeVisible();
  await expect(page.getByRole("tabpanel").getByText("Failed")).toHaveCount(0);

  await page.getByRole("tab", { name: "History" }).click();
  await expect(page.getByText("bench-arm is online").first()).toBeVisible(); // as a message, and soon in the history

  await button(page, "More actions").click();
  await page.getByRole("menuitem", { name: "Remove" }).click();
  await button(page, "Remove").click();
  await expect(page.getByText("bench-arm was removed")).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Hardware" }).getByText("bench-arm")).toHaveCount(0);
  expect((await service.api("GET", "devices")).map((d: { id: string }) => d.id)).not.toContain("bench-arm");
});

test("a board shows its sensors live and as a history, and its driver passes the check", async ({ page, service }) => {
  await service.ready("uno-1");
  await page.goto("/devices/?device=uno-1&tab=sensors");
  const panel = page.getByRole("tabpanel"), numbers = panel.locator("section header .tabular");
  await expect(numbers.first()).toHaveText(/\d/);
  const first = await numbers.allInnerTexts();
  await expect.poll(() => numbers.allInnerTexts()).not.toEqual(first); // they are alive
  await button(page, "Show tables").click();
  await expect(panel.getByRole("table").first()).toBeVisible();

  await page.getByRole("tab", { name: "Firmware" }).click();
  await expect(panel.getByText("A virtual board runs the same firmware core")).toBeVisible();

  await page.getByRole("tab", { name: "Driver" }).click();
  await button(page, "Check").click();
  await expect(button(page, "Check again")).toBeVisible({ timeout: 40_000 });
  await expect(panel.getByText("Failed")).toHaveCount(0);

  await page.getByRole("tab", { name: "Safety" }).click();
  await expect(panel.getByText("Nothing physical can move here")).toBeVisible();
});

test("a board without a workspace is operated from its own page", async ({ page, service }) => {
  await service.ready("uno-1");
  const names = (await service.api("GET", "devices/uno-1")).capabilities.map((c: { name: string }) => c.name);
  expect(names).toContain("led.identify");
  await page.goto("/devices/?device=uno-1");
  const identify = button(page, /^Identify/);
  if ((await identify.getAttribute("aria-expanded")) !== "true") await identify.click();
  await button(page, "Run").first().click();
  await expect(page.getByText(/^Completed/)).toBeVisible();
  expect((await service.api("GET", "tasks?device=uno-1&limit=1")).items[0]).toMatchObject({ capability: "led.identify", state: "completed", simulated: true });
});

test("an ordinary camera shows its picture, and nothing is claimed about it", async ({ page, service }) => {
  await service.api("POST", "devices", { id: "eye-1", driver: "painted-camera", config: {}, auto_connect: false });
  await page.goto("/devices/?device=eye-1&tab=camera");
  await expect(page.getByText("Connect it to see its pictures.")).toBeVisible();
  await button(page, "Connect").click();
  const picture = page.getByRole("img", { name: /^Picture from the camera main/ });
  await expect(picture).toBeVisible();
  const first = await picture.getAttribute("src");
  await expect.poll(() => picture.getAttribute("src")).not.toBe(first); // it is live
  await expect(page.getByText("This camera measures no distance")).toBeVisible();
  await expect(page.getByText("Mark what is found")).toBeHidden();
  await page.getByRole("tab", { name: "Overview" }).click();
  await expect(page.getByText("Painted camera").first()).toBeVisible();
  await service.api("DELETE", "devices/eye-1");
});
