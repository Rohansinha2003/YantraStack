import { button, choose, expect, test } from "./studio.ts";

const tab = (name: string) => ({ name, exact: true });

test("a movement is checked, carried out and watched again", async ({ page, service }) => {
  await service.ready("sim-arm-01");
  const last = (await service.api("GET", "tasks?device=sim-arm-01&limit=1")).items[0].id;
  await page.goto("/workspace/?device=sim-arm-01");
  await expect(page.locator("canvas")).toBeVisible();
  await choose(page, "Object", "orange block");
  await choose(page, "Destination", /^Second shelf/);
  await button(page, "Check only").first().click();
  await expect(page.getByText("This can be done")).toBeVisible();
  expect((await service.api("GET", "tasks?device=sim-arm-01&limit=1")).items[0].id).toBe(last); // a check is not a task
  await button(page, "Run").first().click();
  await expect(page.getByText(/^Completed in/)).toBeVisible({ timeout: 30_000 });

  const objects = (await service.api("GET", "devices/sim-arm-01/state?channels=objects")).objects, shelf = (await service.api("GET", "devices/sim-arm-01/query/locations")).shelf_2;
  const height = objects.orange_block.position.value[2] - shelf.position.value[2];
  expect(Math.abs(height)).toBeLessThan(0.05); // it lies on the shelf in the physics, not only in the message

  await page.getByRole("tab", tab("Replay")).click();
  await page.getByRole("tabpanel").getByRole("button", { name: /^Pick and place/ }).first().click();
  await expect(page.getByText("Recording, not live")).toBeVisible();
  const slider = page.getByRole("slider", { name: "Position in the recording" }), before = Number(await slider.inputValue());
  await expect.poll(async () => Number(await slider.inputValue())).toBeGreaterThan(before);
  await button(page, "Back to live").click();
  await expect(page.getByText("Recording, not live")).toHaveCount(0);
});

test("what cannot be done is refused with the reason, before anything moves", async ({ page, service }) => {
  await service.ready("sim-arm-01");
  await page.goto("/workspace/?device=sim-arm-01");
  await button(page, /^Move to/).click();
  const x = page.getByRole("textbox", { name: "Target x" });
  for (const [axis, value] of [["x", "5000"], ["y", "0"], ["z", "100"]]) await page.getByRole("textbox", { name: `Target ${axis}` }).fill(value!);
  const panel = page.locator("li", { has: x });
  await panel.getByRole("button", { name: "Run" }).click();
  await expect(panel.getByRole("alert").or(panel.getByText("This cannot be done")).first()).toBeVisible();
  await x.fill("not a number");
  await panel.getByRole("button", { name: "Run" }).click();
  await expect(x).toHaveAttribute("aria-invalid", "true");
  expect((await service.api("GET", "tasks?device=sim-arm-01&state=completed")).items.filter((t: { capability: string }) => t.capability === "arm.move_to")).toEqual([]);
});

test("a wish in words becomes steps, and a person decides", async ({ page, service }) => {
  await service.ready("sim-arm-01");
  await page.goto("/workspace/?device=sim-arm-01&tab=ask");
  await page.getByLabel("What should it do?").fill("Find the red box and place it on the second shelf");
  await button(page, "Suggest steps").click();
  const suggestion = page.getByRole("region", { name: "Suggestion" });
  await expect(suggestion.getByText(/Worked in the rehearsal/)).toBeVisible({ timeout: 40_000 });
  const place = async () => (await service.api("GET", "devices/sim-arm-01/state?channels=objects")).objects.red_box.position.value[2];
  const low = await place();
  expect(low).toBeLessThan(0.05); // rehearsed in a copy: the machine itself has not moved
  await button(page, "Approve and run").click();
  await expect(suggestion.getByText(/^Took .*, seen by the camera$/)).toBeVisible({ timeout: 40_000 });
  await expect(suggestion.getByText(/^Approved by admin/)).toBeVisible();
  expect(await place()).toBeGreaterThan(low + 0.05);

  await page.getByLabel("What should it do?").fill("Paint the fence");
  await button(page, "Suggest steps").click();
  await expect(button(page, "Approve and run")).toHaveCount(0);
  await expect(suggestion).toContainText("Paint the fence");
});

test("the camera finds the objects where they are", async ({ page, service }) => {
  await service.ready("sim-arm-01");
  await page.goto("/workspace/?device=sim-arm-01&tab=cameras");
  const table = page.getByRole("tabpanel").getByRole("table");
  await expect(table.getByRole("row")).toHaveCount(5); // four objects and the header
  await expect(page.getByRole("img", { name: /red box/ })).toBeVisible();
  await page.getByRole("switch", { name: "Live" }).click();
  await page.getByRole("switch", { name: "Second opinion from the shape network" }).click();
  await expect(table.getByText(/network: box/).first()).toBeVisible({ timeout: 20_000 });
});

test("the simulated world can be sped up, broken and put back", async ({ page, service }) => {
  await service.ready("sim-arm-01", 1);
  await page.goto("/workspace/?device=sim-arm-01&tab=environment");
  const speed = page.getByRole("radiogroup", { name: "Simulation speed" });
  await speed.getByRole("radio", { name: "10×" }).click();
  await expect(speed.getByRole("radio", { name: "10×" })).toHaveAttribute("aria-checked", "true");
  await expect(page.getByText("10 times real time.")).toBeVisible();

  await choose(page, "Fault", "jam");
  await button(page, "Apply").click();
  await expect(page.getByText(/^Completed/).last()).toBeVisible();
  await page.getByRole("tab", tab("Operate")).click();
  await choose(page, "Object", "blue block");
  await choose(page, "Destination", /^First shelf/);
  await button(page, "Run").first().click();
  await expect(page.getByText("Control was lost").or(page.getByText("It failed"))).toBeVisible({ timeout: 30_000 });

  await page.getByRole("tab", tab("Environment")).click();
  await button(page, "Reset the world").click();
  await expect.poll(async () => (await service.api("GET", "devices/sim-arm-01")).status.health).toBe("ok");
  await service.run("sim-arm-01", "arm.home"); // it works again
});

test("two machines are watched side by side", async ({ page, service }) => {
  await service.ready("sim-arm-01");
  await service.ready("sim-rover-01");
  await page.goto("/workspace/?device=sim-rover-01");
  await choose(page, "Second machine beside it", "Beside sim-arm-01");
  await expect(page.locator("canvas")).toHaveCount(2);
  expect(page.url()).toContain("with=sim-arm-01");
  await choose(page, "Destination", /Station B/i);
  await button(page, "Run").first().click();
  await expect(page.getByText(/^Completed in/)).toBeVisible({ timeout: 40_000 });
  const pose = (await service.api("GET", "devices/sim-rover-01/query/locations")).station_b.position.value, at = (await service.api("GET", "devices/sim-rover-01/state")).base.position.value;
  expect(Math.hypot(at[0] - pose[0], at[1] - pose[1])).toBeLessThan(0.15);
});

test("a robot is driven by hand, and stops when the hand lets go", async ({ page, service, browser, expected }) => {
  expected.push(/^409 POST .*\/start$/); // when somebody else uses it
  await service.ready("sim-rover-01", 1);
  const base = async () => (await service.api("GET", "devices/sim-rover-01/state?channels=base")).base, stands = () => expect.poll(async () => Math.abs((await base()).speed.value) + Math.abs((await base()).turn_rate.value), { timeout: 3_000 }).toBeLessThan(0.03);
  const drives = async () => (await service.api("GET", "tasks?device=sim-rover-01&limit=50")).items.filter((t: { capability: string }) => t.capability === "base.follow_velocity");
  await page.goto("/workspace/?device=sim-rover-01");
  await button(page, /^Drive by hand/).click();
  const pad = page.getByRole("application", { name: "Drive sim-rover-01" }), panel = page.locator("li", { has: pad }), before = await base();
  await expect(panel.getByText("Standing still")).toBeVisible();
  await pad.focus();
  await page.keyboard.down("ArrowUp");
  await expect(panel.getByText("Driving", { exact: true })).toBeVisible();
  await expect.poll(async () => (await base()).speed.value).toBeGreaterThan(0.3);
  await page.waitForTimeout(500);
  await page.keyboard.up("ArrowUp");
  await stands();
  const there = await base(), way = Math.hypot(there.position.value[0] - before.position.value[0], there.position.value[1] - before.position.value[1]);
  expect(way).toBeGreaterThan(0.2);

  // Turning with the pointer goes on with the same task. A window that loses the focus stops the robot, although the button is still down.
  const box = (await pad.boundingBox())!, middle = [box.x + box.width / 2, box.y + box.height / 2] as const;
  await page.mouse.move(...middle);
  await page.mouse.down();
  await page.mouse.move(middle[0] - 60, middle[1], { steps: 4 });
  await expect.poll(async () => (await base()).turn_rate.value).toBeGreaterThan(0.4); // to the left
  await page.evaluate(() => window.dispatchEvent(new Event("blur")));
  await stands();
  await page.mouse.up();
  await service.idle();
  const done = await drives();
  expect(done.map((t: { state: string }) => t.state)).toEqual(["completed"]);
  expect(done[0].result.distance.value).toBeCloseTo(way, 1);
  expect(done[0].result.turned.value).toBeGreaterThan(0.1);
  await expect(panel.getByText("Standing still")).toBeVisible();

  // Somebody else is using the robot: the reason is shown, and nothing waits in the background.
  await service.start("sim-rover-01", "base.navigate_to", { destination: "station_a" });
  await pad.focus();
  await page.keyboard.down("KeyS");
  await expect(panel.getByRole("alert")).toContainText("It does not follow");
  await page.keyboard.up("KeyS");
  expect((await drives()).filter((t: { state: string }) => t.state === "completed").length).toBe(1);
  for (const t of (await service.api("GET", "tasks?device=sim-rover-01&active=true")).items) await service.api("POST", `tasks/${t.id}/cancel`);
  await service.idle();

  const other = await browser.newContext({ baseURL: service.url, storageState: await service.session("viewer") }), theirs = await other.newPage();
  await theirs.goto("/workspace/?device=sim-rover-01");
  await button(theirs, /^Drive by hand/).click();
  await expect(theirs.getByText("Your role can watch, but not run tasks.")).toBeVisible();
  await expect(theirs.getByRole("application")).toHaveAttribute("aria-disabled", "true");
  await other.close();
});

test("a robot on legs is followed on its way, and Studio says when it has fallen", async ({ page, service }) => {
  await service.ready("sim-humanoid-01", 5);
  await page.goto("/workspace/?device=sim-humanoid-01&tab=state");
  await expect(page.getByText("left knee", { exact: true })).toBeVisible();
  await expect(page.locator("dl").filter({ hasText: "posture" })).toContainText("standing");
  await page.getByRole("radio", { name: "Follow" }).click();
  await service.start("sim-humanoid-01", "base.drive", { distance: { value: 1, unit: "m" } });
  await expect(page.locator("dl").filter({ hasText: "posture" })).toContainText("walking");
  await service.idle();
  expect((await service.api("GET", "devices/sim-humanoid-01/state?channels=body")).body.balanced).toBe(true);
  await page.getByRole("tab", { name: "Environment" }).click();
  await page.getByLabel(/^Impulse/).fill("60");
  await button(page, "Shove").click();
  await expect(page.getByText("The robot lies on the floor. Reset the simulation to set it up again.").first()).toBeVisible({ timeout: 15_000 });
  await page.getByRole("tab", { name: "Operate" }).click();
  await choose(page, "Destination", /Station A/i);
  await button(page, "Run").first().click();
  await expect(page.getByText("The robot lies on the floor. Set it up again first.")).toBeVisible();
  await page.getByRole("tab", { name: "Environment" }).click();
  await button(page, "Reset the world").click();
  await expect.poll(async () => (await service.api("GET", "devices/sim-humanoid-01")).status.health).toBe("ok");
  await service.run("sim-humanoid-01", "body.wave", { times: 1 });
});
