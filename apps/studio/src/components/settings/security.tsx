"use client";

import { Ellipsis, KeyRound, Lock, LockOpen, Plus, Trash2, UserPlus } from "lucide-react";
import { useState } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import type { Schemas } from "@yantrastack/sdk";
import { Button } from "@/components/ui/button";
import { Code } from "@/components/ui/code";
import { Field, Input, Select } from "@/components/ui/input";
import { Dialog, Menu } from "@/components/ui/overlay";
import { Badge, Empty, Loaded, Note, State, Table } from "@/components/ui/panel";
import { useAction, useCan, useMe, yantra } from "@/lib/api";
import { ago, moment } from "@/lib/format";
import { capital, owner, plain } from "@/lib/words";
import { Section } from "./parts.tsx";

type User = Schemas["UserOut"];
type Role = User["role"];
const ROLES: { value: Role; label: string; note: string }[] = [
  { value: "viewer", label: "Viewer", note: "Can look, but not change or move anything" }, { value: "operator", label: "Operator", note: "Can also connect machines, run tasks and start applications" }, { value: "admin", label: "Administrator", note: "Can do everything, including users, safety and updates" },
];
const RANK = { viewer: 0, operator: 1, admin: 2 }, nameOf = (role: Role) => ROLES.find((r) => r.value === role)!.label;

export function Security() {
  const admin = useCan("admin");
  return <>{admin && <Users />}<Tokens />{admin && <Audit />}</>;
}

function Users() {
  const me = useMe().data, users = useQuery({ queryKey: ["users"], queryFn: () => yantra.get("/api/v1/users") }), [open, setOpen] = useState<User | "new" | null>(null), [removing, setRemoving] = useState<User | null>(null);
  const lock = useAction((u: User) => yantra.patch("/api/v1/users/{name}", { path: { name: u.name }, body: { disabled: !u.disabled } }), { stale: ["users"], done: (_, u) => (u.disabled ? `${u.name} can sign in again` : `${u.name} is locked and signed out`) });
  const remove = useAction((u: User) => yantra.delete("/api/v1/users/{name}", { path: { name: u.name } }), { stale: ["users"], done: (_, u) => `${u.name} was removed` });
  return (
    <Section title="People" actions={<Button size="sm" onClick={() => setOpen("new")}><UserPlus aria-hidden />Add a person</Button>}>
      <Loaded query={users} what="The people">{(all) => (
        <Table className="[&_td:first-child]:pl-0 [&_td:last-child]:pr-0 [&_th:first-child]:pl-0"><thead><tr><th>Name</th><th>Role</th><th>State</th><th>Last signed in</th><th><span className="sr-only">Actions</span></th></tr></thead><tbody>{all.map((u) => (
          <tr key={u.name}><td className="font-medium">{u.name}{u.name === me?.name && <Badge className="ml-2">You</Badge>}</td><td>{nameOf(u.role)}</td><td><State tone={u.disabled ? "warn" : "good"}>{u.disabled ? "Locked" : u.has_password ? "Active" : "Only by one-time link"}</State></td><td className="text-ink-2">{u.last_login_at ? capital(ago(u.last_login_at)) : "Never"}</td>
            <td className="text-right"><Menu trigger={<Button size="icon-sm" variant="ghost" aria-label={`Actions for ${u.name}`}><Ellipsis /></Button>} items={[{ label: "Change role or password", icon: <KeyRound />, onSelect: () => setOpen(u) }, { label: u.disabled ? "Unlock" : "Lock", icon: u.disabled ? <LockOpen /> : <Lock />, onSelect: () => lock.mutate(u), disabled: u.name === me?.name }, "line", { label: "Remove", icon: <Trash2 />, danger: true, onSelect: () => setRemoving(u), disabled: u.name === me?.name }]} /></td></tr>
        ))}</tbody></Table>
      )}</Loaded>
      {open && <Person user={open === "new" ? null : open} onClose={() => setOpen(null)} />}
      <Dialog open={!!removing} onOpenChange={() => setRemoving(null)} title={`Remove ${removing?.name}`} footer={<><Button onClick={() => setRemoving(null)}>Keep</Button><Button variant="danger" onClick={() => { remove.mutate(removing!); setRemoving(null); }}>Remove</Button></>}><p className="text-ink-2">Their sessions and API tokens end at once. What they did stays in the audit log.</p></Dialog>
    </Section>
  );
}

function Person({ user, onClose }: { user: User | null; onClose: () => void }) {
  const [name, setName] = useState(""), [role, setRole] = useState<Role>(user?.role ?? "viewer"), [password, setPassword] = useState(""), short = password !== "" && password.length < 10;
  const save = useAction(() => (user ? yantra.patch("/api/v1/users/{name}", { path: { name: user.name }, body: { role: role === user.role ? null : role, password: password || null } }) : yantra.post("/api/v1/users", { body: { name: name.trim(), password, role } })), { stale: ["users"], quiet: true, done: user ? `${user.name} was changed and has to sign in again` : `${name.trim()} can sign in now`, onDone: onClose });
  const ready = user ? (role !== user.role || password !== "") && !short : name.trim() !== "" && password.length >= 10;
  return (
    <Dialog open onOpenChange={onClose} title={user ? `Change ${user.name}` : "Add a person"} footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" busy={save.isPending} disabled={!ready} onClick={() => save.mutate()}>{user ? "Save" : "Add"}</Button></>}>
      <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); if (ready) save.mutate(); }}>
        {!user && <Field label="Name">{(ids) => <Input {...ids} value={name} maxLength={64} autoComplete="off" spellCheck={false} onChange={(e) => setName(e.target.value)} />}</Field>}
        <Field label="Role" hint={ROLES.find((r) => r.value === role)!.note}>{(ids) => <Select {...ids} value={role} onChange={(v) => setRole(v as Role)} options={ROLES} />}</Field>
        <Field label={user ? "New password" : "Password"} hint={user ? "Leave it empty to keep the old one" : "At least 10 characters"} error={short ? "At least 10 characters" : undefined}>{(ids) => <Input {...ids} type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />}</Field>
        {save.error && <Note tone="crit" title="It was not saved">{save.error.message}</Note>}
        <button type="submit" hidden />
      </form>
    </Dialog>
  );
}

function Tokens() {
  const tokens = useQuery({ queryKey: ["tokens"], queryFn: () => yantra.get("/api/v1/auth/tokens") }), [adding, setAdding] = useState(false);
  const revoke = useAction((id: string) => yantra.delete("/api/v1/auth/tokens/{token_id}", { path: { token_id: id } }), { stale: ["tokens"], done: "It no longer works" });
  return (
    <Section title="Your sessions and API tokens" note="A token lets a program use the API in your name, with your role or a lower one." actions={<Button size="sm" onClick={() => setAdding(true)}><Plus aria-hidden />Create a token</Button>}>
      <Loaded query={tokens} what="The tokens">{(all) => (
        <Table className="[&_td:first-child]:pl-0 [&_td:last-child]:pr-0 [&_th:first-child]:pl-0"><thead><tr><th>Name</th><th>Role</th><th>Last used</th><th>Ends</th><th><span className="sr-only">Actions</span></th></tr></thead><tbody>{all.map((t) => (
          <tr key={t.id}><td className="font-medium">{t.kind === "api" ? t.label : `Browser session, by ${t.label}`}{t.current && <Badge className="ml-2">This one</Badge>}</td><td>{nameOf(t.role)}</td><td className="text-ink-2">{t.last_used_at ? capital(ago(t.last_used_at)) : "Never"}</td><td className="tabular text-ink-2">{moment(t.expires_at)}</td><td className="text-right">{!t.current && <Button size="sm" variant="ghost" onClick={() => revoke.mutate(t.id)}>End</Button>}</td></tr>
        ))}</tbody></Table>
      )}</Loaded>
      {adding && <NewToken onClose={() => setAdding(false)} />}
    </Section>
  );
}

function NewToken({ onClose }: { onClose: () => void }) {
  const me = useMe().data, [label, setLabel] = useState(""), [role, setRole] = useState<Role>("viewer"), [days, setDays] = useState("90");
  const create = useAction(() => yantra.post("/api/v1/auth/tokens", { body: { label: label.trim(), role, days: Number(days) } }), { stale: ["tokens"], quiet: true });
  if (create.data) return <Dialog open onOpenChange={onClose} title="Copy the token now" description="It is shown only once. Keep it like a password." footer={<Button variant="primary" onClick={onClose}>Done</Button>}><Code>{create.data.token}</Code></Dialog>;
  return (
    <Dialog open onOpenChange={onClose} title="Create an API token" footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" busy={create.isPending} disabled={!label.trim()} onClick={() => create.mutate()}>Create</Button></>}>
      <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); if (label.trim()) create.mutate(); }}>
        <Field label="What it is for">{(ids) => <Input {...ids} value={label} maxLength={100} placeholder="Grafana" onChange={(e) => setLabel(e.target.value)} />}</Field>
        <Field label="Role" hint={ROLES.find((r) => r.value === role)!.note}>{(ids) => <Select {...ids} value={role} onChange={(v) => setRole(v as Role)} options={ROLES.filter((r) => RANK[r.value] <= RANK[me?.role ?? "viewer"])} />}</Field>
        <Field label="Works for">{(ids) => <Select {...ids} value={days} onChange={setDays} options={[{ value: "1", label: "1 day" }, { value: "30", label: "30 days" }, { value: "90", label: "90 days" }, { value: "365", label: "1 year" }]} />}</Field>
        {create.error && <Note tone="crit" title="It was not created">{create.error.message}</Note>}
      </form>
    </Dialog>
  );
}

const ACTIONS: Record<string, string> = {
  "auth.login": "Signed in", "users.add": "Added a person", "users.update": "Changed a person", "users.remove": "Removed a person", "users.password": "Changed their password", "tokens.create": "Created a token", "tokens.revoke": "Ended a token or session",
  "apps.install": "Installed an application", "apps.uninstall": "Removed an application", "apps.start": "Started an application", "apps.stop": "Stopped an application", "config.set": "Changed a setting", "devices.add": "Added a machine", "devices.remove": "Removed a machine",
  "devices.arm": "Armed a machine", "devices.disarm": "Disarmed a machine", "devices.commission": "Commissioned a machine", "tasks.start": "Started a task", "tasks.cancel": "Stopped a task", "backup.create": "Made a backup", "backup.restore": "Restored a backup", "backup.delete": "Deleted a backup",
  "system.restart": "Restarted the runtime", "retention.set": "Changed how long records are kept", "firmware.install": "Wrote firmware to a board", "updates.install": "Installed an update", "updates.rollback": "Went back to the version before",
};
function Audit() {
  const pages = useInfiniteQuery({ queryKey: ["audit"], initialPageParam: undefined as number | undefined, queryFn: ({ pageParam }) => yantra.get("/api/v1/audit", { query: { limit: 25, ...(pageParam ? { before: pageParam } : {}) } }), getNextPageParam: (last) => last.next ?? undefined });
  return (
    <Section title="Audit log" note="Who did what. Entries cannot be changed or deleted here.">
      <Loaded query={{ data: pages.data?.pages.flatMap((p) => p.items), error: pages.error, refetch: pages.refetch }} what="The audit log" empty={<Empty title="Nothing yet" />}>{(items) => (
        <Table className="[&_td:first-child]:pl-0 [&_td:last-child]:pr-0 [&_th:first-child]:pl-0"><thead><tr><th>Time</th><th>Who</th><th>What</th><th>On</th><th>Result</th></tr></thead><tbody>{items.map((e) => (
          <tr key={e.id}><td className="tabular whitespace-nowrap text-ink-2">{moment(e.at)}</td><td>{e.actor === "local" ? "Command line" : owner(e.actor)}</td><td>{ACTIONS[e.action] ?? plain(e.action.replaceAll(".", " "))}</td><td className="max-w-48 truncate" title={JSON.stringify(e.details)}>{e.action === "auth.login" ? `With a ${e.target}` : e.target}</td><td><State tone={e.outcome === "ok" ? "good" : "warn"}>{e.outcome === "ok" ? "Done" : "Refused"}</State></td></tr>
        ))}</tbody></Table>
      )}</Loaded>
      {pages.hasNextPage && <div className="border-t pt-3 text-center"><Button size="sm" busy={pages.isFetchingNextPage} onClick={() => void pages.fetchNextPage()}>Show older</Button></div>}
    </Section>
  );
}
