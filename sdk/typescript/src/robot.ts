import type { Schemas, Yantra } from "./client.ts";
import { fromBody, InvalidArguments, SafetyRefused, type YantraError } from "./errors.ts";
import type { StateMessage } from "./stream.ts";

export type Device = Schemas["DeviceOut"];
export type TaskState = Schemas["TaskOut"]["state"];
export type Arguments = Record<string, unknown>;
const FINISHED: ReadonlySet<TaskState> = new Set<TaskState>(["completed", "failed", "cancelled", "faulted"]);

/** What the device intends to do. `basis` identifies the scene and calibration it relies on. */
export interface Plan {
  valid: boolean;
  issues: { code: string; message: string }[];
  /** All problems in one sentence, or an empty text. */
  reason: string;
  duration_s: number | null;
  basis: string;
  data: Record<string, any>;
}

export interface Result {
  task: string;
  state: TaskState;
  ok: boolean;
  simulated: boolean;
  data: any;
  error: YantraError | null;
  duration_s: number | null;
}

export interface TaskOptions { timeout_s?: number; on_busy?: "queue" | "reject" }
export interface RunOptions {
  /** Hardware has to be confirmed with `simulation: false`. A mismatch is refused. */
  simulation?: boolean;
  onProgress?: (progress: number, stage: string) => void;
  signal?: AbortSignal;
}

/** One operation on one robot. Nothing is sent until it is planned or run. */
export class Task {
  id: string | null = null;
  private lastPlan: Plan | undefined;
  readonly robot: Robot;
  readonly capability: string;
  readonly args: Arguments;
  readonly options: TaskOptions;

  constructor(robot: Robot, capability: string, args: Arguments = {}, options: TaskOptions = {}) {
    this.robot = robot;
    this.capability = capability;
    this.args = args;
    this.options = options;
  }

  private get api(): Yantra { return this.robot.yantra; }

  private async create(): Promise<string> {
    this.id ??= (await this.api.post("/api/v1/tasks", { body: { device: this.robot.id, capability: this.capability, args: this.args, timeout_s: this.options.timeout_s ?? 60, on_busy: this.options.on_busy ?? "queue" } })).id;
    return this.id;
  }

  /** Ask the device to check this task without moving anything. A task that was only planned leaves no trace. */
  async plan(): Promise<Plan> {
    const raw = (await this.api.post("/api/v1/tasks/check", { body: { device: this.robot.id, capability: this.capability, args: this.args } })) as Record<string, any>;
    const issues = (raw["issues"] ?? []) as Plan["issues"];
    this.lastPlan = { valid: raw["valid"] === true, issues, reason: issues.map((i) => i.message).join(" "), duration_s: raw["duration_s"] ?? null, basis: raw["basis"] ?? "", data: raw };
    return this.lastPlan;
  }

  /** Start without waiting for the end. */
  async start(options: Pick<RunOptions, "simulation"> = {}): Promise<this> {
    const task = await this.confirmed(options.simulation ?? true);
    await this.api.post("/api/v1/tasks/{task}/start", { path: { task }, body: { simulation: this.robot.simulated, basis: this.lastPlan?.basis ?? "", issued_at: Date.now() } });
    return this;
  }

  private async confirmed(simulation: boolean): Promise<string> {
    if (simulation !== this.robot.simulated)
      throw new SafetyRefused("HARDWARE_NOT_CONFIRMED", this.robot.simulated ? `${this.robot.id} is simulated, but simulation: false was requested.` : `${this.robot.id} is physical hardware. Pass simulation: false to run on it.`);
    return this.create();
  }

  /**
   * Update what a running task aims for, for capabilities with `steering`. Repeat it several times a second, even when
   * nothing changes: the device stops as soon as the updates stop. Returns false if there is no connection right now.
   */
  steer(setPoints: Arguments): boolean {
    if (!this.id) throw new InvalidArguments("TASK_NOT_ACTIVE", "Only a running task can be steered. Start it first.");
    return this.api.stream.steer(this.id, setPoints);
  }

  /** Hear about set-points that were refused. Returns a function that ends it. */
  onRefused(listener: (error: YantraError) => void): () => void {
    if (!this.id) throw new InvalidArguments("TASK_NOT_ACTIVE", "Start the task first.");
    return this.api.stream.onRefused(this.id, listener);
  }

  /** Start and wait for the end. Refusals throw; a run that fails is returned as a Result. */
  async run(options: RunOptions = {}): Promise<Result> {
    const task = await this.confirmed(options.simulation ?? true);
    return this.follow(task, options, () => this.start(options));
  }

  /** Wait for the end of a task that was started. */
  async wait(options: Pick<RunOptions, "onProgress" | "signal"> = {}): Promise<Result> {
    if (!this.id) throw new InvalidArguments("TASK_NOT_ACTIVE", "Start the task first.");
    return this.follow(this.id, options, async () => {});
  }

  private async follow(task: string, options: RunOptions, begin: () => Promise<unknown>): Promise<Result> {
    const { onProgress, signal } = options;
    const wake: { now: () => void } = { now: () => {} };
    const stops = [this.api.stream.subscribe({ what: "events", topic: "task.*" }, (e) => {
      if (e.data["task"] !== task) return;
      if (e.topic === "task.progress") onProgress?.(e.data["progress"], e.data["stage"] ?? "");
      else wake.now();
    })];
    const abort = () => { void this.cancel().catch(() => {}); };
    signal?.addEventListener("abort", abort, { once: true });
    stops.push(() => signal?.removeEventListener("abort", abort));
    try {
      await begin();
      if (signal?.aborted) abort();
      for (;;) {
        const woken = new Promise<void>((done) => { wake.now = done; });
        const t = await this.api.get("/api/v1/tasks/{task}", { path: { task } });
        if (FINISHED.has(t.state)) return this.finish(t);
        await Promise.race([woken, new Promise((done) => setTimeout(done, 1000))]); // events may be lost, so ask again
      }
    } finally {
      for (const stop of stops) stop();
    }
  }

  private finish(t: Schemas["TaskOut"]): Result {
    this.id = null; // the next run is a new task; it never resumes this one
    this.lastPlan = undefined;
    return { task: t.id, state: t.state, ok: t.state === "completed", simulated: t.simulated, data: t.result, error: t.error ? fromBody(t.error) : null, duration_s: t.started_at && t.finished_at ? (t.finished_at - t.started_at) / 1000 : null };
  }

  /** A controlled stop. This is not an emergency stop. */
  async cancel(): Promise<void> { await this.control("cancel"); }
  async pause(): Promise<void> { await this.control("pause"); }
  async resume(): Promise<void> { await this.control("resume"); }

  private async control(action: "cancel" | "pause" | "resume"): Promise<void> {
    if (this.id) await this.api.post("/api/v1/tasks/{task}/{action}", { path: { task: this.id, action } });
  }
}

type Builder = (args?: Arguments, options?: TaskOptions) => Task;
/** Tasks by the names of the robot's capabilities: `arm.pick_and_place` is `tasks.pick_and_place` or `tasks.pickAndPlace`. */
export type Tasks = { create(capability: string, args?: Arguments, options?: TaskOptions): Task } & { [action: string]: Builder };

function builders(robot: Robot): Tasks {
  const create = (capability: string, args?: Arguments, options?: TaskOptions) => new Task(robot, capability, args, options);
  return new Proxy({ create } as unknown as Tasks, {
    get(target, name) {
      if (typeof name !== "string" || name === "then") return undefined; // not a promise
      if (name === "create") return target.create;
      const wanted = name.replace(/[A-Z]/g, (c) => `_${c.toLowerCase()}`);
      const names = robot.capabilities.filter((c) => c.slice(c.indexOf(".") + 1).replaceAll(".", "_") === wanted);
      if (names.length !== 1) throw new InvalidArguments("UNSUPPORTED_CAPABILITY", `${robot.id} ${names.length ? `offers several: ${names.join(", ")}` : `cannot do ${wanted}. It offers: ${robot.capabilities.join(", ") || "nothing"}`}.`);
      return (args?: Arguments, options?: TaskOptions) => create(names[0]!, args, options);
    },
  });
}

/** Any device: an arm, a mobile base, or a board with one sensor. */
export class Robot {
  readonly yantra: Yantra;
  readonly tasks: Tasks;
  info: Device;

  constructor(yantra: Yantra, info: Device) {
    this.yantra = yantra;
    this.info = info;
    this.tasks = builders(this);
  }

  get id(): string { return this.info.id; }
  get simulated(): boolean { return this.info.simulated; }
  /** What kind of device this is, such as RoboticArm, Camera or Battery. */
  get interfaces(): string[] { return this.info.interfaces; }
  get capabilities(): string[] { return this.info.capabilities.map((c) => c.name); }

  describe(capability: string): Schemas["Capability"] {
    const found = this.info.capabilities.find((c) => c.name === capability);
    if (!found) throw new InvalidArguments("UNSUPPORTED_CAPABILITY", `${this.id} cannot do ${capability}.`);
    return found;
  }

  async status(): Promise<Device> {
    this.info = await this.yantra.get("/api/v1/devices/{device}", { path: { device: this.id } });
    return this.info;
  }

  /** Current state, for example `robot.read("sensors")`. */
  read(...channels: string[]): Promise<Record<string, any>> {
    return this.yantra.get("/api/v1/devices/{device}/state", { path: { device: this.id }, query: { channels: channels.join(",") } }) as Promise<Record<string, any>>;
  }

  query(name: string, params: Record<string, string | number | boolean> = {}): Promise<any> {
    return this.yantra.get("/api/v1/devices/{device}/query/{name}", { path: { device: this.id, name }, query: params as never });
  }

  /** Follow the state. Returns a function that ends it. */
  watch(listener: (state: StateMessage) => void, options: { hz?: number; channels?: string[] } = {}): () => void {
    return this.yantra.stream.subscribe({ what: "device", device: this.id, ...options }, listener);
  }

  /** Keep others off this robot between your tasks. */
  async lease(ttl_s = 60): Promise<void> { await this.yantra.post("/api/v1/devices/{device}/lease", { path: { device: this.id }, body: { ttl_s } }); }
  async release(): Promise<void> { await this.yantra.delete("/api/v1/devices/{device}/lease", { path: { device: this.id } }); }
}
