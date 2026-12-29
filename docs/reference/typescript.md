<!-- Written by scripts/docs.py. Change the source instead. -->

# TypeScript SDK

For browsers and Node 22 and newer. It talks to the API, so it also works from another computer. Set up and examples: [sdk/typescript](../../sdk/typescript/README.md).

## Client

```ts
export type Schemas = components["schemas"];

/** Every address that knows this method. */
export type PathOf<M extends Method> = { [P in keyof paths]: Has<P, M> }[keyof paths];

/** What an operation answers with. */
export type Reply<P extends keyof paths, M extends Method> = Operation<P, M> extends { responses: infer R } ? Good<R> : never;

export interface Options {
  /** Where the YantraStack service is. In a browser: the page's own address. */
  url?: string;
  /** An API token, made in Studio under Settings. In a browser the session cookie is used instead. */
  token?: string;
  fetch?: typeof globalThis.fetch;
  /** Only needed where `WebSocket` does not exist or takes no headers. */
  socket?: SocketFactory;
}

/** The connection to one YantraStack computer. */
export class Yantra {
  readonly url: string;
  readonly stream: Stream;
  constructor(options: Options = {});
  get<P extends PathOf<"get">>(path: P, ...[input]: Args<Operation<P, "get">>): Promise<Reply<P, "get">>;
  post<P extends PathOf<"post">>(path: P, ...[input]: Args<Operation<P, "post">>): Promise<Reply<P, "post">>;
  put<P extends PathOf<"put">>(path: P, ...[input]: Args<Operation<P, "put">>): Promise<Reply<P, "put">>;
  patch<P extends PathOf<"patch">>(path: P, ...[input]: Args<Operation<P, "patch">>): Promise<Reply<P, "patch">>;
  delete<P extends PathOf<"delete">>(path: P, ...[input]: Args<Operation<P, "delete">>): Promise<Reply<P, "delete">>;
  /** Send a file as the body, for example a package. */
  upload<P extends PathOf<"post">>(path: P, file: Blob | Uint8Array<ArrayBuffer>, signal?: AbortSignal): Promise<Reply<P, "post">>;
  /** A robot or board by its ID. Connects it first if necessary. */
  async connect(id: string): Promise<Robot>;
  /** Registered devices, and boards and cameras that are not in use yet. */
  async discover(): Promise<{ devices: Schemas["DeviceOut"][]; ports: Record<string, unknown>[] }>;
  /** Ends the live connection. Requests still work afterwards. */
  close(): void;
}
```

## Robots and tasks

```ts
export type Device = Schemas["DeviceOut"];

export type TaskState = Schemas["TaskOut"]["state"];

export type Arguments = Record<string, unknown>;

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
  readonly robot: Robot;
  readonly capability: string;
  readonly args: Arguments;
  readonly options: TaskOptions;
  constructor(robot: Robot, capability: string, args: Arguments = {}, options: TaskOptions = {});
  /** Ask the device to check this task without moving anything. A task that was only planned leaves no trace. */
  async plan(): Promise<Plan>;
  /** Start without waiting for the end. */
  async start(options: Pick<RunOptions, "simulation"> = {}): Promise<this>;
  /**
   * Update what a running task aims for, for capabilities with `steering`. Repeat it several times a second, even when
   * nothing changes: the device stops as soon as the updates stop. Returns false if there is no connection right now.
   */
  steer(setPoints: Arguments): boolean;
  /** Hear about set-points that were refused. Returns a function that ends it. */
  onRefused(listener: (error: YantraError) => void): () => void;
  /** Start and wait for the end. Refusals throw; a run that fails is returned as a Result. */
  async run(options: RunOptions = {}): Promise<Result>;
  /** Wait for the end of a task that was started. */
  async wait(options: Pick<RunOptions, "onProgress" | "signal"> = {}): Promise<Result>;
  /** A controlled stop. This is not an emergency stop. */
  async cancel(): Promise<void>;
  async pause(): Promise<void>;
  async resume(): Promise<void>;
}

/** Tasks by the names of the robot's capabilities: `arm.pick_and_place` is `tasks.pick_and_place` or `tasks.pickAndPlace`. */
export type Tasks = { create(capability: string, args?: Arguments, options?: TaskOptions): Task } & { [action: string]: Builder };

/** Any device: an arm, a mobile base, or a board with one sensor. */
export class Robot {
  readonly yantra: Yantra;
  readonly tasks: Tasks;
  info: Device;
  constructor(yantra: Yantra, info: Device);
  get id(): string;
  get simulated(): boolean;
  /** What kind of device this is, such as RoboticArm, Camera or Battery. */
  get interfaces(): string[];
  get capabilities(): string[];
  describe(capability: string): Schemas["Capability"];
  async status(): Promise<Device>;
  /** Current state, for example `robot.read("sensors")`. */
  read(...channels: string[]): Promise<Record<string, any>>;
  query(name: string, params: Record<string, string | number | boolean> = {}): Promise<any>;
  /** Follow the state. Returns a function that ends it. */
  watch(listener: (state: StateMessage) => void, options: { hz?: number; channels?: string[] } = {}): () => void;
  /** Keep others off this robot between your tasks. */
  async lease(ttl_s = 60): Promise<void>;
  async release(): Promise<void>;
}
```

## Live data

```ts
export interface StateMessage { at: number; channels: Record<string, any> }

export interface EventMessage { id: string; topic: string; at: number; source: string; severity: string; data: Record<string, any> }

export interface SystemMessage {
  at: number; cpu_percent: number; memory_used_bytes: number; memory_total_bytes: number; disk_free_bytes: number; disk_total_bytes: number;
  network_sent_bytes: number; network_received_bytes: number; network_sent_per_s?: number; network_received_per_s?: number;
}

/** Lines of an application. `first` marks the beginning, also after an interruption: what was shown before is in it again. */
export interface LogMessage { lines: string[]; first?: boolean }

export type Request =
  | { what: "device"; device: string; hz?: number; channels?: string[] }
  | { what: "events"; topic?: string }
  | { what: "system" }
  | { what: "log"; app: string };

export type MessageOf<R extends Request> = R extends { what: "device" } ? StateMessage : R extends { what: "events" } ? EventMessage : R extends { what: "system" } ? SystemMessage : LogMessage;

export type SocketFactory = (url: string, headers: Record<string, string>) => WebSocket;

/** `offline`: the service does not answer. `no-runtime`: it does, but yantrad is not running. */
export type StreamStatus = "idle" | "connecting" | "online" | "no-runtime" | "offline" | "signed-out";

/** One WebSocket for all live data. It opens with the first subscription, and renews everything after an interruption. */
export class Stream {
  status: StreamStatus = "idle";
  constructor(url: string, token?: string, make?: SocketFactory);
  /** Returns a function that ends the subscription. */
  subscribe<R extends Request>(request: R, listener: (data: MessageOf<R>) => void, onError?: (error: YantraError) => void): () => void;
  /**
   * Update what a running task aims for. Set-points are only worth something while they are fresh, so they are never
   * kept for later: false means that they were not sent, because there is no connection right now.
   */
  steer(task: string, set_points: Record<string, unknown>): boolean;
  /** Hear about set-points of a task that were refused. Returns a function that ends it. */
  onRefused(task: string, listener: (error: YantraError) => void): () => void;
  onStatus(listener: (status: StreamStatus) => void): () => void;
  /** Try again now, for example after signing in. */
  retry(): void;
  close(): void;
}
```

## Units

```ts
/** A physical quantity as every part of YantraStack exchanges it. Nothing converts units on its own. */
export interface Quantity<T extends number | number[] = number | number[]> {
  value: T;
  unit: string;
  frame?: string;
}

export const metres: <T extends number | number[]>(value: T, frame?: string) => Quantity<T>;

export const millimetres: <T extends number | number[]>(value: T, frame?: string) => Quantity<T>;

export const radians: <T extends number | number[]>(value: T) => Quantity<T>;

export const degrees: <T extends number | number[]>(value: T) => Quantity<T>;

/** Convert on purpose, for example `convert(millimetres([300, 0, 20], "world"), "m")`. */
export function convert<T extends number | number[]>(q: Quantity<T>, unit: string): Quantity<T>;
```

## Errors

```ts
/** What went wrong, with a code that programs can rely on. Never match on the message text. */
export class YantraError extends Error {
  readonly code: string;
  readonly details: Record<string, unknown>;
  /** The HTTP status, or 0 when no reply arrived. */
  readonly status: number;
  constructor(code: string, message: string, details: Record<string, unknown> = {}, status = 0);
}

/** The service or the runtime cannot be reached. */
export class ConnectionFailed extends YantraError {}

/** This session may not do that. */
export class PermissionDenied extends YantraError {}

/** An argument is missing, out of range, or in the wrong unit or frame. */
export class InvalidArguments extends YantraError {}

/** The device is unknown, offline or faulted. */
export class DeviceUnavailable extends YantraError {}

/** Another task or application owns the machine. */
export class ResourceBusy extends YantraError {}

/** Physical motion is not allowed right now. */
export class SafetyRefused extends YantraError {}

/** The device cannot do this task, for example because the target is out of reach. */
export class TaskRefused extends YantraError {}

export interface ErrorBody {
  code: string;
  message: string;
  details?: Record<string, unknown>;
}

export function fromBody(body: ErrorBody, status = 0): YantraError;
```
