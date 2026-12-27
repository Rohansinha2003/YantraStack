"use client";

import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/input";
import { Confirm } from "@/components/ui/overlay";
import { State } from "@/components/ui/panel";
import { useAction, useCan, yantra } from "@/lib/api";
import { ago } from "@/lib/format";
import { ALLOWED, short, useMembership, type Allow } from "./data.ts";

/** Shown on a computer that reports to another one: to whom, and what that one may do here. */
export function MembershipBar() {
  const member = useMembership().data?.membership, admin = useCan("admin");
  const permit = useAction((allow: Allow) => yantra.put("/api/v1/fleet/membership", { body: { allow } }), { stale: ["fleet"], done: (m) => `${short(m.hub_name)} may now ${m.allow === "stop" ? "watch and stop" : m.allow} here` });
  const leave = useAction(() => yantra.delete("/api/v1/fleet/membership"), { stale: ["fleet"], done: "This computer no longer reports to another one" });
  if (!member) return null;
  return (
    <section aria-label="Membership" className="flex flex-wrap items-center gap-x-6 gap-y-2 border-b bg-surface px-5 py-3">
      <div className="min-w-0 flex-1 basis-72">
        <p>This computer reports to <span className="font-medium">{short(member.hub_name)}</span> as <span className="font-medium">{member.name}</span></p>
        <p className="truncate text-xs text-ink-3" title={member.hub}>{member.hub}</p>
      </div>
      <State tone={member.connected ? "good" : "warn"} className="text-ink-2">{member.connected ? "Connected" : `No contact${member.last_contact_at ? `, last ${ago(member.last_contact_at)}` : ""}`}</State>
      <div className="flex items-center gap-2">
        <span className="text-ink-2">It may</span>
        <Select aria-label="What the other computer may do here" className="w-40" disabled={!admin || permit.isPending} value={member.allow} onChange={(v) => permit.mutate(v as Allow)} options={(Object.keys(ALLOWED) as Allow[]).map((value) => ({ value, label: ALLOWED[value].label, note: ALLOWED[value].about }))} />
        {admin && <Confirm title={`Leave the fleet of ${short(member.hub_name)}`} action="Leave" onConfirm={() => leave.mutate()} trigger={<Button>Leave</Button>}><p>It no longer sees this computer. What it has already recorded stays there. To come back you need a new code.</p></Confirm>}
      </div>
      {!member.connected && member.message && <p className="basis-full text-ink-2">{member.message}</p>}
    </section>
  );
}
