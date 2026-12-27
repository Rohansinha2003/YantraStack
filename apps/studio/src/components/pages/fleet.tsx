"use client";

import { Network, Plus } from "lucide-react";
import Link from "next/link";
import { useCallback } from "react";
import { AddComputer } from "@/components/fleet/add";
import { short, stateOf, useNodes, type Computer } from "@/components/fleet/data";
import { ComputerDetails } from "@/components/fleet/details";
import { MembershipBar } from "@/components/fleet/membership";
import { useAddress } from "@/components/shell/hooks";
import { Page } from "@/components/shell/shell";
import { Button } from "@/components/ui/button";
import { Empty, Loaded, State } from "@/components/ui/panel";
import { useCan } from "@/lib/api";
import { plural } from "@/lib/format";
import { cn } from "@/lib/utils";

export function Fleet() {
  const nodes = useNodes(), admin = useCan("admin"), [id, choose] = useAddress("computer"), [adding, setAdding] = useAddress("add");
  const others = nodes.data?.filter((n) => !n.local) ?? [], shown = others.find((n) => n.id === id) ?? others[0];
  const close = useCallback(() => setAdding(null), [setAdding]), joined = useCallback((node: string) => { setAdding(null); choose(node); }, [setAdding, choose]);
  const add = admin && <Button variant={others.length ? "secondary" : "primary"} onClick={() => setAdding("1")}><Plus aria-hidden />Add a computer</Button>;
  return (
    <Page flush title="Fleet" note={others.length > 0 && <span>{others.filter((n) => n.online).length} of {plural(others.length, "member")} online</span>} actions={others.length > 0 && add}>
      <div className="flex min-h-0 flex-1 flex-col">
        <MembershipBar />
        {!shown ? (
          <div className="grid flex-1 place-items-center"><Loaded query={nodes} what="The fleet">{() => (
            <Empty title="No other computer reports to this one" icon={<Network />} action={add}>Let your other robots&apos; computers report here. You then see their machines and tasks in one place, and can stop them.</Empty>
          )}</Loaded></div>
        ) : (
          <div className="flex min-h-0 flex-1 max-lg:flex-col">
            <nav aria-label="Computers" className="min-h-0 shrink-0 overflow-y-auto border-line bg-surface p-2 max-lg:max-h-60 max-lg:border-b lg:w-72 lg:border-r">
              <ul className="grid gap-0.5" role="list">{nodes.data!.map((n) => <li key={n.id}>{n.local ? <Link href="/" className={row}><Row of={n} /></Link> : <button type="button" aria-current={n.id === shown.id ? "true" : undefined} onClick={() => choose(n.id)} className={cn(row, n.id === shown.id && "bg-accent-wash hover:bg-accent-wash")}><Row of={n} /></button>}</li>)}</ul>
            </nav>
            <ComputerDetails key={shown.id} computer={shown} onRemoved={() => choose(null)} />
          </div>
        )}
      </div>
      <AddComputer open={adding !== null} onClose={close} onJoined={joined} />
    </Page>
  );
}

const row = "focus-inset grid w-full grid-cols-[1fr_auto] items-baseline gap-x-3 rounded-md px-3 py-2 text-left hover:bg-hover";
function Row({ of: n }: { of: Computer }) {
  const state = stateOf(n);
  return (
    <>
      <span className="truncate font-medium">{short(n.name)}</span><State tone={state.tone} className="text-xs text-ink-2">{state.text}</State>
      <span className="col-span-2 flex flex-wrap gap-x-3 text-xs text-ink-3">
        {n.local && <span>This computer</span>}<span>{plural(n.devices, "machine")}{n.hardware > 0 && `, ${n.hardware} hardware`}</span>
        {n.active_tasks > 0 && <span className="text-accent-ink">{plural(n.active_tasks, "task")} running</span>}{n.faulted > 0 && <State tone="crit">{plural(n.faulted, "fault")}</State>}{n.armed > 0 && <State tone="hot">{n.armed} armed</State>}
      </span>
    </>
  );
}
