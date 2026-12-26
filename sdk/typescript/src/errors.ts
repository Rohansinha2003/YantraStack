import { CLASSES } from "./error-codes.ts";

/** What went wrong, with a code that programs can rely on. Never match on the message text. */
export class YantraError extends Error {
  readonly code: string;
  readonly details: Record<string, unknown>;
  /** The HTTP status, or 0 when no reply arrived. */
  readonly status: number;

  constructor(code: string, message: string, details: Record<string, unknown> = {}, status = 0) {
    super(message);
    this.name = new.target.name;
    this.code = code;
    this.details = details;
    this.status = status;
  }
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

const TYPES = { ConnectionFailed, PermissionDenied, InvalidArguments, DeviceUnavailable, ResourceBusy, SafetyRefused, TaskRefused };

export interface ErrorBody {
  code: string;
  message: string;
  details?: Record<string, unknown>;
}

export function fromBody(body: ErrorBody, status = 0): YantraError {
  const type = TYPES[CLASSES[body.code] as keyof typeof TYPES] ?? YantraError;
  return new type(body.code, body.message, body.details, status);
}
