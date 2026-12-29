import { spawn, type ChildProcess } from "node:child_process";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import { expect, request, test as base, type APIRequestContext, type Page } from "@playwright/test";

export { expect };
export type Role = "admin" | "operator" | "viewer";
type Session = Awaited<ReturnType<APIRequestContext["storageState"]>>;
type Method = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

export const root = fileURLToPath(new URL("../../../", import.meta.url));

/** A real YantraStack with the Studio that was built last. Nothing in it is replaced by a stand-in. */
export class Service {
  readonly #sessions = new Map<Role, Promise<Session>>();
  private constructor(readonly url: string, readonly password: string, private readonly tokens: Record<Role, string>, private readonly process: ChildProcess, private readonly next: () => Promise<Record<string, string>>) {}

  static async start(): Promise<Service> {
    const child = spawn(`${root}.venv/bin/python`, ["tests/serve.py", "--virtual", "--studio", `${root}apps/studio/out`], { cwd: root, stdio: ["pipe", "pipe", "inherit"] });
    const lines = createInterface(child.stdout)[Symbol.asyncIterator]();
    const next = async () => {
      const { value, done } = await lines.next();
      if (done) throw new Error("The test service has ended.");
      return JSON.parse(value);
    };
    const about = await next();
    return new Service(about.url, about.password, about.tokens, child, next);
  }
  stop = () => new Promise<void>((done) => { this.process.once("exit", () => done()); this.process.stdin!.end(); });

  /** Kills or starts the runtime behind the service, makes a new one-time code, or lets a second computer report to this one. */
  async ask(what: "kill-runtime" | "start-runtime" | "code" | `add-computer ${"watch" | "stop" | "operate"}` | "remove-computer"): Promise<Record<string, string>> {
    this.process.stdin!.write(`${what}\n`);
    return this.next();
  }
  /** Signing in is limited, so every role does it once. */
  session(role: Role): Promise<Session> {
    const made = this.#sessions.get(role) ?? (async () => {
      const context = await request.newContext({ baseURL: this.url }), r = await context.post("/api/v1/auth/login", { data: { name: role, password: this.password } });
      if (!r.ok()) throw new Error(`${role} could not sign in: ${await r.text()}`);
      return context.storageState();
    })();
    this.#sessions.set(role, made);
    return made;
  }
  /** What a program with a token sees, to compare it with what Studio shows. */
  async api<T = any>(method: Method, path: string, body?: unknown, role: Role = "admin"): Promise<T> {
    const r = await fetch(`${this.url}/api/v1/${path}`, { method, headers: { authorization: `Bearer ${this.tokens[role]}`, ...(body === undefined ? {} : { "content-type": "application/json" }) }, ...(body === undefined ? {} : { body: JSON.stringify(body) }) });
    const answer = await r.text();
    if (!r.ok) throw new Error(`${method} ${path}: ${r.status} ${answer}`);
    return JSON.parse(answer || "null");
  }
  /** Starts a task and leaves it running. */
  start = (device: string, capability: string, args: Record<string, unknown> = {}) => this.api("POST", "tasks/run", { device, capability, args, simulation: true });
  /** Runs a task to its end. */
  async run(device: string, capability: string, args: Record<string, unknown> = {}) {
    let task = await this.start(device, capability, args);
    while (!task.finished_at) { await new Promise((next) => setTimeout(next, 40)); task = await this.api("GET", `tasks/${task.id}`); }
    return task;
  }
  idle = () => expect.poll(async () => (await this.api("GET", "tasks?active=true")).items.length, { timeout: 20_000 }).toBe(0);
  /** Connects a simulated machine, puts its world back and sets its speed. */
  async ready(device: string, speed = 10): Promise<void> {
    const d = await this.api("GET", `devices/${device}`);
    if (d.link !== "online") await this.api("POST", `devices/${device}/connect`);
    for (const t of (await this.api("GET", `tasks?device=${device}&active=true`)).items) await this.api("POST", `tasks/${t.id}/cancel`).catch(() => {});
    await this.idle();
    if (!d.interfaces.some((i: string) => i === "RoboticArm" || i === "MobileBase")) return;
    await this.run(device, "sim.reset");
    await this.run(device, "sim.set_speed", { speed });
  }
}

/** Another computer that reports to this one. It has three simulated machines, none of them connected. */
export interface Member { id: string; name: string; url: string; code: string }
interface Tools {
  member: Member;
  /** Who is signed in, or nobody. */
  role: Role | null;
  /** Browser problems that a test causes on purpose. Any other one fails the test. */
  expected: RegExp[];
}
export const test = base.extend<Tools, { service: Service }>({
  role: ["admin", { option: true }],
  service: [async ({}, use) => { const s = await Service.start(); await use(s); await s.stop(); }, { scope: "worker", timeout: 60_000 }], // eslint-disable-line no-empty-pattern
  baseURL: async ({ service }, use) => use(service.url),
  storageState: async ({ service, role }, use) => use(role ? await service.session(role) : NOBODY),
  expected: async ({}, use) => use([]), // eslint-disable-line no-empty-pattern
  member: async ({ service }, use) => {
    const about = await service.ask("add-computer operate"), find = async () => (await service.api("GET", "fleet/nodes")).find((n: { name: string; devices: number }) => n.name === about["name"] && n.devices);
    await expect.poll(find).toBeTruthy();
    const { id } = await find();
    await use({ ...about, id } as Member);
    await service.ask("remove-computer");
    await service.api("DELETE", `fleet/nodes/${id}`).catch(() => {}); // it may have left by itself
  },
  page: async ({ page, expected }, use) => {
    const problems = watch(page);
    await use(page);
    expect(problems.filter((p) => !expected.some((e) => e.test(p))), "problems in the browser").toEqual([]);
  },
});

/** For a second person in another browser. Without it, a new context is signed in like the first one. */
export const NOBODY = { cookies: [], origins: [] };

/** Known and harmless: refused requests are listed by their address below, react-three-fiber 9 still uses a class that three.js renamed, and WebKit mentions a protection that only pages with shared memory need. */
const KNOWN = /Failed to load resource|GPU stall|WebSocket connection to|THREE\.Clock|not cross-origin isolated/;
/** Errors of scripts, warnings, and requests that were refused. */
export function watch(page: Page): string[] {
  const problems: string[] = [];
  page.on("console", (m) => { if (["error", "warning"].includes(m.type()) && !KNOWN.test(m.text())) problems.push(`${m.type()}: ${m.text()}`); });
  page.on("response", (r) => { if (r.status() >= 400) problems.push(`${r.status()} ${r.request().method()} ${new URL(r.url()).pathname}`); });
  page.on("pageerror", (e) => problems.push(`page error: ${e.message}`));
  return problems;
}

/** Opens a list and takes one of its choices. */
export async function choose(page: Page, label: string | RegExp, option: string | RegExp): Promise<void> {
  await page.getByRole("combobox", { name: label }).click();
  await page.getByRole("option", { name: option }).click();
}
/** A message of Studio. Next.js has an empty alert of its own, which announces page changes. */
export const alert = (page: Page) => page.getByRole("alert").filter({ hasText: /\S/ });
export const heading = (page: Page, name: string | RegExp) => page.getByRole("heading", { name, exact: typeof name === "string" });
export const button = (page: Page, name: string | RegExp) => page.getByRole("button", { name, exact: typeof name === "string" });
