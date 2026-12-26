import type { Metadata } from "next";
import { Suspense } from "react";
import { Workspace } from "@/components/pages/workspace";

export const metadata: Metadata = { title: "Workspace" };
export default function Page() { return <Suspense><Workspace /></Suspense>; }
