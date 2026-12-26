"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { Empty, Loaded, Panel, State } from "@/components/ui/panel";
import { yantra } from "@/lib/api";
import { moment } from "@/lib/format";
import { sentence, toneOf } from "@/lib/words";

/** Connections, faults, arming and changes, from the database. */
export function DeviceHistory({ id }: { id: string }) {
  const pages = useInfiniteQuery({
    queryKey: ["device-history", id], initialPageParam: undefined as number | undefined, refetchInterval: 10_000,
    queryFn: ({ pageParam }) => yantra.get("/api/v1/devices/{device}/history", { path: { device: id }, query: { limit: 50, ...(pageParam ? { before: pageParam } : {}) } }),
    getNextPageParam: (last) => last.next ?? undefined,
  });
  const query = { data: pages.data?.pages.flatMap((p) => p.items), error: pages.error, refetch: pages.refetch };
  return (
    <Panel title="Connection history" flush>
      <Loaded query={query} what="The history" empty={<Empty title="Nothing recorded yet" />}>{(items) => (
        <ol className="border-t">{items.map((e) => (
          <li key={e.id} className="grid grid-cols-[9.5rem_1fr] items-baseline gap-3 border-t px-4 py-2 first:border-t-0"><time className="tabular text-xs text-ink-3" dateTime={e.at}>{moment(e.at)}</time><span className="flex items-baseline gap-2"><State tone={toneOf(e.severity)}><span className="sr-only">{e.severity}</span></State><span className="min-w-0 break-words">{sentence(e)}</span></span></li>
        ))}</ol>
      )}</Loaded>
      {pages.hasNextPage && <div className="border-t p-3 text-center"><Button size="sm" busy={pages.isFetchingNextPage} onClick={() => void pages.fetchNextPage()}>Show older</Button></div>}
    </Panel>
  );
}
