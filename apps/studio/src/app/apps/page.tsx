import type { Metadata } from "next";
import { Suspense } from "react";
import { Apps } from "@/components/pages/apps";

export const metadata: Metadata = { title: "Applications" };
export default function Page() { return <Suspense><Apps /></Suspense>; }
