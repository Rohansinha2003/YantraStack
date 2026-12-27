import { execFile } from "node:child_process";
import { mkdtemp, rm } from "node:fs/promises";
import { join } from "node:path";
import { promisify } from "node:util";
import { NOBODY, button, choose, expect, heading, root, test, watch } from "./studio.ts";

test("a computer joins with the command that Studio shows", async ({ page, service }) => {
  test.setTimeout(120_000);
  const home = await mkdtemp(join(process.env["YANTRA_TEST_TMP"] ?? "/tmp", "yt-"));
  const yantra = (...args: string[]) => promisify(execFile)(`${root}.venv/bin/yantra`, args, { cwd: root, env: { ...process.env, YANTRA_HOME: home } });
  try {
    await page.goto("/fleet/");
    await expect(page.getByText("No other computer reports to this one")).toBeVisible();
    await button(page, "Add a computer").click();
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByRole("radio", { name: "Watch and stop" })).toBeChecked();
    await dialog.getByRole("radio", { name: "Operate" }).click();
    const [program, ...args] = (await dialog.locator("pre").innerText()).trim().split(/\s+/);
    expect([program, ...args.slice(0, 3), args.at(-1)]).toEqual(["yantra", "fleet", "join", service.url, "operate"]);
    await yantra(...args, "--name", "robot-7");
    await expect(page.getByText("robot-7 has joined")).toBeVisible({ timeout: 20_000 });
    await expect(dialog).toBeHidden();
    await expect(heading(page, "robot-7")).toBeVisible();

    // It is another process on another port, which may go away at any time. Then nobody claims to know more than that.
    await yantra("stop");
    await expect(page.getByText("No contact with this computer")).toBeVisible({ timeout: 40_000 });
    await expect(button(page, "Run a task")).toBeDisabled();
    await button(page, "More actions").click();
    await page.getByRole("menuitem", { name: "Remove from the fleet" }).click();
    await dialog.getByRole("button", { name: "Remove", exact: true }).click();
    await expect(page.getByText("No other computer reports to this one")).toBeVisible();
  } finally {
    await yantra("stop").catch(() => {});
    await rm(home, { recursive: true, force: true });
  }
});

test("a task on another computer is started, watched and stopped from here", async ({ page, member }) => {
  await page.goto(`/fleet/?computer=${member.id}`);
  const machine = page.getByRole("row", { name: /^slow / }), task = page.getByRole("row", { name: /^Pick and place slow/ }).first(), dialog = page.getByRole("dialog");
  await expect(machine).toContainText("Simulated");
  await machine.getByRole("button", { name: "Connect" }).click();
  await expect(machine).toContainText("Online", { timeout: 20_000 });

  await button(page, "Run a task").click();
  await choose(page, "Operation", "Pick and place");
  await dialog.getByRole("button", { name: "Run" }).click();
  await expect(dialog.getByText(/needed|required|missing/i).first()).toBeVisible(); // it says what is missing before anything is sent
  await dialog.getByLabel("Object", { exact: true }).fill("unicorn");
  await dialog.getByLabel("Destination").fill("shelf_1");
  await dialog.getByRole("button", { name: "Run" }).click();
  await expect(page.getByRole("row", { name: /Pick and place on slow/ })).toContainText(/Refused.*unicorn/, { timeout: 20_000 }); // in the words of the other computer

  await button(page, "Run a task").click();
  await choose(page, "Operation", "Pick and place");
  await dialog.getByLabel("Object", { exact: true }).fill("orange_block");
  await dialog.getByLabel("Destination").fill("shelf_1");
  await dialog.getByRole("button", { name: "Run" }).click();
  await expect(task).toContainText("Running", { timeout: 20_000 });

  await button(page, "Stop everything").click();
  await expect(dialog).toContainText("It is not an emergency stop and does not replace one");
  await dialog.getByRole("button", { name: "Stop everything" }).click();
  await expect(page.getByText(`${member.name}: 1 thing stopped`)).toBeVisible({ timeout: 20_000 });
  await expect(task).toContainText("Cancelled", { timeout: 20_000 });
});

test("the owner of a computer has the last word", async ({ page, browser, member, expected }) => {
  expected.push(/^404 GET \/api\/v1\/fleet\/nodes\/\w+$/); // it leaves while this page looks at it
  await page.goto(`/fleet/?computer=${member.id}`);
  await expect(button(page, "Run a task")).toBeVisible();

  const context = await browser.newContext({ storageState: NOBODY }), there = await context.newPage();
  await there.goto(`${member.url}/#code=${member.code}`);
  await expect(heading(there, "Dashboard")).toBeVisible();
  const problems = watch(there);
  await there.getByRole("link", { name: "Fleet" }).click();
  await expect(there.getByText(/^This computer reports to/)).toContainText(member.name);
  await choose(there, "What the other computer may do here", /^Watch$/);
  await expect(there.getByText(/may now watch here/)).toBeVisible();
  for (const name of ["Run a task", "Stop everything"]) await expect(button(page, name)).toHaveCount(0);

  await button(there, "Leave").click();
  await there.getByRole("dialog").getByRole("button", { name: "Leave" }).click();
  await expect(there.getByText(/^This computer reports to/)).toHaveCount(0);
  await expect(heading(page, member.name)).toHaveCount(0);
  expect(problems).toEqual([]);
  await context.close();
});

test.describe("with fewer rights", () => {
  test.use({ role: "viewer" });
  test("a viewer sees the fleet and changes nothing", async ({ page, member }) => {
    await page.goto(`/fleet/?computer=${member.id}`);
    await expect(heading(page, member.name)).toBeVisible();
    await expect(page.getByRole("row", { name: /^uno-1 / })).toBeVisible();
    for (const name of ["Add a computer", "Run a task", "Stop everything", "More actions", "Connect"]) await expect(button(page, name)).toHaveCount(0);
  });
});
