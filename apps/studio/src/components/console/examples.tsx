"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Code } from "@/components/ui/code";
import { Segmented } from "@/components/ui/input";
import { capital, plain } from "@/lib/words";
import { DRAFT, type Example } from "./program.tsx";

export interface Sources { python: Example[]; typescript: { name: string; code: string }[]; cpp: { name: string; code: string }[] }
/** How to run one of the files by hand, from the folder of this repository. */
const RUN: Record<keyof Sources, string[]> = {
  python: ["yantra run examples/console/read_sensors.py --device uno-1"],
  typescript: ["cd sdk/typescript", "YANTRA_TOKEN=... node examples/pick-and-place.ts sim-arm-01 orange_block shelf_2"],
  cpp: ["scripts/build.sh release", "build/release/examples/pick_and_place sim-arm-01 orange_block shelf_2"],
};

/** The same few tasks in every language of the SDK. These files are run by the automatic tests. */
export function Examples({ sources, onOpen }: { sources: Sources; onOpen: () => void }) {
  const [language, setLanguage] = useState<keyof Sources>("python");
  return (
    <div className="min-h-0 flex-1 overflow-y-auto p-5"><div className="mx-auto grid max-w-4xl gap-5">
      <div className="flex flex-wrap items-center justify-between gap-3"><Segmented label="Language" value={language} onChange={setLanguage} options={[{ value: "python", label: "Python" }, { value: "typescript", label: "TypeScript" }, { value: "cpp", label: "C++" }]} /></div>
      <section className="grid gap-2"><h2 className="text-base">Run one in a terminal</h2><Code>{RUN[language].join("\n")}</Code>{language === "typescript" && <p className="text-xs text-ink-3">The token comes from Settings, Security.</p>}</section>
      {sources[language].map((e) => (
        <section key={e.name} className="grid gap-2">
          <div className="flex items-end justify-between gap-3"><div><h2 className="text-base">{capital(plain(e.name.replaceAll("-", " ")))}</h2>{"title" in e && <p className="text-ink-2">{e.title}</p>}</div>{language === "python" && <Button size="sm" onClick={() => { localStorage.setItem(DRAFT, e.code); onOpen(); }}>Open in the editor</Button>}</div>
          <Code>{e.code}</Code>
        </section>
      ))}
    </div></div>
  );
}
