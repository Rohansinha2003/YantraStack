import { State } from "@/components/ui/panel";
import { capital, type Tone } from "@/lib/words";

export interface CheckResult { check: string; result: string; message: string }
const NAMES: Record<string, string> = { api: "API and Studio", yantrad: "Runtime", home: "Folder", motion: "Physical motion" };
const LOOK: Record<string, [Tone, string]> = { ok: ["good", "Passed"], warn: ["warn", "Attention"], fail: ["crit", "Failed"], skip: ["neutral", "Not checked"] };

/** Results of a set of checks, problems first. */
export function Checks({ items }: { items: CheckResult[] }) {
  const rank = (c: CheckResult) => ["fail", "warn", "ok", "skip"].indexOf(c.result);
  return (
    <ul>
      {[...items].sort((a, b) => rank(a) - rank(b)).map((c) => {
        const [tone, word] = LOOK[c.result] ?? ["neutral", c.result];
        return <li key={c.check} className="grid grid-cols-[6.5rem_minmax(0,1fr)] gap-3 border-t py-2 first:border-t-0"><State tone={tone} className="self-start text-ink-2">{word}</State><div className="min-w-0"><p className="font-medium">{NAMES[c.check] ?? capital(c.check)}</p>{c.message && <p className="break-words text-ink-2">{c.message}</p>}</div></li>;
      })}
    </ul>
  );
}
export const summary = (items: CheckResult[]) => { const n = (r: string) => items.filter((c) => c.result === r).length; return n("fail") ? `${n("fail")} failed` : n("warn") ? `${n("ok")} passed, ${n("warn")} to look at` : `All ${n("ok")} passed`; };
