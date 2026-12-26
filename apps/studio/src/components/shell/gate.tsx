"use client";

import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { YantraError } from "@yantrastack/sdk";
import { Mark } from "@/components/machine/glyph";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/input";
import { Loading, Note } from "@/components/ui/panel";
import { queries, useMe, yantra } from "@/lib/api";

/** Shows the pages only to someone who is signed in. A link from `yantra studio` signs in by itself. */
export function Gate({ children }: { children: ReactNode }) {
  const me = useMe();
  const [redeeming, setRedeeming] = useState(true), [problem, setProblem] = useState("");
  useEffect(() => {
    const code = new URLSearchParams(location.hash.slice(1)).get("code");
    if (!code) { setRedeeming(false); return; }
    history.replaceState(null, "", location.pathname + location.search); // a code works once, so it need not stay in the address
    yantra.post("/api/v1/auth/code", { body: { code } })
      .then((who) => { queries.setQueryData(["me"], who); yantra.stream.retry(); })
      .catch((e: unknown) => setProblem(e instanceof YantraError ? e.message : "The link could not be used."))
      .finally(() => setRedeeming(false));
  }, []);

  if (me.data) return <>{children}</>;
  if (redeeming || me.isPending) return <main className="grid h-dvh place-items-center"><Loading>Connecting</Loading></main>;
  if (!(me.error instanceof YantraError) || me.error.status !== 401) return <Unreachable retry={() => void me.refetch()} message={me.error?.message ?? ""} />;
  return <SignIn problem={problem} />;
}

function Frame({ title, children }: { title: string; children: ReactNode }) {
  return (
    <main className="grid h-dvh grid-cols-1 bg-surface lg:grid-cols-[minmax(24rem,2fr)_3fr]">
      <div className="flex items-center justify-center p-8">
        <div className="grid w-full max-w-80 gap-6">
          <div className="flex items-center gap-2.5"><Mark className="size-6" /><span className="text-lg font-semibold">Yantra Studio</span></div>
          <h1 className="text-2xl">{title}</h1>
          {children}
        </div>
      </div>
      <Drawing />
    </main>
  );
}

function SignIn({ problem }: { problem: string }) {
  const [name, setName] = useState(""), [password, setPassword] = useState(""), [error, setError] = useState(problem), [busy, setBusy] = useState(false);
  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      queries.setQueryData(["me"], await yantra.post("/api/v1/auth/login", { body: { name, password } }));
      yantra.stream.retry();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally { setBusy(false); }
  }
  return (
    <Frame title="Sign in to this computer">
      <form onSubmit={submit} className="grid gap-4">
        {error && <Note tone="crit">{error}</Note>}
        <Field label="Name">{(ids) => <Input {...ids} value={name} onChange={(e) => setName(e.target.value)} autoComplete="username" autoCapitalize="none" autoFocus required />}</Field>
        <Field label="Password">{(ids) => <Input {...ids} type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required />}</Field>
        <Button type="submit" variant="primary" busy={busy}>Sign in</Button>
      </form>
      <p className="text-ink-2">No password yet? Run this in a terminal on this computer. It opens a page that signs you in once.</p>
      <code className="-mt-3 rounded-md border bg-inset px-3 py-2 font-mono text-xs">yantra studio</code>
    </Frame>
  );
}

function Unreachable({ retry, message }: { retry: () => void; message: string }) {
  useEffect(() => { const t = setInterval(retry, 3000); return () => clearInterval(t); }, [retry]);
  return (
    <Frame title="The service does not answer">
      <p className="text-ink-2">{message} This page connects again by itself.</p>
      <Button onClick={retry}>Try now</Button>
    </Frame>
  );
}

/** The sign-in picture: a two-link arm as a technical drawing. Solid is where it is, dashed is where it could be. */
function Drawing() {
  return (
    <div className="relative hidden overflow-hidden bg-navy text-white lg:block">
      <svg viewBox="0 0 800 900" preserveAspectRatio="xMidYMid slice" className="absolute inset-0 size-full" aria-hidden>
        <defs><pattern id="paper" width="40" height="40" patternUnits="userSpaceOnUse"><path d="M40 0H0V40" fill="none" stroke="#1b2b48" strokeWidth="1" /></pattern></defs>
        <rect width="800" height="900" fill="url(#paper)" />
        <g fill="none" stroke="#5b7dff" strokeWidth="1.5" strokeDasharray="7 6">
          <path d="M80 690a340 340 0 0 1 680 0" />
          <path d="M250 690a170 170 0 0 1 340 0" opacity=".6" />
          <path d="M420 690 552 496 700 560M420 690l-50-226 128-104" opacity=".55" />
          <circle cx="552" cy="496" r="20" opacity=".55" /><circle cx="370" cy="464" r="20" opacity=".55" />
        </g>
        <g stroke="#edf2fa" strokeLinejoin="round" fill="#0a1426" strokeWidth="2">
          <path d="M330 760h180v-24H330zM364 736l18-60h76l18 60z" />
          <path d="M404 682 476 470l40 14-72 212z" /><path d="m482 494 134-96-20-30-136 98z" />
          <circle cx="424" cy="688" r="30" /><circle cx="496" cy="478" r="26" /><circle cx="606" cy="382" r="16" />
          <path d="m614 368 40-22 8 14-36 24zM622 392l34 26-10 14-36-28z" />
        </g>
        <circle cx="496" cy="478" r="10" fill="#ff641f" /><circle cx="424" cy="688" r="10" fill="#ff641f" />
        <g stroke="#a9b6cb" strokeWidth="1"><path d="M200 760h440M424 688h190M424 688 512 430" strokeDasharray="14 4 3 4" opacity=".7" /><path d="M560 688a136 136 0 0 0-92-129" fill="none" /></g>
        <g fill="#a9b6cb" fontFamily="var(--font-mono)" fontSize="13"><text x="556" y="628">71.2°</text><text x="596" y="344">tool</text><text x="128" y="590">reach</text></g>
      </svg>
      <p className="absolute right-8 bottom-8 left-8 max-w-md text-lg text-white">One program, different machines. What is planned is dashed, what is real is solid.</p>
    </div>
  );
}
