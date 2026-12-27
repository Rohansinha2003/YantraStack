"use client";

import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNow } from "@/components/shell/hooks";
import { Button } from "@/components/ui/button";
import { Code } from "@/components/ui/code";
import { Field, Segmented } from "@/components/ui/input";
import { Dialog } from "@/components/ui/overlay";
import { Facts, Loading, Note } from "@/components/ui/panel";
import { useAction, yantra } from "@/lib/api";
import { toast } from "@/lib/store";
import { ALLOWED, useMembership, useNodes, type Allow } from "./data.ts";

const LOCAL = /^(localhost|127\.|\[::1\])/;
/** Pairs of digits, as other programs show a fingerprint. */
const spaced = (hex: string) => hex.toUpperCase().match(/../g)!.join(":");

/** A one-time code, and the command that uses it on the other computer. */
export function AddComputer({ open, onClose, onJoined }: { open: boolean; onClose: () => void; onJoined: (node: string) => void }) {
  const [allow, setAllow] = useState<Allow>("stop"), here = useMembership().data, nodes = useNodes().data, [before, setBefore] = useState<ReadonlySet<string> | null>(null);
  const network = useQuery({ queryKey: ["network"], queryFn: () => yantra.get("/api/v1/system/network"), enabled: open });
  const code = useAction(() => yantra.post("/api/v1/fleet/codes"), { quiet: true }), now = useNow(open ? 1000 : null), left = code.data ? Math.max(0, Math.ceil((new Date(code.data.expires_at).getTime() - now) / 60_000)) : 0;
  useEffect(() => { if (open) { setBefore(null); code.mutate(); } }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!open || !nodes) return;
    if (!before) return setBefore(new Set(nodes.map((n) => n.id)));
    const joined = nodes.find((n) => !before.has(n.id));
    if (joined) { toast("good", `${joined.name} has joined`); onJoined(joined.id); }
  }, [open, nodes, before, onJoined]);
  const address = typeof location === "undefined" ? "" : LOCAL.test(location.host) && here?.reachable && network.data ? `https://${network.data.name.replace(/\.local$/, "")}.local` : location.origin;
  const command = code.data && `yantra fleet join ${address} --code ${code.data.code}${here?.certificate ? ` --certificate ${here.certificate}` : ""}${allow === "stop" ? "" : ` --allow ${allow}`}`;
  return (
    <Dialog wide open={open} onOpenChange={(o) => !o && onClose()} title="Add a computer" description="It will report its machines, tasks and events to this one." footer={<Button onClick={onClose}>Close</Button>}>
      <div className="grid gap-4">
        {here && !here.reachable && <Note tone="warn" title="Other computers cannot reach this one yet">Its service only listens for this computer itself. That is enough to try a fleet with a second folder on the same computer. For others, start it for the network with a certificate; the guide &quot;Fleet&quot; says how.</Note>}
        <Field label="What this fleet may do there" hint={`${ALLOWED[allow].about} The other computer has the last word, and can change this at any time.`}>{(ids) => <Segmented {...ids} label="What this fleet may do there" value={allow} onChange={setAllow} options={(Object.keys(ALLOWED) as Allow[]).map((value) => ({ value, label: ALLOWED[value].label }))} />}</Field>
        {code.error ? <Note tone="crit" title="No code was made">{code.error.message}</Note> : !command ? <Loading>Making a code</Loading> : (
          <div className="grid gap-1.5">
            <p className="text-xs font-medium text-ink-2">Run this on the other computer</p>
            <Code className="[&_pre]:pr-10 [&_pre]:break-all [&_pre]:whitespace-pre-wrap">{command}</Code>
            <p className="text-xs text-ink-3">{left ? `The code works once, for ${left} more ${left === 1 ? "minute" : "minutes"}. The computer then appears in the list by itself.` : "The code has expired."} {!left && <button type="button" className="text-accent-ink hover:underline" onClick={() => code.mutate()}>Make a new one</button>}</p>
          </div>
        )}
        {here?.certificate && <Facts items={[["Certificate", <span key="c" className="font-mono text-xs break-all">{spaced(here.certificate)}</span>]]} />}
        <p className="text-ink-2">Nobody can commission or arm a machine, change settings, or install anything from another computer. That stays with the people at the machine.</p>
      </div>
    </Dialog>
  );
}
