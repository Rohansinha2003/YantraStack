import type { Arguments, Result, Task } from "@yantrastack/sdk";

export interface Steered {
  /** `ready`: the task still runs and waits for a moment, in case the person goes on. */
  phase: "idle" | "starting" | "moving" | "ready";
  task: string | null;
  /** Why the machine does not follow, in the words of the service. */
  problem: string;
  /** How the last drive ended. */
  result: Result | null;
}
export const IDLE: Steered = { phase: "idle", task: null, problem: "", result: null };

/**
 * Moves a machine for as long as somebody holds a control. The first hold starts a task, holding repeats what is wanted,
 * and letting go says "stand still" at once. If this page or its connection fails, the values stop coming, and the
 * machine stops by itself.
 */
export class Steering {
  private task: Task | null = null;
  private running = false;
  private wanted: Arguments | null = null;
  private state = IDLE;
  private readonly make: () => Task;
  private readonly still: Arguments;
  private readonly every_ms: number;
  private readonly changed: (state: Steered) => void;

  /** `timeout_ms` is the time without values after which the machine stops, as its capability says. */
  constructor(options: { make: () => Task; still: Arguments; timeout_ms: number; changed: (state: Steered) => void }) {
    this.make = options.make;
    this.still = options.still;
    this.every_ms = Math.min(50, options.timeout_ms / 4);
    this.changed = options.changed;
  }

  /** What the person wants right now, or null when they have let go. */
  hold(wanted: Arguments | null): void {
    const held = this.wanted !== null;
    this.wanted = wanted;
    if (wanted && !this.task) void this.drive();
    if (!this.running || held === (wanted !== null)) return; // the next repetition carries a changed value
    this.send();
    this.say({ phase: wanted ? "moving" : "ready" });
  }

  private send(): void {
    if (this.task?.steer(this.wanted ?? this.still) === false && this.wanted) this.say({ problem: "There is no connection right now. The machine stops by itself." });
  }

  private async drive(): Promise<void> {
    let timer: ReturnType<typeof setInterval> | undefined, quiet = () => {}, result: Result | null = null, problem = "";
    const task = (this.task = this.make());
    this.say({ ...IDLE, phase: "starting" });
    try {
      await task.start({ simulation: task.robot.simulated });
      // Until the task runs, and after its end, values have no effect. That is no news to the person.
      quiet = task.onRefused((e) => { if (e.code !== "TASK_NOT_ACTIVE") this.say({ problem: e.message }); });
      this.running = true;
      this.say({ phase: this.wanted ? "moving" : "ready", task: task.id });
      timer = setInterval(() => { if (this.wanted) this.send(); }, this.every_ms);
      result = await task.wait();
    } catch (e) { problem = e instanceof Error ? e.message : String(e); }
    clearInterval(timer);
    quiet();
    this.task = null;
    this.running = false;
    this.say({ phase: "idle", task: null, result, ...(problem ? { problem } : {}) });
    // It ended while the person was reaching for the control again. After any other end they have to let go first.
    if (result?.ok && this.wanted) void this.drive();
  }

  private say(part: Partial<Steered>): void { this.changed((this.state = { ...this.state, ...part })); }
}

export type Stick = [right: number, up: number];
export interface Reach { min: number; max: number }
/** Speed and turn rate for a stick between -1 and 1. Up is forward, left turns left, also while going backwards. */
export function velocity([right, up]: Stick, share: number, speed: Reach, turn: Reach): Arguments {
  const part = (v: number, reach: Reach) => Number((v * share * (v < 0 ? -reach.min : reach.max)).toFixed(4)) + 0; // no negative zero
  return { speed: { value: part(up, speed), unit: "m/s" }, turn_rate: { value: part(-right, turn), unit: "rad/s" } };
}

const KEYS: Record<string, Stick> = { ArrowUp: [0, 1], KeyW: [0, 1], ArrowDown: [0, -1], KeyS: [0, -1], ArrowLeft: [-1, 0], KeyA: [-1, 0], ArrowRight: [1, 0], KeyD: [1, 0] };
export const isDriveKey = (code: string) => code in KEYS;
/** The stick that a set of pressed keys stands for. */
export function stickOf(keys: Iterable<string>): Stick {
  let right = 0, up = 0;
  for (const k of new Set([...keys].map((code) => String(KEYS[code])))) { const [x, y] = k.split(",").map(Number); right += x ?? 0; up += y ?? 0; }
  return [right, up];
}
