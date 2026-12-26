import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { ended, lastRun, parse } from "@/components/apps/output";
import { fits } from "@/components/apps/start";
import { freeName } from "@/components/device/add";
import { operations, sample, snippets, type Document } from "@/lib/openapi";
import { condition, kindOf, owner, permission, sentence, title, type Device } from "@/lib/words";

const device = (d: object) => ({ id: "arm", driver: "sim-arm", interfaces: ["RoboticArm"], capabilities: [], config: {}, descriptor: null, link: "online", status: { health: "ok" }, fault: null, ...d }) as unknown as Device;

describe("words", () => {
  it("name operations, people and permissions", () => {
    expect(title("arm.pick_and_place")).toBe("Pick and place");
    expect([owner("user:admin"), owner("app:pick-and-place"), owner("app:console-admin")]).toEqual(["admin", "App pick-and-place", "The console program of admin"]);
    expect([permission("devices.read"), permission("tasks.run:arm.home"), permission("something.new")]).toEqual(["Read devices, sensors and cameras", 'Run "Home" (arm.home)', "something.new"]);
  });
  it("tell what happened, and why", () => {
    const say = (topic: string, data: object) => sentence({ topic, severity: "info", source: "arm", data: data as Record<string, unknown> });
    expect(say("task.state", { capability: "arm.home", device: "arm", from: "running", to: "failed", error: { message: "The way is blocked." } })).toBe("Home on arm failed: The way is blocked.");
    expect(say("app.state", { app: "console-admin", state: "failed" })).toBe("The console program of admin ended with an error");
    expect(say("device.state", { device: "arm", link: "faulted", fault: { message: "The driver stopped." } })).toBe("arm has a fault: The driver stopped.");
    expect(say("something.else", {})).toBe("something.else from arm");
  });
  it("show the most important condition of a machine", () => {
    expect(condition(device({}))).toMatchObject({ text: "Online", tone: "good" });
    expect(condition(device({ link: "faulted", fault: { message: "No answer." } }))).toMatchObject({ text: "Fault", tone: "crit", detail: "No answer." });
    expect(condition(device({ status: { health: "warning", message: "Battery low" } }))).toMatchObject({ text: "Attention", tone: "warn", detail: "Battery low" });
    expect(condition(device({ link: "something new" })).text).toBe("something new");
    expect([kindOf(device({ config: { model: "scara" } })), kindOf(device({ interfaces: ["Sensor"] })), kindOf(device({ interfaces: ["MobileBase", "Camera"] }))]).toEqual(["scara", "board", "rover"]);
    const legs = [{ name: "body.stand" }];
    expect([kindOf(device({ interfaces: ["MobileBase"], capabilities: legs })), kindOf(device({ interfaces: ["MobileBase"], config: { model: "quadruped" }, link: "offline" })), kindOf(device({ interfaces: ["MobileBase", "HumanoidRobot"], capabilities: legs }))]).toEqual(["quadruped", "quadruped", "humanoid"]);
    expect(["computer", "virtual-pi", "spinner"].map((driver) => kindOf(device({ driver, interfaces: ["Sensor"] })))).toEqual(["computer", "computer", "board"]);
  });
  it("find a free name", () => {
    expect([freeName("sim-arm", []), freeName("sim-arm", ["sim-arm-1", "sim-arm-2"]), freeName("My Arm!", []), freeName("…", [])]).toEqual(["sim-arm-1", "sim-arm-3", "my-arm-1", "machine-1"]);
  });
});

describe("what a machine must have for an application", () => {
  const needs = { capabilities: ["arm.pick_and_place"], interfaces: ["RoboticArm"] }, can = [{ name: "arm.pick_and_place" }];
  it("is certain once it was connected, and possible before", () => {
    expect(fits(device({ capabilities: can }), needs)).toBe("yes");
    expect(fits(device({ link: "offline" }), needs, ["arm.*", "gripper.*"])).toBe("maybe");
    expect(fits(device({ link: "offline" }), needs, ["armchair.*"])).toBe("no");
    expect(fits(device({ link: "online" }), needs, ["arm.*"])).toBe("no");
    expect(fits(device({ interfaces: ["Sensor"], capabilities: can }), needs)).toBe("no");
  });
});

describe("the output of programs", () => {
  const raw = ["2026-12-26T08:00:00.000Z --- run_1 started by user:admin", "2026-12-26T08:00:01.000Z   hello", '2026-12-26T08:00:02.000Z   {"message": "warm", "value": 71}', "2026-12-26T08:01:00.000Z --- run_2 started by user:eva", '2026-12-26T08:01:01.000Z !   File "/x/console/console-eva/main.py", line 7, in <module>', '2026-12-26T08:01:01.000Z ! {broken'];
  it("is split into time, text, fields and lines of the program", () => {
    const lines = raw.map(parse);
    expect(lines.map((l) => l.kind)).toEqual(["start", "out", "out", "start", "error", "error"]);
    expect(lines[0]!.text).toBe("Started by admin");
    expect(lines[1]).toMatchObject({ at: "2026-12-26T08:00:01.000Z", text: "hello", fields: null, jump: null });
    expect(lines[2]).toMatchObject({ text: "warm", fields: { value: 71 } });
    expect(lines[4]!.jump).toBe(7);
    expect(lastRun(lines)).toHaveLength(2);
    expect(parse("no time at all")).toMatchObject({ at: "", text: "no time at all" });
  });
  it("tells how a run ended", () => {
    expect(ended({ outcome: "completed", details: {} as never })).toEqual({ text: "Finished", tone: "good" });
    expect(ended({ outcome: "failed", details: { exit: { text: "exited with code 1" } } as never })).toEqual({ text: "Exited with code 1", tone: "crit" });
    expect(ended({ outcome: null, details: {} as never }).text).toBe("Running");
  });
});

describe("the API explorer", () => {
  const doc = JSON.parse(readFileSync("../../packages/protocols/openapi.json", "utf8")) as Document, all = operations(doc);
  it("offers every operation of the real description, each with a name", () => {
    expect(all.length).toBeGreaterThan(80);
    expect(new Set(all.map((o) => o.id)).size).toBe(all.length);
    expect(all.filter((o) => !o.about || /^[a-z]/.test(o.about))).toEqual([]);
  });
  it("prepares a body with everything that is required", () => {
    const start = all.find((o) => o.path === "/api/v1/tasks/run")!, body = sample(start.body!, doc.components.schemas) as Record<string, unknown>;
    expect(body).toMatchObject({ device: "", capability: "", args: {}, simulation: false, on_busy: "queue" });
    for (const op of all.filter((o) => o.body)) expect(() => JSON.stringify(sample(op.body!, doc.components.schemas))).not.toThrow();
  });
  it("writes the same request for a terminal and for programs, with quotes that hold", () => {
    const [shell, ts, py] = snippets({ method: "POST", address: "/api/v1/tasks/run", path: "/api/v1/tasks/run", values: {}, query: {}, body: '{"note": "it\'s here"}' }, "http://127.0.0.1:1") as unknown as [{ code: string }, { code: string }, { code: string }];
    expect(shell.code).toContain(`-d '{"note":"it'\\''s here"}'`);
    expect(ts.code).toContain('yantra.post("/api/v1/tasks/run", { body: {"note":"it\'s here"} })');
    expect(py.code).toContain(String.raw`json.loads("{\"note\":\"it's here\"}")`);
  });
});
