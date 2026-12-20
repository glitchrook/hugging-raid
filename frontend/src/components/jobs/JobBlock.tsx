import { useEffect, useState } from "react";
import type { JobView } from "../../api/endpoints";
import { hasVanishedJob, isJobRunning, isWaitingKind, useModelJob } from "../../jobs/store";
import type { JobEntry, JobEntryKind } from "../../jobs/store";
import { t } from "../../i18n";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { Notice } from "../ui/Notice";
import { Spinner } from "../ui/Spinner";
import { IconButton } from "../ui/IconButton";
import { AlertIcon, CheckIcon, ClockIcon, PauseIcon, SpinnerIcon } from "../ui/icons";
import { JobProgress } from "./JobProgress";
import { TerminalJobNotice } from "./TerminalJobNotice";
import { useJobActions } from "./useJobActions";

type JobBlockProps = {
  entry: JobEntry;
};

/**
 * One job: its progress while it runs, and its outcome with Continue and
 * delete once it has stopped. It lives inside the model's expanded row
 * (owner, 2026-12-09: the dock that used to carry it was redundant).
 */
export function JobBlock({ entry }: JobBlockProps) {
  const actions = useJobActions({ entry });
  const [confirmingPause, setConfirmingPause] = useState(false);
  const job = entry.job;
  const terminal = isTerminalKind(entry.kind);
  const name = job?.repo_id ?? entry.repoId;

  return (
    <article className="job-block" aria-labelledby={`job-${entry.repoId}-heading`}>
      <header className="job-block-header">
        <span className="job-block-icon" data-kind={entry.kind}>
          {entry.kind === "complete" ? (
            <CheckIcon />
          ) : entry.kind === "failed" || entry.kind === "paused" ? (
            <AlertIcon />
          ) : entry.kind === "scheduled" || entry.kind === "suspended" ? (
            <ClockIcon />
          ) : (
            <SpinnerIcon />
          )}
        </span>
        <h3 id={`job-${entry.repoId}-heading`}>{job?.repo_id ?? entry.repoId}</h3>
        {!terminal && <p className="muted job-block-state">{stateText(entry)}</p>}
      </header>
      {actions.actionError !== null && (
        <Notice variant="danger" title={t.job.actionFailedTitle} error={actions.actionError} />
      )}
      {terminal && <TerminalJobNotice entry={entry} error={entry.error ?? undefined} />}
      {job === null && !terminal && <Spinner label={t.job.connecting} />}
      {job !== null && <JobProgress job={job} />}
      {!terminal && (
        <footer className="actions job-block-actions">
          {/* The pause takes effect at the job's next progress tick: the button
              says so from the click instead of only going dim. */}
          <IconButton
            icon={entry.pausing ? <SpinnerIcon /> : <PauseIcon />}
            label={entry.pausing ? t.job.pausing : t.job.cancel}
            className={entry.pausing ? "is-waiting" : undefined}
            disabled={actions.busy || entry.pausing}
            onClick={() => setConfirmingPause(true)}
          />
          <ConfirmDialog
            open={confirmingPause}
            title={t.states.pauseTitle}
            message={t.states.pauseMessage(name)}
            confirmLabel={t.states.confirmPause}
            confirmVariant="primary"
            cancelLabel={t.states.cancel}
            onConfirm={() => {
              setConfirmingPause(false);
              actions.pause();
            }}
            onCancel={() => setConfirmingPause(false)}
          />
        </footer>
      )}
    </article>
  );
}

/** Build the entry the expanded row needs before its first stream frame. */
export function detailJobEntry(job: JobView): JobEntry {
  return {
    repoId: job.repo_id,
    dirName: job.dir_name,
    kind: job.status === "in_progress" ? "live" : job.status,
    job,
    error: job.error ?? null,
    pausing: false,
  };
}

/**
 * The expanded row's job block, or nothing when the model has no job to show.
 *
 * A job that is running comes from the live store, whatever the detail says:
 * an Update starts on a complete archive, whose detail carries no job. A job
 * that has stopped comes from the detail, which is what the model is now. A
 * job the server no longer has is not rebuilt from the detail's old copy: the
 * block goes, and `onVanished` lets the details load what the model is now.
 */
export function DetailJobBlock({
  dirName,
  detailJob,
  onVanished,
}: {
  dirName: string;
  detailJob: JobView | null;
  onVanished?: () => void;
}) {
  const liveEntry = useModelJob(dirName);
  const running = liveEntry !== null && isJobRunning(liveEntry);
  const vanished =
    !running && detailJob !== null && detailJob.status === "in_progress"
      ? hasVanishedJob(detailJob.repo_id)
      : false;

  useEffect(() => {
    if (vanished) {
      onVanished?.();
    }
  }, [onVanished, vanished]);

  // The live store wins while the job runs, and also once it has stopped
  // while the detail still says it runs (the detail loads again right after).
  if (liveEntry !== null && (running || detailJob?.status === "in_progress")) {
    return <JobBlock entry={liveEntry} />;
  }
  if (detailJob === null || vanished) {
    return null;
  }
  return <JobBlock entry={detailJobEntry(detailJob)} />;
}

function isTerminalKind(kind: JobEntryKind): boolean {
  return kind === "complete" || kind === "failed" || kind === "paused" || isWaitingKind(kind);
}

function stateText(entry: JobEntry): string {
  if (entry.pausing) {
    return t.activity.pausing;
  }
  if (entry.kind === "connecting") {
    return t.job.connecting;
  }
  if (entry.kind === "reconnecting") {
    return t.activity.reconnecting;
  }
  return t.states.modelState("in_progress");
}
