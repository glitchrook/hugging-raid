import { t } from "../i18n";
import { useJobs } from "../jobs/store";
import type { JobEntryKind } from "../jobs/store";

/**
 * The one live region for job state changes, for assistive technology. It
 * took the place of the dock's (owner, 2026-12-09): a job is shown in its
 * model's expanded row.
 */
export function JobAnnouncements() {
  const { stateChanges } = useJobs();
  const text = stateChanges
    .map((change) => t.activity.announcement(change.repoId, stateText(change.kind)))
    .join(" ");

  return (
    <p className="sr-only" aria-label={t.activity.liveLabel} aria-live="polite">
      {text}
    </p>
  );
}

function stateText(kind: JobEntryKind): string {
  if (kind === "connecting") {
    return t.job.connecting;
  }
  if (kind === "reconnecting") {
    return t.activity.reconnecting;
  }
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
  if (kind === "failed") {
    return t.job.failed;
  }
  return t.states.modelState("in_progress");
}
