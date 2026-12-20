import { t } from "../../i18n";
import type { JobEntry } from "../../jobs/store";
import { Notice } from "../ui/Notice";

type TerminalJobNoticeProps = {
  entry: JobEntry;
  error?: string;
};

/**
 * How a job ended, inside its model's row. The outcome is the bold line and
 * the server's sentence is written out under it, folded after five lines when
 * it is longer. It carries no actions: Continue and Delete are on the row
 * above, and twice was once too many (owner, 2026-12-11).
 */
export function TerminalJobNotice({ entry, error }: TerminalJobNoticeProps) {
  return (
    <Notice
      variant={entry.kind === "complete" ? "success" : entry.kind === "failed" ? "danger" : "info"}
      title={outcomeText(entry.kind)}
      details={error}
      inlineDetails
    />
  );
}

function outcomeText(kind: JobEntry["kind"]): string {
  if (kind === "complete") {
    return t.job.complete;
  }
  if (kind === "paused") {
    return t.job.paused;
  }
  if (kind === "scheduled") {
    return t.job.scheduled;
  }
  if (kind === "suspended") {
    return t.job.suspended;
  }
  return t.job.failed;
}
