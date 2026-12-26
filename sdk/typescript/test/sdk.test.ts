import { execFile } from "node:child_process";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import { afterAll, beforeAll, describe, expect, test } from "vitest";
import { convert, degrees, DeviceUnavailable, InvalidArguments, millimetres, PermissionDenied, SafetyRefused, Yantra, type StateMessage, type StreamStatus } from "../src/index.ts";
import { start, type Server } from "./server.ts";

let server: Server;
let yantra: Yantra;
beforeAll(async () => {
  server = await start();
  yantra = new Yantra({ url: server.url, token: server.tokens.operator });
}, 60_000);
afterAll(async () => { yantra?.close(); await server?.stop(); }, 30_000);

const until = async (condition: () => boolean, ms = 10_000) => {
  const end = Date.now() + ms;
  while (!condition()) {
    if (Date.now() > end) throw new Error("Timed out waiting for a condition.");
    await new Promise((done) => setTimeout(done, 10));
  }
};

describe("a robot", () => {
  test("the example of the documentation: connect, plan, run", async () => {
    const robot = await yantra.connect("arm");
    expect([robot.simulated, robot.interfaces.includes("RoboticArm")]).toEqual([true, true]);
    const task = robot.tasks.pickAndPlace!({ object_id: "orange_block", destination: "shelf_2" });
    const plan = await task.plan();
    expect(plan.valid, plan.reason).toBe(true);
    expect(plan.basis).not.toBe("");
    const seen: number[] = [];
    const result = await task.run({ simulation: true, onProgress: (p) => seen.push(p) });
    expect(result).toMatchObject({ state: "completed", ok: true, simulated: true, error: null });
    expect(seen.length).toBeGreaterThan(1);
    expect((await robot.read("objects"))["objects"].orange_block.at).toBe("shelf_2");
  });

  test("the same names as in Python also work", async () => {
    const robot = await yantra.connect("arm");
    const task = robot.tasks.pick_and_place!({ object_id: "unicorn", destination: "shelf_1" });
    const plan = await task.plan();
    expect([plan.valid, plan.issues[0]?.code]).toEqual([false, "UNKNOWN_OBJECT"]);
    expect(() => robot.tasks.fly!()).toThrow(/cannot do fly/);
    expect(robot.describe("arm.pick_and_place").physical_motion).toBe(true);
  });

  test("refusals are typed", async () => {
    const robot = await yantra.connect("arm");
    await expect(robot.tasks.create("arm.home").run({ simulation: false })).rejects.toBeInstanceOf(SafetyRefused);
    await expect(yantra.connect("nothing")).rejects.toBeInstanceOf(DeviceUnavailable);
    const wrong = robot.tasks.create("arm.move_to", { target: { value: [100, 0, 200], unit: "mm", frame: "world" } });
    await expect(wrong.plan()).rejects.toMatchObject({ code: "UNIT_MISMATCH" });
    await expect(wrong.plan()).rejects.toBeInstanceOf(InvalidArguments);
  });

  test("a task can be stopped from outside", async () => {
    const robot = await yantra.connect("slow");
    const stop = new AbortController();
    const result = await robot.tasks.pickAndPlace!({ object_id: "red_box", destination: "shelf_1" }).run({ signal: stop.signal, onProgress: (p) => { if (p > 0.05) stop.abort(); } });
    expect(result.state).toBe("cancelled");
  }, 30_000);

  test("queries and reservations", async () => {
    const robot = await yantra.connect("arm");
    expect(Object.keys(await robot.query("locations"))).toContain("shelf_1");
    await robot.lease(5);
    const other = await new Yantra({ url: server.url, token: server.tokens.admin }).connect("arm");
    await expect(other.tasks.create("arm.home", {}, { on_busy: "reject" }).run()).rejects.toMatchObject({ code: "RESOURCE_LEASED" });
    await robot.release();
  });
});

describe("steering", () => {
  test("a stream of set-points moves the arm, and silence ends it", async () => {
    const robot = await yantra.connect("slow");
    const at = async () => (await robot.read("joints"))["joints"] as Record<string, { value: number; unit: string }>;
    const start = await at();
    const task = await robot.tasks.create("arm.follow_joints", { linger: { value: 0.5, unit: "s" } }).start();
    const refusals: string[] = [];
    task.onRefused((e) => refusals.push(e.code));
    const aim = (turn: number) => Object.fromEntries(Object.entries(start).map(([j, q], i) => [j, { value: q.value + (i === 0 ? turn : 0), unit: q.unit }]));
    let sent = 0;
    for (let i = 0; i <= 60; i++) {
      if (task.steer(aim(0.2 * i / 60))) sent++;
      await new Promise((done) => setTimeout(done, 15));
    }
    expect(refusals).toEqual([]);
    const wrong = { ...aim(0.2), [Object.keys(start)[0]!]: { value: 10, unit: "deg" } };
    task.steer(wrong);
    await until(() => refusals.length > 0);
    expect(refusals).toEqual(["UNIT_MISMATCH"]);
    const result = await task.wait();
    expect([result.state, result.data.updates]).toEqual(["completed", sent]);
    expect(sent).toBeGreaterThan(40);
    const first = Object.keys(start)[0]!;
    expect((await at())[first]!.value).toBeCloseTo(start[first]!.value + 0.2, 2);
    expect(() => task.steer(aim(0))).toThrow(/Start it first/);
  }, 30_000);
});

describe("live data", () => {
  test("state and events over one connection", async () => {
    const robot = await yantra.connect("arm");
    const states: StateMessage[] = [], topics: string[] = [];
    const stops = [robot.watch((s) => states.push(s), { hz: 30, channels: ["tool"] }), yantra.stream.subscribe({ what: "events", topic: "task.*" }, (e) => topics.push(e.topic))];
    await until(() => states.length > 3);
    expect(Object.keys(states[0]!.channels)).toEqual(["tool"]);
    await robot.tasks.create("arm.home").run();
    await until(() => topics.includes("task.state"));
    for (const stop of stops) stop();
    const count = states.length;
    await new Promise((done) => setTimeout(done, 200));
    expect(states.length - count).toBeLessThan(3);
  });

  test("an error reaches the subscription it belongs to", async () => {
    const code = await new Promise((done) => yantra.stream.subscribe({ what: "device", device: "nothing" }, () => {}, (e) => done(e.code)));
    expect(code).toBe("UNKNOWN_DEVICE");
  });

  test("it continues when the runtime comes back", async () => {
    const own = new Yantra({ url: server.url, token: server.tokens.operator });
    await own.connect("uno-1");
    const seen: StreamStatus[] = [], states: StateMessage[] = [];
    own.stream.onStatus((s) => seen.push(s));
    own.stream.subscribe({ what: "device", device: "uno-1", hz: 10 }, (s) => states.push(s));
    await until(() => states.length > 1);
    await server.ask("kill-runtime");
    await until(() => own.stream.status === "no-runtime");
    await expect(own.get("/api/v1/devices")).rejects.toMatchObject({ code: "RUNTIME_UNREACHABLE", status: 503 });
    await server.ask("start-runtime");
    await until(() => own.stream.status === "online");
    await own.connect("uno-1");
    const count = states.length;
    await until(() => states.length > count + 1);
    expect(seen).toEqual(["idle", "connecting", "online", "no-runtime", "online"].slice(seen[0] === "idle" ? 0 : 1));
    own.close();
  }, 30_000);
});

describe("requests", () => {
  test("roles are enforced", async () => {
    const viewer = new Yantra({ url: server.url, token: server.tokens.viewer });
    expect((await viewer.get("/api/v1/devices")).length).toBe(3);
    await expect(viewer.post("/api/v1/tasks/run", { body: { device: "arm", capability: "arm.home", simulation: true, args: {}, timeout_s: 5, on_busy: "queue" } })).rejects.toBeInstanceOf(PermissionDenied);
    await expect(new Yantra({ url: server.url, token: "wrong" }).get("/api/v1/devices")).rejects.toMatchObject({ code: "UNAUTHENTICATED", status: 401 });
    const locked = new Yantra({ url: server.url, token: "wrong" });
    const status = new Promise((done) => locked.stream.onStatus((s) => { if (s === "signed-out") done(s); }));
    locked.stream.subscribe({ what: "system" }, () => {});
    expect(await status).toBe("signed-out");
  });

  test("a service that is not there is named", async () => {
    await expect(new Yantra({ url: "http://127.0.0.1:9" }).get("/healthz")).rejects.toMatchObject({ code: "SERVICE_UNREACHABLE", status: 0 });
  });

  test("a request in words", async () => {
    const p = await yantra.post("/api/v1/ai/proposals", { body: { device: "arm", text: "put the red box on the first shelf", provider: "" } });
    expect([p.state, p.steps[0]?.capability]).toEqual(["ready", "arm.pick_and_place"]);
  });
});

test("units are converted on purpose and never mixed", () => {
  expect(convert(millimetres([300, 0, 20], "world"), "m")).toEqual({ value: [0.3, 0, 0.02], unit: "m", frame: "world" });
  expect(convert(degrees(180), "rad").value).toBeCloseTo(Math.PI, 12);
  expect(() => convert(degrees(1), "m")).toThrow(InvalidArguments);
});

test("the examples run", async () => {
  const run = async (name: string, ...args: string[]) => (await promisify(execFile)(process.execPath, [`examples/${name}.ts`, ...args], { cwd: fileURLToPath(new URL("..", import.meta.url)), env: { ...process.env, YANTRA_URL: server.url, YANTRA_TOKEN: server.tokens.operator } })).stdout;
  expect(await run("pick-and-place", "arm", "blue_block", "shelf_1")).toMatch(/completed \(simulation\)/);
  expect(await run("sensors", "uno-1", "2")).toMatch(/temperature: [\d.-]+ degC \(uncalibrated\)/);
});
