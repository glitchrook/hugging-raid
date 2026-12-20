import type { ModelCard, UpdateRecord } from "../../api/endpoints";
import { formatRelativeTime, t } from "../../i18n";
import { isWaitingKind } from "../../jobs/store";
import type { JobEntry } from "../../jobs/store";

export type DisplayModelState = "complete" | "partial" | "in_progress" | "incomplete";

export type ModelIdentity = {
  /** The repository id when known, or the directory name otherwise. */
  fullName: string;
  /** The model name after `/` (or the full fallback when there is no `/`). */
  modelName: string;
  /** The laboratory prefix before `/`, or null when unknown. */
  laboratory: string | null;
};

/** Split `laboratory/model` for the Library's Name and Laboratory columns. */
export function splitModelName(repoId: string | null | undefined, dirName: string): ModelIdentity {
  const fullName = repoId ?? dirName;
  if (repoId !== null && repoId !== undefined) {
    const slash = repoId.indexOf("/");
    if (slash > 0 && slash < repoId.length - 1) {
      return {
        fullName,
        laboratory: repoId.slice(0, slash),
        modelName: repoId.slice(slash + 1),
      };
    }
  }
  return { fullName, laboratory: null, modelName: fullName };
}

/** A partial archive is complete at what it chose to keep, and says so. */
export function displayModelState(model: Pick<ModelCard, "state" | "partial">): DisplayModelState {
  return model.state === "complete" && model.partial === true ? "partial" : model.state;
}

/** The archive is the source of truth; the store says what the live job did. */
export function liveModelState(
  model: Pick<ModelCard, "state" | "partial">,
  entry: JobEntry | null,
): DisplayModelState {
  const archived = displayModelState(model);
  if (entry === null) {
    return archived;
  }
  const running =
    entry.kind === "connecting" || entry.kind === "live" || entry.kind === "reconnecting";
  // An archive that has a manifest is at work while its job runs, and is
  // still exactly what that manifest says once the job has finished or
  // stopped: a paused or failed Update leaves the old revision in place.
  if (running || archived === "complete" || archived === "partial") {
    return running ? "in_progress" : archived;
  }
  if (entry.kind === "complete") {
    return "complete";
  }
  return "incomplete";
}

/** Is the job running, connecting or reconnecting? */
function jobRunning(entry: JobEntry): boolean {
  return entry.kind === "connecting" || entry.kind === "live" || entry.kind === "reconnecting";
}

/**
 * What the state badge says. The four display states stay (they choose the
 * badge's look); the words say what is happening: a job that runs is
 * downloading or updating, one whose pause was asked for is pausing, and a
 * stopped one whose archive is unfinished is paused or failed. Without a live
 * entry, `jobStatus` is the detail's own last job status, if it has one.
 */
export function liveStateLabel(
  model: Pick<ModelCard, "state" | "partial">,
  entry: JobEntry | null,
  jobStatus: string | null | undefined = null,
): string {
  if (entry?.pausing === true) {
    return t.job.pausing;
  }
  if (entry !== null && jobRunning(entry)) {
    return entry.job?.is_update === true ? t.states.updating : t.states.downloading;
  }
  const state = liveModelState(model, entry);
  const status = entry?.kind ?? jobStatus;
  if (status === "paused") {
    return t.states.paused;
  }
  if (status === "scheduled") {
    return t.states.scheduled;
  }
  if (status === "suspended") {
    return t.states.suspended;
  }
  if (state === "incomplete" && status === "failed") {
    return t.states.failed;
  }
  return t.states.modelState(state);
}

/**
 * May the archive be updated or compared with upstream? Only a finished one,
 * and not while its job runs, is pausing or sits paused: an Update of that
 * would download again instead of continuing (owner, 2026-12-09).
 */
export function canUpdateArchive(
  model: Pick<ModelCard, "state" | "partial">,
  entry: JobEntry | null,
  jobStatus: string | null | undefined = null,
): boolean {
  const state = liveModelState(model, entry);
  if (state !== "complete" && state !== "partial") {
    return false;
  }
  const jobKind = entry?.kind ?? jobStatus;
  if (
    entry !== null &&
    (jobRunning(entry) || entry.pausing || entry.kind === "paused" || isWaitingKind(entry.kind))
  ) {
    return false;
  }
  // A job that waits for the download hours sits on the archive as a paused
  // one does: an Update would download again instead of continuing.
  return jobKind !== "paused" && !waitsForTheHours(jobKind);
}

/** Is this a job status that waits for the download hours (D31)? */
export function waitsForTheHours(kind: string | null | undefined): boolean {
  return kind === "scheduled" || kind === "suspended";
}

/** The values behind one badge each; an empty list means "unknown". */
export function labelValues(values: string[] | null | undefined): string[] {
  const shown = values?.filter((value) => value !== "") ?? [];
  return shown.length === 0 ? [t.states.unknown] : shown;
}

export type UpdateMarker = {
  variant: "update" | "warning";
  text: string;
  title: string;
};

/** Only the two answers the owner must see become a second marker on a row. */
export function updateMarker(update: UpdateRecord | null | undefined): UpdateMarker | null {
  if (update?.status !== "update_available" && update?.status !== "gone") {
    return null;
  }
  const revision =
    update.upstream_revision === null || update.upstream_revision === undefined
      ? t.states.unknown
      : t.states.shortRevision(update.upstream_revision);
  return {
    variant: update.status === "update_available" ? "update" : "warning",
    text:
      update.status === "update_available"
        ? t.library.update.markerUpdate
        : t.library.update.markerGone,
    title: t.library.update.markerTitle(revision, formatRelativeTime(update.checked_at)),
  };
}
