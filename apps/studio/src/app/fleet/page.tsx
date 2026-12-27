import type { Metadata } from "next";
import { Suspense } from "react";
import { Fleet } from "@/components/pages/fleet";

export const metadata: Metadata = { title: "Fleet" };
export default function Page() { return <Suspense><Fleet /></Suspense>; }
