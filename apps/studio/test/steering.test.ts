import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Result, Task, YantraError } from "@yantrastack/sdk";
import { isDriveKey, Steering, stickOf, velocity, type Steered } from "@/lib/steering";

const STILL = { speed: { value: 0, unit: "m/s" } }, FORWARD = { speed: { value: 0.4, unit: "m/s" } }, BACK = { speed: { value: -0.2, unit: "m/s" } };

/** A task that remembers what it was sent. */
class Fake {
  id: string | null = null;
  robot = { simulated: true };
  sent: unknown[] = [];
  connected = true;
  refuse: (e: YantraError) => void = () => {};
  end: (result: Partial<Result>) => void = () => {};
  started: () => void = () => {};
  constructor(private readonly slow = false, private readonly refused = "") {}
  start = vi.fn(async (_: { simulation: boolean }) => {
    if (this.slow) await new Promise<void>((done) => { this.started = done; });
    if (this.refused) throw new Error(this.refused);
    this.id = "t1";
  });
  steer = (points: unknown) => { if (this.connected) this.sent.push(points); return this.connected; };
  onRefused = (tell: (e: YantraError) => void) => { this.refuse = tell; return () => {}; };
  wait = () => new Promise<Result>((done) => { this.end = (r) => done({ ok: r.state === "completed", error: null, ...r } as Result); });
}
function setup(...tasks: Fake[]) {
  const seen: Steered[] = [], made: Fake[] = [];
  const steering = new Steering({ make: () => { const t = tasks[made.length]!; made.push(t); return t as unknown as Task; }, still: STILL, timeout_ms: 300, changed: (s) => seen.push(s) });
  return { steering, made, now: () => seen.at(-1)! };
}
const pass = (ms: number) => vi.advanceTimersByTimeAsync(ms);

describe("steering by hand", () => {
  beforeEach(() => { vi.useFakeTimers(); });
  afterEach(() => { vi.useRealTimers(); });

  it("repeats what is wanted while it is held, and says stand still at once when it is let go", async () => {
    const task = new Fake(), { steering, now } = setup(task);
    steering.hold(FORWARD);
    await pass(500);
    expect(now()).toMatchObject({ phase: "moving", task: "t1" });
    expect(task.start).toHaveBeenCalledWith({ simulation: true });
    expect(task.sent.length).toBeGreaterThanOrEqual(9); // about 20 times a second, far below the limit of 300 ms
    expect(new Set(task.sent)).toEqual(new Set([FORWARD]));
    steering.hold(BACK);
    await pass(60);
    expect(task.sent.at(-1)).toBe(BACK);
    steering.hold(null);
    expect(task.sent.at(-1)).toBe(STILL); // not later
    const count = task.sent.length;
    await pass(1000);
    expect(task.sent.length).toBe(count); // silence, so the task ends by itself
    expect(now().phase).toBe("ready");
    task.end({ state: "completed" });
    await pass(1);
    expect(now()).toMatchObject({ phase: "idle", task: null, result: { ok: true } });
  });
  it("goes on with the same task when the person takes hold again", async () => {
    const task = new Fake(), { steering, made } = setup(task);
    steering.hold(FORWARD); await pass(100);
    steering.hold(null); await pass(100);
    steering.hold(BACK);
    expect(task.sent.at(-1)).toBe(BACK);
    expect(made.length).toBe(1);
  });
  it("moves nothing if the person let go before the task ran", async () => {
    const task = new Fake(true), { steering, now } = setup(task);
    steering.hold(FORWARD); await pass(10);
    steering.hold(null);
    task.started(); await pass(500);
    expect(task.sent).toEqual([]);
    expect(now().phase).toBe("ready");
  });
  it("starts again if the task ran out while the control was held, but not after a fault", async () => {
    const first = new Fake(), second = new Fake(), { steering, made, now } = setup(first, second);
    steering.hold(FORWARD); await pass(100);
    first.end({ state: "completed" }); await pass(1);
    expect(made.length).toBe(2);
    second.end({ state: "faulted" }); await pass(200);
    expect(made.length).toBe(2);
    expect(now()).toMatchObject({ phase: "idle", result: { state: "faulted" } });
  });
  it("tells why nothing happens", async () => {
    const busy = new Fake(false, "sim-rover-01 is in use."), task = new Fake(), { steering, now } = setup(busy, task);
    steering.hold(FORWARD); await pass(100);
    expect(now()).toMatchObject({ phase: "idle", problem: "sim-rover-01 is in use." });
    steering.hold(null); steering.hold(FORWARD); await pass(100);
    expect(now()).toMatchObject({ phase: "moving", problem: "" });
    task.refuse({ code: "TASK_NOT_ACTIVE", message: "The task has ended." } as YantraError);
    expect(now().problem).toBe("");
    task.refuse({ code: "STALE_COMMAND", message: "These set-points are too old." } as YantraError);
    expect(now().problem).toBe("These set-points are too old.");
    task.connected = false; await pass(60);
    expect(now().problem).toContain("The machine stops by itself");
  });
});

describe("the control", () => {
  const speed = { min: -0.56, max: 0.8 }, turn = { min: -1.6, max: 1.6 };
  it("reaches the limits of the machine and no more", () => {
    expect(velocity([0, 1], 1, speed, turn)).toEqual({ speed: { value: 0.8, unit: "m/s" }, turn_rate: { value: 0, unit: "rad/s" } });
    expect(velocity([1, -1], 0.5, speed, turn)).toEqual({ speed: { value: -0.28, unit: "m/s" }, turn_rate: { value: -0.8, unit: "rad/s" } }); // right is clockwise
    expect(Object.is((velocity([0, 0], 1, speed, turn)["turn_rate"] as { value: number }).value, 0)).toBe(true);
  });
  it("can be keys, of which opposite ones cancel each other", () => {
    expect(stickOf(["ArrowUp", "ArrowLeft"])).toEqual([-1, 1]);
    expect(stickOf(["KeyW", "ArrowUp"])).toEqual([0, 1]);
    expect(stickOf(["KeyA", "KeyD"])).toEqual([0, 0]);
    expect(isDriveKey("Space")).toBe(false);
  });
});
