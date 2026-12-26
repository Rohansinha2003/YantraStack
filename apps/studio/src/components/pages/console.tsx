"use client";

import { Examples, type Sources } from "@/components/console/examples";
import { Explorer } from "@/components/console/explorer";
import { Events, Logs } from "@/components/console/feeds";
import { Program } from "@/components/console/program";
import { useAddress } from "@/components/shell/hooks";
import { Page } from "@/components/shell/shell";
import { TabPanel, Tabs } from "@/components/ui/panel";

const panel = "flex min-h-0 flex-1 flex-col overflow-hidden data-[state=inactive]:hidden";

export function Console({ sources }: { sources: Sources }) {
  const [tab, setTab] = useAddress("tab", "program");
  return (
    <Page flush title="Console">
      <Tabs value={tab} onChange={setTab} className="flex-1" bar="bg-surface px-5" tabs={[{ value: "program", label: "Program" }, { value: "events", label: "Events" }, { value: "logs", label: "Runtime log" }, { value: "api", label: "API explorer" }, { value: "examples", label: "Examples" }]}>
        <TabPanel value="program" className={panel}><Program examples={sources.python} /></TabPanel>
        <TabPanel value="events" className={panel}><Events /></TabPanel>
        <TabPanel value="logs" className={panel}><Logs /></TabPanel>
        <TabPanel value="api" className={panel}><Explorer /></TabPanel>
        <TabPanel value="examples" className={panel}><Examples sources={sources} onOpen={() => setTab("program")} /></TabPanel>
      </Tabs>
    </Page>
  );
}
