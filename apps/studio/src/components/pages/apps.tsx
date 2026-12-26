"use client";

import { AppWindow } from "lucide-react";
import { Available, Installed } from "@/components/apps/details";
import { AppList, useRegistry } from "@/components/apps/list";
import { useAddress } from "@/components/shell/hooks";
import { Page } from "@/components/shell/shell";
import { Empty, Loaded } from "@/components/ui/panel";
import { useApps } from "@/lib/api";
import { plural } from "@/lib/format";

export function Apps() {
  const apps = useApps(), registry = useRegistry(), [wanted, choose] = useAddress("app"), name = wanted ?? apps.data?.[0]?.name ?? registry.data?.[0]?.name ?? null;
  const running = apps.data?.filter((a) => a.run).length ?? 0, installed = apps.data?.some((a) => a.name === name), item = registry.data?.find((p) => p.name === name);
  return (
    <Page flush title="Applications" note={apps.data && <span>{plural(apps.data.length, "application")} installed{running > 0 && `, ${running} running`}</span>}>
      <div className="flex min-h-0 flex-1 max-lg:flex-col">
        <div className="flex min-h-0 shrink-0 border-line bg-surface max-lg:h-64 max-lg:border-b lg:w-72 lg:border-r"><AppList apps={apps.data} packages={registry.data} chosen={name} onChoose={choose} /></div>
        {name && installed ? <Installed key={name} name={name} packages={registry.data} onRemoved={() => choose(null)} /> : name && item && apps.data ? <Available key={name} item={item} onInstalled={() => choose(name)} /> : (
          <div className="grid flex-1 place-items-center"><Loaded query={{ data: apps.data && registry.data, error: apps.error ?? registry.error, refetch: () => { void apps.refetch(); void registry.refetch(); } }} what="The applications">{() => <Empty title={name ? `There is no application called ${name}` : "There is no application yet"} icon={<AppWindow />}>Packages have the ending .yapp. Make your own with "yantra new app".</Empty>}</Loaded></div>
        )}
      </div>
    </Page>
  );
}
