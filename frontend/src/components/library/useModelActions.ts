import { useState } from "react";
import { ApiError } from "../../api/client";
import { cancelJob, continueJob, deleteModel, startJobNow, updateModel } from "../../api/endpoints";
import type { ModelCard } from "../../api/endpoints";
import type { JobView } from "../../api/endpoints";
import { hubRepoUrl, hubTreeUrl } from "../../format";
import { markPausing, resumeJob, unmarkPausing, useJobs } from "../../jobs/store";
import type { JobEntry } from "../../jobs/store";
import type { Route } from "../../navigation";
import {
  canUpdateArchive,
  liveModelState,
  liveStateLabel,
  splitModelName,
  waitsForTheHours,
} from "./modelView";
import type { DisplayModelState } from "./modelView";
import { useUpdateCheck } from "./useUpdateCheck";

export type PendingAction = "update" | "pause" | "continue" | "delete" | null;

export type ModelActions = {
  busy: boolean;
  checking: boolean;
  pendingAction: PendingAction;
  actionError: unknown;
  entry: JobEntry | null;
  job: JobView | null;
  /** Full name (`laboratory/model` or `dir_name`), used in confirmations. */
  name: string;
  /** Model name after `/`, shown in the Name column. */
  modelName: string;
  /** Laboratory prefix before `/`, shown in the Laboratory column. */
  laboratory: string | null;
  repoId: string | null;
  /** Hub URL for "View on the Hub", or null when no repository id is known. */
  hubHref: string | null;
  rowState: DisplayModelState;
  /** What the state badge says: "Pausing…" from the click until the job stops. */
  stateLabel: string;
  pausing: boolean;
  canUpdate: boolean;
  /** True when the extra slot should show Resume in place of Pause. */
  showResume: boolean;
  /** The job waits for the download hours: its status, or null. */
  waiting: "scheduled" | "suspended" | null;
  continueUnavailable: boolean;
  checkForUpdates: () => Promise<void>;
  update: () => Promise<void>;
  pause: () => Promise<void>;
  continueArchive: () => Promise<void>;
  startNow: () => Promise<void>;
  remove: () => Promise<void>;
  requestAction: (action: Exclude<PendingAction, null>) => void;
  cancelAction: () => void;
};

export type UseModelActionsProps = {
  model: ModelCard;
  /** Persisted job from ModelDetail when no live entry is in the store yet. */
  detailJob?: JobView | null;
  onChanged: () => void;
  onDeleted?: () => void;
  onNavigate: (route: Route) => void;
};

/** The table row, stacked card and detail page share one set of model actions. */
export function useModelActions({
  model,
  detailJob = null,
  onChanged,
  onDeleted,
  onNavigate,
}: UseModelActionsProps) {
  const { jobs } = useJobs();
  const entry =
    jobs.find(
      (candidate) => candidate.repoId === model.repo_id || candidate.dirName === model.dir_name,
    ) ?? null;
  const repoId = model.repo_id ?? entry?.repoId ?? detailJob?.repo_id ?? null;
  const job = entry?.job ?? detailJob ?? null;
  const jobStatus = detailJob?.status ?? model.job_status ?? null;
  const identity = splitModelName(model.repo_id ?? job?.repo_id ?? repoId, model.dir_name);
  const [busy, setBusy] = useState(false);
  const [pendingAction, setPendingAction] = useState<PendingAction>(null);
  const [actionError, setActionError] = useState<unknown>(null);
  const updateCheck = useUpdateCheck(onChanged);

  const checkForUpdates = async () => {
    setActionError(null);
    await updateCheck.start([model.dir_name]);
  };

  const update = async () => {
    setBusy(true);
    setActionError(null);
    try {
      const started = await updateModel(model.dir_name, model.requested_revision ?? null, null);
      resumeJob(started.repo_id);
      onChanged();
      onNavigate({ name: "progress", repoId: started.repo_id });
    } catch (error) {
      setActionError(error);
    } finally {
      setBusy(false);
    }
  };

  const pause = async () => {
    if (repoId === null) {
      return;
    }
    // Said at once: the job stops at its next progress tick, not at the click.
    markPausing(repoId);
    setBusy(true);
    setActionError(null);
    try {
      await cancelJob(repoId);
    } catch (error) {
      unmarkPausing(repoId);
      setActionError(error);
    } finally {
      setBusy(false);
    }
    // A job that waited for the download hours has no stream to say it
    // stopped: the page is told, so it reads the model again.
    if (waitsForTheHours(entry?.kind ?? detailJob?.status ?? model.job_status)) {
      onChanged();
    }
  };

  const continueArchive = async () => {
    if (job === null) {
      return;
    }
    setBusy(true);
    setActionError(null);
    try {
      const started = await continueJob(job);
      resumeJob(started.repo_id);
      onNavigate({ name: "progress", repoId: started.repo_id });
    } catch (error) {
      setActionError(error);
    } finally {
      setBusy(false);
    }
  };

  const startNow = async () => {
    setBusy(true);
    setActionError(null);
    try {
      const started = await startJobNow(model.dir_name);
      resumeJob(started.repo_id);
      onNavigate({ name: "progress", repoId: started.repo_id });
    } catch (error) {
      setActionError(error);
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    setBusy(true);
    setActionError(null);
    try {
      await deleteModel(model.dir_name);
      onChanged();
      onDeleted?.();
    } catch (error) {
      setActionError(error);
    } finally {
      setBusy(false);
    }
  };

  const rowState = liveModelState(model, entry);
  const linkRevision = model.update?.upstream_revision ?? model.revision ?? null;
  const hubHref =
    repoId === null
      ? null
      : linkRevision === null
        ? hubRepoUrl(repoId)
        : hubTreeUrl(repoId, linkRevision);
  const isPaused = entry?.kind === "paused" || (entry === null && jobStatus === "paused");
  // A job that waits for the download hours (D31): scheduled when nothing of
  // it has arrived, suspended when the window ended under it.
  const waitingKind = entry?.kind ?? jobStatus;
  const waiting = waitingKind === "scheduled" || waitingKind === "suspended" ? waitingKind : null;
  const checkError =
    updateCheck.error !== null && !isNetworkError(updateCheck.error) ? updateCheck.error : null;

  return {
    busy,
    checking: updateCheck.running,
    pendingAction,
    actionError: actionError ?? checkError,
    entry,
    job,
    name: identity.fullName,
    modelName: identity.modelName,
    laboratory: identity.laboratory,
    repoId,
    hubHref,
    rowState,
    stateLabel: liveStateLabel(model, entry, jobStatus),
    pausing: entry?.pausing === true,
    canUpdate: canUpdateArchive(model, entry, jobStatus),
    showResume:
      waiting === null && rowState !== "in_progress" && (rowState === "incomplete" || isPaused),
    waiting,
    continueUnavailable: job === null || job.revision === null || job.revision === undefined,
    checkForUpdates,
    update,
    pause,
    continueArchive,
    startNow,
    remove,
    requestAction: (action) => setPendingAction(action),
    cancelAction: () => setPendingAction(null),
  } satisfies ModelActions;
}

function isNetworkError(error: unknown): boolean {
  return error instanceof ApiError && error.status === 0;
}
