import { button, expect, heading, test } from "./studio.ts";

/** The driver "test-rig" says that it is hardware. It moves nothing, and shows that every gate has to be opened by a person. */
test("physical motion needs every decision, and ends by itself", async ({ page, service }) => {
  test.setTimeout(120_000);
  await service.api("POST", "devices", { id: "rig-1", driver: "test-rig", config: {}, auto_connect: false });
  await service.api("POST", "devices/rig-1/connect");
  await page.goto("/devices/?device=rig-1&tab=safety");
  await expect(page.getByText("Studio is not a safety system")).toBeVisible();
  const arm = button(page, "Arm rig-1");
  await expect(arm).toBeDisabled();
  await expect(service.run("rig-1", "arm.move", { target: { value: [0.1, 0, 0.1], unit: "m", frame: "world" } })).rejects.toThrow(/4\d\d/); // whoever asks

  await page.getByRole("link", { name: "Settings, Safety" }).click();
  await button(page, "Turn on").click();
  const allow = button(page, "Allow physical motion");
  await expect(allow).toBeDisabled();
  await page.getByRole("checkbox").click();
  await allow.click();
  await expect(page.getByText("Commissioned machines can be armed now")).toBeVisible();

  await page.goto("/devices/?device=rig-1&tab=safety");
  await expect(arm).toBeDisabled(); // allowed, but nobody has commissioned this machine
  const record = button(page, "Record the commissioning");
  await expect(record).toBeDisabled();
  for (const box of await page.getByRole("checkbox").all()) await box.click();
  await page.getByLabel("Approved by").fill("Mira Rao");
  await record.click();
  await expect(page.getByText("rig-1 is commissioned")).toBeVisible();
  await expect(arm).toBeEnabled();
  await page.getByRole("radio", { name: "30 s" }).click();
  await arm.click();
  await expect(page.getByText(/^Armed for/)).toBeVisible();
  await expect(page.getByRole("contentinfo").getByText("Armed: rig-1")).toBeVisible();

  await page.getByRole("tab", { name: "Overview" }).click();
  const move = button(page, /^Move/).first();
  if ((await move.getAttribute("aria-expanded")) !== "true") await move.click();
  for (const [axis, value] of [["x", "100"], ["y", "0"], ["z", "100"]] as const) await page.getByRole("textbox", { name: `Target ${axis}` }).fill(value);
  await button(page, "Run on hardware").first().click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("hardware emergency stop");
  await dialog.getByRole("button", { name: "Do not move" }).click();
  expect((await service.api("GET", "tasks?device=rig-1&state=completed")).items).toEqual([]);
  await button(page, "Run on hardware").first().click();
  await button(page, "Move the machine").click();
  await expect(page.getByText(/^Completed/).first()).toBeVisible({ timeout: 20_000 });
  expect((await service.api("GET", "tasks?device=rig-1&state=completed")).items[0]).toMatchObject({ capability: "arm.move", simulated: false });

  // Driving by hand needs one more decision, and only the hand that is on the control moves anything.
  await button(page, /^Drive by hand/).click();
  const pad = page.getByRole("application", { name: "Drive rig-1" }), wanted = async () => (await service.api("GET", "devices/rig-1/state")).base.speed.value;
  await expect(pad).toHaveAttribute("aria-disabled", "true");
  await button(page, "Take control").click();
  await expect(dialog).toContainText("hardware emergency stop");
  await dialog.getByRole("button", { name: "Take control" }).click();
  await expect(pad).toBeFocused();
  await page.keyboard.down("ArrowUp");
  await expect.poll(wanted).toBeCloseTo(0.2); // half of what it can do, unless a person chooses more
  await page.keyboard.up("ArrowUp");
  await expect.poll(wanted).toBe(0);
  await button(page, "Give up control").click();
  await pad.click({ position: { x: 80, y: 20 }, force: true }); // as a person can, although it looks disabled
  await expect(button(page, "Take control")).toBeVisible();
  await service.idle();
  const driven = (await service.api("GET", "tasks?device=rig-1&limit=20")).items.filter((t: { capability: string }) => t.capability === "base.follow_velocity");
  expect(driven).toHaveLength(1);
  expect(driven[0]).toMatchObject({ state: "completed", simulated: false });

  await page.getByRole("tab", { name: "Safety" }).click();
  await button(page, "Disarm now").click();
  await expect(arm).toBeVisible();
  await expect(page.getByRole("contentinfo").getByText("Physical motion allowed")).toBeVisible();
  await arm.click();
  await expect(page.getByText(/^Armed for/)).toBeVisible();
  await page.goto("/settings/?tab=safety");
  await button(page, "Turn off").click(); // disarms every machine
  await expect(page.getByRole("contentinfo").getByText("Physical motion off")).toBeVisible();
  expect((await service.api("GET", "devices/rig-1")).armed_until).toBeNull();
  await page.goto("/settings/?tab=security");
  await expect(heading(page, "Audit log")).toBeVisible();
  for (const what of ["Commissioned a machine", "Armed a machine", "Disarmed a machine"]) await expect(page.getByRole("cell", { name: what }).first()).toBeVisible();
  await service.api("DELETE", "devices/rig-1");
});

test("the page recovers by itself when the runtime dies and comes back", async ({ page, service, expected }) => {
  expected.push(/^503 /, /^409 GET \/api\/v1\/devices\/sim-arm-01\/(state|query\/\w+)$/); // while the machine is not connected again
  await service.ready("sim-arm-01");
  await page.goto("/workspace/?device=sim-arm-01&tab=state");
  await expect(page.getByRole("contentinfo").getByText("Runtime connected")).toBeVisible();
  await service.ask("kill-runtime");
  await expect(page.getByText("The runtime is not running")).toBeVisible({ timeout: 20_000 });
  await expect(page.getByRole("contentinfo").getByText("Runtime stopped")).toBeVisible();
  await service.ask("start-runtime");
  await expect(page.getByRole("contentinfo").getByText("Runtime connected")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("The runtime is not running")).toHaveCount(0);
  await service.api("POST", "devices/sim-arm-01/connect").catch(() => {});
  await expect(page.locator("canvas")).toBeVisible({ timeout: 30_000 });
  expect((await service.api("GET", "tasks?active=true")).items).toEqual([]); // nothing was started again
});
