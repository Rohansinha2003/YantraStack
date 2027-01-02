import type { components, paths } from "./openapi.ts";
import { ConnectionFailed, fromBody, YantraError, type ErrorBody } from "./errors.ts";
import { Robot } from "./robot.ts";
import { Stream, type SocketFactory } from "./stream.ts";

export type Schemas = components["schemas"];
type Method = "get" | "post" | "put" | "patch" | "delete";
type Has<P extends keyof paths, M extends Method> = [NonNullable<paths[P][M]>] extends [never] ? never : P;
/** Every address that knows this method. */
export type PathOf<M extends Method> = { [P in keyof paths]: Has<P, M> }[keyof paths];
type Operation<P extends keyof paths, M extends Method> = NonNullable<paths[P][M]>;
type Part<O, K extends string> = O extends { parameters: { [k in K]: infer T } } ? T : O extends { parameters: { [k in K]?: infer T } } ? T | undefined : undefined;
type BodyOf<O> = O extends { requestBody: { content: { "application/json": infer B } } } ? B : undefined;
type Good<R> = { [S in keyof R]: S extends 200 | 201 | 202 ? (R[S] extends { content: { "application/json": infer T } } ? T : string) : never }[keyof R];
/** What an operation answers with. */
export type Reply<P extends keyof paths, M extends Method> = Operation<P, M> extends { responses: infer R } ? Good<R> : never;
type Field<K extends string, T> = undefined extends T ? { [k in K]?: T } : { [k in K]: T };
type Input<O> = Field<"path", Part<O, "path">> & { query?: Part<O, "query"> } & Field<"body", BodyOf<O>> & { signal?: AbortSignal };
type Args<O> = Record<never, never> extends Input<O> ? [input?: Input<O>] : [input: Input<O>];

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
  private readonly token: string | undefined;
  private readonly send: typeof globalThis.fetch;

  constructor(options: Options = {}) {
    const page = (globalThis as { location?: { origin?: string } }).location?.origin;
    this.url = (options.url ?? page ?? "http://127.0.0.1:8787").replace(/\/+$/, "");
    this.token = options.token;
    this.send = options.fetch ?? ((...a) => globalThis.fetch(...a));
    this.stream = new Stream(`${this.url.replace(/^http/, "ws")}/api/v1/stream`, options.token, options.socket);
  }

  get<P extends PathOf<"get">>(path: P, ...[input]: Args<Operation<P, "get">>): Promise<Reply<P, "get">> { return this.call("get", path, input); }
  post<P extends PathOf<"post">>(path: P, ...[input]: Args<Operation<P, "post">>): Promise<Reply<P, "post">> { return this.call("post", path, input); }
  put<P extends PathOf<"put">>(path: P, ...[input]: Args<Operation<P, "put">>): Promise<Reply<P, "put">> { return this.call("put", path, input); }
  patch<P extends PathOf<"patch">>(path: P, ...[input]: Args<Operation<P, "patch">>): Promise<Reply<P, "patch">> { return this.call("patch", path, input); }
  delete<P extends PathOf<"delete">>(path: P, ...[input]: Args<Operation<P, "delete">>): Promise<Reply<P, "delete">> { return this.call("delete", path, input); }

  /** Send a file as the body, for example a package. */
  upload<P extends PathOf<"post">>(path: P, file: Blob | Uint8Array<ArrayBuffer>, signal?: AbortSignal): Promise<Reply<P, "post">> {
    return this.call("post", path, { file, signal });
  }

  /** A robot or board by its ID. Connects it first if necessary. */
  async connect(id: string): Promise<Robot> {
    const at = { path: { device: id } };
    let info = await this.get("/api/v1/devices/{device}", at);
    if (info.link !== "online") info = await this.post("/api/v1/devices/{device}/connect", at);
    return new Robot(this, info);
  }

  /** Registered devices, and USB serial ports that are not in use yet. */
  async discover(): Promise<{ devices: Schemas["DeviceOut"][]; ports: Record<string, unknown>[] }> {
    const [devices, ports] = await Promise.all([this.get("/api/v1/devices"), this.get("/api/v1/devices/discover")]);
    return { devices, ports: ports.filter((p) => !p["device"]) };
  }

  /** Ends the live connection. Requests still work afterwards. */
  close(): void { this.stream.close(); }

  private async call<T>(method: Method, path: string, input: { path?: unknown; query?: unknown; body?: unknown; file?: BodyInit; signal?: AbortSignal } = {}): Promise<T> {
    const filled = path.replace(/\{(\w+)\}/g, (_, name: string) => encodeURIComponent(String((input.path as Record<string, unknown> | undefined)?.[name])));
    const query = new URLSearchParams();
    for (const [k, v] of Object.entries((input.query as Record<string, unknown> | undefined) ?? {})) if (v !== undefined && v !== null && v !== "") query.set(k, String(v));
    const headers: Record<string, string> = {};
    if (this.token) headers["authorization"] = `Bearer ${this.token}`;
    if (input.body !== undefined) headers["content-type"] = "application/json";
    if (input.file !== undefined) headers["content-type"] = "application/octet-stream";
    let response: Response;
    try {
      response = await this.send(`${this.url}${filled}${query.size ? `?${query}` : ""}`, {
        method: method.toUpperCase(), headers, credentials: "same-origin",
        ...(input.file !== undefined ? { body: input.file } : input.body !== undefined ? { body: JSON.stringify(input.body) } : {}), ...(input.signal ? { signal: input.signal } : {}),
      });
    } catch (cause) {
      if (cause instanceof DOMException && cause.name === "AbortError") throw cause;
      throw new ConnectionFailed("SERVICE_UNREACHABLE", `The YantraStack service at ${this.url} does not answer. Start it with: yantra studio`);
    }
    const json = response.headers.get("content-type")?.includes("json") ?? false;
    if (!response.ok) {
      // A proxy or interrupted update may return something other than the API's error envelope.
      let body: unknown;
      if (json) {
        try { body = await response.json(); }
        catch (cause) { if (!(cause instanceof SyntaxError)) throw cause; }
      }
      const error = errorBody(body);
      throw error ? fromBody(error, response.status) : new YantraError("HTTP_ERROR", `The service answered with status ${response.status}.`, {}, response.status);
    }
    const body: unknown = json ? await response.json() : await response.text();
    return body as T;
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function errorBody(body: unknown): ErrorBody | undefined {
  if (!isRecord(body) || !isRecord(body.error)) return undefined;
  const { code, message, details } = body.error;
  if (typeof code !== "string" || typeof message !== "string" || (details !== undefined && !isRecord(details))) return undefined;
  return { code, message, details };
}
