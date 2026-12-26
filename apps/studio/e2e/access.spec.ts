import { alert, button, choose, expect, heading, NOBODY, test, watch } from "./studio.ts";

test.describe("nobody is signed in", () => {
  test.use({ role: null });

  test("a person signs in with a password, and out again", async ({ page, service, expected }) => {
    expected.push(/^401 GET /, /^401 POST \/api\/v1\/auth\/login$/); // nothing is answered before signing in and after signing out
    await page.goto("/devices/");
    await expect(heading(page, "Sign in to this computer")).toBeVisible();
    await page.getByLabel("Name").fill("operator");
    await page.getByLabel("Password").fill("not the password");
    await button(page, "Sign in").click();
    await expect(alert(page)).toContainText("name or the password");
    await page.getByLabel("Password").fill(service.password);
    await button(page, "Sign in").click();
    await expect(heading(page, "Devices")).toBeVisible(); // the page that was asked for
    await button(page, "Account: operator").click();
    await page.getByRole("menuitem", { name: "Sign out" }).click();
    await expect(heading(page, "Sign in to this computer")).toBeVisible();
    await page.goto("/tasks/");
    await expect(heading(page, "Sign in to this computer")).toBeVisible();
  });

  test("a one-time link signs in once and leaves no code in the address", async ({ page, service, browser, expected }) => {
    expected.push(/^401 GET \/api\/v1\/auth\/me$/);
    const { code } = await service.ask("code");
    await page.goto(`/#code=${code}`);
    await expect(heading(page, "Dashboard")).toBeVisible();
    expect(page.url()).toBe(`${service.url}/`);
    const second = await browser.newPage(), problems = watch(second);
    await second.goto(`${service.url}/#code=${code}`);
    await expect(alert(second)).toContainText("already used");
    await expect(heading(second, "Sign in to this computer")).toBeVisible();
    expect(problems.filter((p) => !/^401 (GET|POST) \/api\/v1\/auth\/(me|code)$/.test(p))).toEqual([]);
    await second.close();
  });
});

test.describe("a viewer", () => {
  test.use({ role: "viewer" });

  test("sees everything, but finds nothing to change it with", async ({ page, service }) => {
    await service.ready("sim-arm-01");
    await page.goto("/devices/?device=sim-arm-01");
    await expect(heading(page, "sim-arm-01")).toBeVisible();
    for (const name of ["Connect", "Disconnect", "Add a machine", "More actions"]) await expect(button(page, name)).toHaveCount(0);
    await page.goto("/workspace/?device=sim-arm-01");
    await expect(page.getByText("Your role can watch, but not run tasks.")).toBeVisible();
    await expect(button(page, "Run")).toBeDisabled();
    await page.getByRole("tab", { name: "Environment" }).click();
    await expect(button(page, "Reset the world")).toBeDisabled();
    await page.goto("/console/");
    await expect(page.getByText("Only administrators can run programs")).toBeVisible();
    await expect(button(page, "Run")).toBeDisabled();
    await page.goto("/apps/");
    await expect(button(page, "Install")).toBeDisabled();
    await page.goto("/settings/?tab=backup");
    await expect(page.getByText("Only administrators can see this")).toBeVisible();
    await page.goto("/settings/?tab=safety");
    await expect(heading(page, "Physical motion")).toBeVisible();
    await expect(button(page, "Turn on")).toHaveCount(0);
    await page.goto("/settings/?tab=security");
    await expect(heading(page, "Your sessions and API tokens")).toBeVisible();
    await expect(heading(page, "People")).toHaveCount(0);
  });

  test("is refused by the service as well, whatever the page shows", async ({ page, service }) => {
    await page.goto("/");
    await expect(heading(page, "Dashboard")).toBeVisible();
    const send = (method: string, path: string, body: object) => page.context().request.fetch(`${service.url}/api/v1/${path}`, { method, data: body, headers: { origin: service.url } }).then((r) => r.status());
    expect(await send("POST", "tasks/run", { device: "sim-arm-01", capability: "arm.home", args: {}, simulation: true })).toBe(403);
    expect(await send("PUT", "settings/safety.allow_physical_motion", { value: true })).toBe(403);
    expect(await send("POST", "users", { name: "eve", password: "long enough to pass", role: "admin" })).toBe(403);
  });
});

test.describe("an operator", () => {
  test.use({ role: "operator" });

  test("runs machines, but does not decide who may, or what is installed", async ({ page, service }) => {
    await service.api("POST", "devices/uno-1/disconnect");
    await page.goto("/devices/?device=uno-1");
    await button(page, "Connect").click();
    await expect(button(page, "Disconnect")).toBeVisible();
    await expect(button(page, "Add a machine")).toHaveCount(0);
    await page.goto("/settings/?tab=safety");
    await expect(heading(page, "Physical motion")).toBeVisible();
    await expect(button(page, "Turn on")).toHaveCount(0);
    await expect(page.getByLabel("Longest time a machine stays armed")).toBeDisabled();
    await page.goto("/settings/?tab=security");
    await button(page, "Create a token").click();
    await page.getByRole("combobox", { name: "Role" }).click();
    await expect(page.getByRole("option")).toHaveCount(2); // never a stronger role than one's own
  });
});

test("an administrator adds a person, who can then sign in, and locks them out", async ({ page, service, browser }) => {
  await page.goto("/settings/?tab=security");
  await button(page, "Add a person").click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Name").fill("mira");
  await choose(page, "Role", /^Operator/);
  await dialog.getByLabel("Password").fill("too short");
  await expect(dialog.getByText("At least 10 characters")).toBeVisible();
  await expect(dialog.getByRole("button", { name: "Add", exact: true })).toBeDisabled();
  await dialog.getByLabel("Password").fill("a long enough password");
  await dialog.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByText("mira can sign in now")).toBeVisible();

  const context = await browser.newContext({ baseURL: service.url, storageState: NOBODY }), theirs = await context.newPage();
  await theirs.goto("/");
  await theirs.getByLabel("Name").fill("mira");
  await theirs.getByLabel("Password").fill("a long enough password");
  await theirs.getByRole("button", { name: "Sign in" }).click();
  await expect(heading(theirs, "Dashboard")).toBeVisible();

  await button(page, "Actions for mira").click();
  await page.getByRole("menuitem", { name: "Lock" }).click();
  await expect(page.getByRole("row", { name: /mira/ }).first()).toContainText("Locked");
  await theirs.reload();
  await expect(heading(theirs, "Sign in to this computer")).toBeVisible();
  await context.close();

  await button(page, "Actions for mira").click();
  await page.getByRole("menuitem", { name: "Remove" }).click();
  await button(page, "Remove").click();
  await expect(page.getByText("mira was removed")).toBeVisible();
  await expect(page.getByRole("cell", { name: "Removed a person" }).first()).toBeVisible(); // in the audit log
});

test("a token works for a program until it is ended", async ({ page, service }) => {
  await page.goto("/settings/?tab=security");
  await button(page, "Create a token").click();
  await page.getByLabel("What it is for").fill("Wall display");
  await button(page, "Create").click();
  await expect(heading(page, "Copy the token now")).toBeVisible();
  const token = (await page.getByRole("dialog").locator("pre, code").first().innerText()).trim();
  const ask = () => fetch(`${service.url}/api/v1/devices`, { headers: { authorization: `Bearer ${token}` } }).then((r) => r.status);
  expect(await ask()).toBe(200);
  await button(page, "Done").click();
  const row = page.locator("section", { has: heading(page, "Your sessions and API tokens") }).getByRole("row", { name: /Wall display/ });
  await expect(row).toContainText("Viewer");
  await row.getByRole("button", { name: "End" }).click();
  await expect(row).toHaveCount(0);
  expect(await ask()).toBe(401);
});
