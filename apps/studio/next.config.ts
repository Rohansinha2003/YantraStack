import path from "node:path";
import type { NextConfig } from "next";
import { PHASE_DEVELOPMENT_SERVER } from "next/constants";

/** Studio is exported as plain files, which the YantraStack service delivers together with its API. */
export default function config(phase: string): NextConfig {
  const shared: NextConfig = { reactStrictMode: true, trailingSlash: true, agentRules: false, experimental: { agentUpgrade: false }, turbopack: { root: path.join(import.meta.dirname, "../..") } };
  if (phase !== PHASE_DEVELOPMENT_SERVER) return { ...shared, output: "export" };
  // While developing, the pages come from Next and everything else from a running service.
  const service = process.env.YANTRA_URL ?? "http://127.0.0.1:8787";
  return { ...shared, skipTrailingSlashRedirect: true, rewrites: async () => [{ source: "/api/:path*", destination: `${service}/api/:path*` }] };
}
