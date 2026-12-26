import type { SVGProps } from "react";
import type { Kind } from "@/lib/words";

/** Line drawings of machine types, on the same 24 px grid and stroke as the other icons. */
const DRAWINGS: Record<Kind, React.ReactNode> = {
  arm: <><path d="M4 21h9M8.5 21v-4" /><circle cx="8.5" cy="15" r="2" /><path d="m9.6 13.3 4-6.2" /><circle cx="14.7" cy="5.6" r="1.8" /><path d="m16.3 6.5 3 1.9M19.3 8.4v3.1M17.7 11.5h3.2v2.2M17.7 11.5v2.2" /></>,
  scara: <><path d="M3 21h8M7 21V7" /><path d="M5.2 7h8.6" /><circle cx="7" cy="5.3" r="1.7" /><circle cx="14" cy="7" r="1.7" /><path d="M15.7 7H20M18.5 4v13M16.9 17h3.2" /></>,
  gantry: <><path d="M4 21V5M20 21V5M2.5 21h3M18.5 21h3M3 5h18" /><rect x="9.5" y="3" width="5" height="4" rx="1" /><path d="M12 7v7M10 16.5V14h4v2.5" /></>,
  rover: <><rect x="4" y="8" width="16" height="7" rx="2" /><circle cx="8" cy="17" r="2.5" /><circle cx="16" cy="17" r="2.5" /><path d="M10 8V5.5h4V8M9 5.5h6M16 11.5h1" /></>,
  humanoid: <><circle cx="12" cy="4.5" r="2" /><path d="M8.5 8.5h7v6h-7zM8.5 9.5 6 13l1 3M15.5 9.5 18 13l-1 3M10 14.5V21M14 14.5V21M8.8 21H10M14 21h1.2" /></>,
  quadruped: <><path d="M5 9h11v4H5zM16 10l3-2.5h2V10l-2 1.5M6 13l-1.5 3.5L6 20M9 13l-1.2 3.5L9 20M13 13l-1.2 3.5L13 20M15.5 13l-1.2 3.5 1.2 3.5" /></>,
  board: <><rect x="4" y="5" width="16" height="14" rx="1.5" /><path d="M8 5V3M11 5V3M14 5V3M17 5V3M8 21v-2M11 21v-2M14 21v-2M4 9H2.5v3.5H4" /><rect x="10" y="10" width="6" height="4" rx=".5" /></>,
  computer: <><rect x="3" y="5" width="18" height="12" rx="1.5" /><path d="M9 21h6M12 17v4M7 9h4M7 12h7" /></>,
  camera: <><rect x="3" y="7" width="13" height="10" rx="2" /><path d="m16 11 5-3v8l-5-3" /></>,
  device: <><rect x="4" y="4" width="16" height="16" rx="2" /><path d="M9 9h6v6H9z" /></>,
};

export function Glyph({ kind, className, ...rest }: SVGProps<SVGSVGElement> & { kind: Kind }) {
  return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.5} strokeLinecap="round" strokeLinejoin="round" aria-hidden className={className} {...rest}>{DRAWINGS[kind]}</svg>;
}

/** The mark of YantraStack: a two-link arm that forms a Y, with its joint in orange. */
export function Mark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" className={className} aria-hidden>
      <path d="M12 21v-8L5 4M12 13l7-9" stroke="currentColor" strokeWidth={3} strokeLinecap="square" strokeLinejoin="miter" />
      <circle cx="12" cy="13" r="3.5" fill="#ff641f" />
    </svg>
  );
}
