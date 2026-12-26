import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import type { Metadata } from "next";
import { Suspense } from "react";
import { Console } from "@/components/pages/console";

export const metadata: Metadata = { title: "Console" };

/** The example programs of this repository, read while Studio is built, so that they are never out of date. */
const read = (folder: string, ending: string) => readdirSync(join(process.cwd(), "../..", folder)).filter((f) => f.endsWith(ending)).sort().map((f) => ({ name: f.slice(0, -ending.length), code: readFileSync(join(process.cwd(), "../..", folder, f), "utf8") }));
const python = read("examples/console", ".py").map((e) => ({ ...e, title: /^"""(.+?)"""/.exec(e.code)?.[1] ?? "", needs: /^# For: (\w+)/m.exec(e.code)?.[1] ?? "Device" })).sort((a, b) => a.code.length - b.code.length);

export default function Page() { return <Suspense><Console sources={{ python, typescript: read("sdk/typescript/examples", ".ts"), cpp: read("sdk/cpp/examples", ".cpp") }} /></Suspense>; }
