"use client";

import { TriangleAlert } from "lucide-react";
import { useEffect } from "react";
import { Page } from "@/components/shell/shell";
import { Button } from "@/components/ui/button";
import { Code } from "@/components/ui/code";
import { Empty } from "@/components/ui/panel";

/** Shown in place of a page that failed. The navigation and the status bar keep working, and so does every machine. */
export default function Failed({ error, retry }: { error: Error; retry: () => void }) {
  useEffect(() => { console.error(error); }, [error]);
  return (
    <Page title="This page has failed">
      <Empty title="A mistake in Studio, not in a machine" icon={<TriangleAlert />} action={<Button variant="primary" onClick={retry}>Open it again</Button>}>Running tasks are not affected. The other pages still work.</Empty>
      <div className="mx-auto max-w-2xl"><Code max="16rem">{error.stack ?? error.message}</Code></div>
    </Page>
  );
}
