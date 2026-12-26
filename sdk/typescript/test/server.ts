import { spawn } from "node:child_process";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";

export interface Server {
  url: string;
  tokens: { admin: string; operator: string; viewer: string };
  ask(what: "kill-runtime" | "start-runtime"): Promise<void>;
  stop(): Promise<void>;
}

/** A real YantraStack with simulated devices, in a folder of its own. */
export async function start(): Promise<Server> {
  const root = fileURLToPath(new URL("../../../", import.meta.url));
  const child = spawn(`${root}.venv/bin/python`, ["tests/serve.py"], { cwd: root, stdio: ["pipe", "pipe", "inherit"] });
  const lines = createInterface(child.stdout)[Symbol.asyncIterator]();
  const next = async () => {
    const { value, done } = await lines.next();
    if (done) throw new Error("The test server has ended.");
    return JSON.parse(value) as { url: string; tokens: Server["tokens"] };
  };
  const about = await next();
  return {
    ...about,
    async ask(what) { child.stdin.write(`${what}\n`); await next(); },
    stop: () => new Promise((done) => { child.once("exit", () => done()); child.stdin.end(); }),
  };
}
