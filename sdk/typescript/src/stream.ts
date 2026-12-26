import { fromBody, type ErrorBody, type YantraError } from "./errors.ts";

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

/** How far the clock of the YantraStack computer is ahead of this one. The least delayed message knows best. */
class Clock {
  private readonly offsets: number[] = [];
  heard(now: number): void {
    this.offsets.push(now - Date.now());
    if (this.offsets.length > 8) this.offsets.shift();
  }
  get known(): boolean { return this.offsets.length > 0; }
  now(): number { return Date.now() + Math.max(...this.offsets); }
}

interface Wanted { request: Request; listener: (data: any) => void; onError: ((error: YantraError) => void) | undefined }

/** One WebSocket for all live data. It opens with the first subscription, and renews everything after an interruption. */
export class Stream {
  status: StreamStatus = "idle";
  private socket: WebSocket | undefined;
  private readonly wanted = new Map<number, Wanted>();
  private readonly watchers = new Set<(status: StreamStatus) => void>();
  private readonly clock = new Clock();
  private number = 0;
  private attempts = 0;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private readonly url: string;
  private readonly token: string | undefined;
  private readonly make: SocketFactory;

  constructor(url: string, token?: string, make?: SocketFactory) {
    this.url = url;
    this.token = token;
    // Browsers send the session cookie. Node's WebSocket takes headers as an extension.
    this.make = make ?? ((to, headers) => (Object.keys(headers).length ? new WebSocket(to, { headers } as unknown as string[]) : new WebSocket(to)));
  }

  /** Returns a function that ends the subscription. */
  subscribe<R extends Request>(request: R, listener: (data: MessageOf<R>) => void, onError?: (error: YantraError) => void): () => void {
    const id = ++this.number;
    this.wanted.set(id, { request, listener, onError });
    if (this.socket?.readyState === WebSocket.OPEN) this.socket.send(JSON.stringify({ id, op: "subscribe", ...request }));
    else this.open();
    return () => {
      if (this.wanted.delete(id) && this.socket?.readyState === WebSocket.OPEN) this.socket.send(JSON.stringify({ id, op: "unsubscribe" }));
    };
  }

  /**
   * Update what a running task aims for. Set-points are only worth something while they are fresh, so they are never
   * kept for later: false means that they were not sent, because there is no connection right now.
   */
  steer(task: string, set_points: Record<string, unknown>): boolean {
    if (this.socket?.readyState !== WebSocket.OPEN || !this.clock.known) return false;
    this.socket.send(JSON.stringify({ id: this.steering(task), op: "steer", task, set_points, issued_at: this.clock.now() }));
    return true;
  }

  /** Hear about set-points of a task that were refused. Returns a function that ends it. */
  onRefused(task: string, listener: (error: YantraError) => void): () => void {
    this.refusals.set(task, listener);
    this.open();
    return () => {
      this.refusals.delete(task);
      this.steered.delete(task);
    };
  }

  private readonly refusals = new Map<string, (error: YantraError) => void>();
  private readonly steered = new Map<string, number>();
  private steering(task: string): number {
    const known = this.steered.get(task);
    if (known) return known;
    this.steered.set(task, ++this.number);
    return this.number;
  }

  onStatus(listener: (status: StreamStatus) => void): () => void {
    this.watchers.add(listener);
    listener(this.status);
    return () => this.watchers.delete(listener);
  }

  /** Try again now, for example after signing in. */
  retry(): void {
    this.attempts = 0;
    clearTimeout(this.timer);
    this.timer = undefined;
    if (this.wanted.size) this.open();
  }

  close(): void {
    clearTimeout(this.timer);
    this.timer = undefined;
    this.wanted.clear();
    this.refusals.clear();
    const socket = this.socket;
    this.socket = undefined;
    socket?.close();
    this.set("idle");
  }

  private set(status: StreamStatus): void {
    if (status === this.status) return;
    this.status = status;
    for (const w of this.watchers) w(status);
  }

  private open(): void {
    if (this.socket || this.timer) return;
    if (this.status === "idle") this.set("connecting");
    const socket = this.make(this.url, this.token ? { authorization: `Bearer ${this.token}` } : {});
    this.socket = socket;
    socket.onopen = () => {
      for (const [id, w] of this.wanted) socket.send(JSON.stringify({ id, op: "subscribe", ...w.request }));
    };
    socket.onmessage = (e: MessageEvent) => {
      const m = JSON.parse(String(e.data)) as { id?: number; data?: unknown; error?: ErrorBody; runtime?: boolean; now?: number };
      if (m.now !== undefined) return this.clock.heard(m.now);
      if (m.runtime !== undefined) {
        this.attempts = 0;
        this.set(m.runtime ? "online" : "no-runtime");
      }
      const w = m.id === undefined ? undefined : this.wanted.get(m.id);
      if (m.error && !w) for (const [task, id] of this.steered) if (id === m.id) this.refusals.get(task)?.(fromBody(m.error));
      if (m.error) w?.onError?.(fromBody(m.error));
      else if (w && m.data !== undefined) w.listener(m.data);
    };
    socket.onclose = (e: CloseEvent) => {
      if (this.socket !== socket) return;
      this.socket = undefined;
      if (e.code === 4401 || e.code === 4403) return this.set("signed-out");
      this.set("offline");
      if (!this.wanted.size && !this.refusals.size) return;
      const wait = Math.min(10_000, 300 * 2 ** this.attempts++) * (0.75 + Math.random() / 2);
      this.timer = setTimeout(() => { this.timer = undefined; this.open(); }, wait);
    };
    socket.onerror = () => {}; // a close follows
  }
}
