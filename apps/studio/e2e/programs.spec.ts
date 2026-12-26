import { button, choose, expect, heading, test } from "./studio.ts";

test("one application runs on two different robots without a change", async ({ page, service }) => {
  test.setTimeout(120_000);
  await service.ready("sim-arm-01");
  await service.ready("sim-scara-01");
  await page.goto("/apps/?app=pick-and-place");
  await expect(page.getByText(/cannot use the network/)).toBeVisible(); // what it may do is said before it is installed
  await button(page, "Install").click();
  await expect(heading(page, "Start")).toBeVisible();
  for (const [machine, place] of [["sim-arm-01", /^Second shelf|shelf 2/i], ["sim-scara-01", /^Second shelf|shelf 2/i]] as const) {
    await choose(page, "Machine", new RegExp(`^${machine}`));
    const destination = page.getByRole("textbox", { name: "Destination" });
    if (await destination.count()) await destination.fill("shelf_2"); else await choose(page, "Destination", place);
    await button(page, "Start").click();
    const runs = page.getByRole("row", { name: new RegExp(machine) });
    await expect(runs.first()).toContainText("Finished", { timeout: 60_000 });
    const { objects } = await service.api("GET", `devices/${machine}/state?channels=objects`), shelf = (await service.api("GET", `devices/${machine}/query/locations`)).shelf_2.position.value;
    const placed = Object.values<{ position: { value: number[] } }>(objects).filter((o) => Math.abs(o.position.value[2]! - shelf[2]) < 0.04 && Math.abs(o.position.value[1]! - shelf[1]) < 0.05);
    expect(placed.length, `something lies on the shelf of ${machine}`).toBe(1);
  }
  const versions = (await service.api("GET", "apps/pick-and-place")).runs.map((r: { version: string; outcome: string }) => `${r.version} ${r.outcome}`);
  expect(new Set(versions).size).toBe(1); // the same version, finished twice

  await button(page, "Remove").click();
  await page.getByRole("dialog").getByRole("button", { name: "Remove" }).click();
  await expect(page.getByText("The application was removed")).toBeVisible();
});

test("a running application shows what it uses, and can be stopped", async ({ page, service }) => {
  await service.ready("uno-1");
  await page.goto("/apps/?app=sensor-monitor");
  await button(page, "Install").click();
  await choose(page, "Machine", /^uno-1/);
  await button(page, "Start").click();
  await expect(page.getByRole("meter", { name: "Memory" })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByRole("log")).toContainText(/\d/);
  await button(page, "Stop").click();
  await expect(page.getByRole("row", { name: /uno-1/ }).first()).toContainText("Stopped", { timeout: 20_000 });
  await service.api("DELETE", "apps/sensor-monitor");
});

test("a program is written and run, and the line that fails is shown", async ({ page, service, expected }) => {
  expected.push(/^404 GET \/api\/v1\/apps\/console-admin$/); // before its first run there is no such application
  await service.ready("uno-1");
  await page.goto("/console/");
  const editor = page.getByRole("textbox", { name: "Program" }), output = page.getByRole("log");
  const write = async (text: string) => { await editor.click(); await page.keyboard.press("ControlOrMeta+a"); await page.keyboard.insertText(text); };
  await choose(page, "Machine for the program", /^uno-1/);
  await write('from yantrastack import App\n\napp = App()\napp.log("sum", total=1 + 2)\nraise ValueError("on purpose")\n');
  await button(page, "Run").click();
  await expect(output).toContainText("on purpose", { timeout: 30_000 });
  await expect(output).toContainText('"total":3');
  await expect(page.locator(".cm-wrong, .cm-mark-line, [class*=wrong]").first()).toBeVisible();

  await choose(page, "Load an example", /^See a refusal/);
  await expect(editor).toContainText("robot");
});

for (const example of ["read_sensors", "pick_and_place", "drive_a_round", "see_a_refusal", "clear_the_table"]) {
  test(`the example ${example} runs as it is`, async ({ page, service, expected }) => {
    expected.push(/^404 GET \/api\/v1\/apps\/console-admin$/);
    for (const d of ["uno-1", "sim-arm-01", "sim-rover-01"]) await service.ready(d);
    await page.goto("/console/");
    await choose(page, "Load an example", new RegExp(`^${example.replaceAll("_", " ")}`, "i"));
    await button(page, "Run").click();
    const section = page.getByRole("region", { name: "Output" });
    await expect(section.getByRole("banner").or(section.locator("header"))).toContainText("Finished", { timeout: 55_000 });
  });
}

test("every operation of the interface can be tried, and events and the log can be read", async ({ page, service }) => {
  await page.goto("/console/?tab=api");
  await page.getByRole("textbox", { name: "Search the API" }).fill("system status");
  await page.getByRole("textbox", { name: "Search the API" }).fill("");
  await page.getByRole("navigation", { name: "Operations of the API" }).getByRole("button", { name: /List devices|Devices/i }).first().click();
  await button(page, "Send").click();
  const reply = page.getByRole("region", { name: "Reply" });
  await expect(reply).toContainText("200");
  await expect(reply).toContainText("sim-arm-01");
  const operations = Object.values<object>((await service.api("GET", "openapi.json")).paths).reduce((n: number, p) => n + Object.keys(p).length, 0);
  await expect(page.getByRole("navigation", { name: "Operations of the API" }).getByRole("listitem")).toHaveCount(operations);

  await page.getByRole("tab", { name: "Events" }).click();
  await choose(page, "About", "Runtime");
  await expect(page.getByText(/^The runtime started/).first()).toBeVisible();
  await page.getByRole("tab", { name: "Runtime log" }).click();
  await expect(page.getByRole("table").getByRole("row").nth(1)).toBeVisible();
  await choose(page, "Least level", "Errors only");
  await page.getByRole("tab", { name: "Examples" }).click();
  await page.getByRole("radio", { name: "C++" }).click();
  await expect(page.locator("pre").filter({ hasText: "#include" }).first()).toBeVisible();
});
