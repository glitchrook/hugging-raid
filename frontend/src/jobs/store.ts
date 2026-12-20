import { useSyncExternalStore } from "react";
import { ApiError } from "../api/client";
import { getDetail, getJob, jobEventsUrl, listModels } from "../api/endpoints";
import type { JobDone, JobView, ModelCard } from "../api/endpoints";
import { dirNameFromRepoId } from "../format";

export type JobEventSource = {
  close(): void;
  addEventListener(type: string, listener: EventListener): void;
};

export type JobEventSourceFactory = (url: string) => JobEventSource;

export type JobEntryKind =
  | "connecting"
  | "live"
  | "reconnecting"
  | "complete"
  | "failed"
  | "paused"
  | "scheduled"
  | "suspended";

/** The kinds that wait for the download hours and begin by themselves (D31). */
export function isWaitingKind(kind: JobEntryKind): boolean {
  return kind === "scheduled" || kind === "suspended";
}

export type JobEntry = {
  repoId: string;
  dirName: string;
  kind: JobEntryKind;
  job: JobView | null;
  error: string | null;
  /** The owner asked to pause, and the job has not stopped yet. */
  pausing: boolean;
};

export type JobStoreSnapshot = {
  jobs: JobEntry[];
  /** State changes since the last snapshot, for one polite live region. */
  stateChanges: JobStateChange[];
};

export type JobStateChange = {
  repoId: string;
  kind: JobEntryKind;
};

// `pausing` is derived in `publish()`, so it is not kept on the entry.
type StoreEntry = Omit<JobEntry, "pausing"> & {
  source: JobEventSource | null;
  timer: ReturnType<typeof setTimeout> | null;
};

type Listener = () => void;

/** How often the Library is read again while a job runs (owner, 2026-12-09:
 * the page never changed unless something was clicked). */
export const libraryPollMs = 5000;

/** How often it is read again while every entry is settled. It costs a few small
 * files under /config, never a read of the archive disks (D29). */
export const libraryIdlePollMs = 10000;

/** How often the Library looks again while a running job has no row yet. */
export const missingRowPollMs = 1000;

/** The pause before a dropped stream is reconciled and opened again. */
export const reattachDelayMs = 1500;

const defaultEventSourceFactory: JobEventSourceFactory = (url) => new EventSource(url);

let eventSourceFactory = defaultEventSourceFactory;
let entries = new Map<string, StoreEntry>();
let listeners = new Set<Listener>();
let announcedStates = new Map<string, JobEntryKind>();
/** Jobs the server no longer has, so a row must not rebuild them from old data. */
let vanishedJobs = new Set<string>();
/** The repositories whose pause was asked for and has not taken effect yet. */
let pauseRequested = new Set<string>();
let lastStateChanges: JobStateChange[] = [];
let snapshot: JobStoreSnapshot = { jobs: [], stateChanges: [] };
let followingStarted = false;
let modelsRequest: Promise<void> | null = null;
let storeVersion = 0;

function defaultEntry(repoId: string, dirName: string): StoreEntry {
  return {
    repoId,
    dirName,
    kind: "connecting",
    job: null,
    error: null,
    source: null,
    timer: null,
  };
}

function publish(): void {
  const changes: JobStateChange[] = [];
  const nextAnnouncedStates = new Map<string, JobEntryKind>();
  for (const entry of entries.values()) {
    if (isTerminal(entry.kind)) {
      pauseRequested.delete(entry.repoId);
    }
    const previous = announcedStates.get(entry.repoId);
    if (previous !== undefined && previous !== entry.kind) {
      changes.push({ repoId: entry.repoId, kind: entry.kind });
    }
    nextAnnouncedStates.set(entry.repoId, entry.kind);
  }
  announcedStates = nextAnnouncedStates;
  if (changes.length > 0) {
    lastStateChanges = changes;
  }
  snapshot = {
    jobs: [...entries.values()]
      .map((entry) => ({
        repoId: entry.repoId,
        dirName: entry.dirName,
        kind: entry.kind,
        job: entry.job,
        error: entry.error,
        pausing: pauseRequested.has(entry.repoId),
      }))
      .sort((left, right) => left.repoId.localeCompare(right.repoId)),
    stateChanges: lastStateChanges,
  };
  for (const listener of listeners) {
    listener();
  }
}

function clearTimer(entry: StoreEntry): void {
  if (entry.timer !== null) {
    clearTimeout(entry.timer);
    entry.timer = null;
  }
}

function closeStream(entry: StoreEntry): void {
  entry.source?.close();
  entry.source = null;
}

function openStream(entry: StoreEntry): void {
  if (entry.source !== null || entry.timer !== null) {
    return;
  }
  const source = eventSourceFactory(jobEventsUrl(entry.repoId));
  entry.source = source;
  source.addEventListener("job", ((event: MessageEvent<string>) => {
    const job = parseJob(event.data);
    if (job !== null && job.repo_id === entry.repoId) {
      onJobFrame(entry, job);
    }
  }) as EventListener);
  source.addEventListener("done", ((event: MessageEvent<string>) => {
    const done = parseDone(event.data);
    if (done !== null && done.repo_id === entry.repoId) {
      onDoneFrame(entry, done);
    }
  }) as EventListener);
  source.addEventListener("error", () => {
    onStreamError(entry);
  });
}

function onJobFrame(entry: StoreEntry, job: JobView): void {
  entry.job = job;
  entry.error = job.error ?? null;
  if (job.status !== "in_progress") {
    clearTimer(entry);
    closeStream(entry);
    entry.kind = job.status;
    publish();
    void refreshModels();
    return;
  }
  entry.kind = "live";
  publish();
}

function onDoneFrame(entry: StoreEntry, done: JobDone): void {
  clearTimer(entry);
  closeStream(entry);
  entry.kind = done.outcome;
  entry.dirName = done.dir_name;
  if (entry.job !== null) {
    entry.error = done.error ?? entry.job.error ?? null;
    if (done.outcome === "failed" || done.outcome === "paused") {
      entry.job = { ...entry.job, status: done.outcome, running: false };
    }
  } else {
    entry.error = done.error ?? null;
  }
  publish();
  void refreshModels();
}

function onStreamError(entry: StoreEntry): void {
  if (isTerminal(entry.kind)) {
    return;
  }
  if (entry.job !== null && entry.job.status !== "in_progress") {
    clearTimer(entry);
    closeStream(entry);
    entry.kind = entry.job.status;
    publish();
    return;
  }
  clearTimer(entry);
  closeStream(entry);
  entry.kind = "reconnecting";
  publish();
  entry.timer = setTimeout(() => {
    entry.timer = null;
    void reconcileAfterDrop(entry.repoId);
  }, reattachDelayMs);
}

async function reconcileAfterDrop(repoId: string): Promise<void> {
  const entry = entries.get(repoId);
  if (entry === undefined || isTerminal(entry.kind)) {
    return;
  }
  let job: JobView;
  try {
    job = await getJob(repoId);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) {
      removeEntry(repoId);
      vanishedJobs.add(repoId);
      publish();
      return;
    }
    scheduleReconnect(entry);
    return;
  }
  if (job.repo_id !== repoId || entries.get(repoId) !== entry) {
    return;
  }
  entry.job = job;
  entry.error = job.error ?? null;
  if (job.status === "in_progress") {
    clearTimer(entry);
    entry.kind = "live";
    openStream(entry);
    publish();
    return;
  }
  clearTimer(entry);
  closeStream(entry);
  entry.kind = job.status;
  publish();
}

function scheduleReconnect(entry: StoreEntry): void {
  clearTimer(entry);
  entry.kind = "reconnecting";
  publish();
  entry.timer = setTimeout(() => {
    entry.timer = null;
    void reconcileAfterDrop(entry.repoId);
  }, reattachDelayMs);
}

function removeEntry(repoId: string): void {
  const entry = entries.get(repoId);
  if (entry === undefined) {
    return;
  }
  clearTimer(entry);
  closeStream(entry);
  entries.delete(repoId);
  publish();
}

function isTerminal(kind: JobEntryKind): boolean {
  return kind === "complete" || kind === "failed" || kind === "paused" || isWaitingKind(kind);
}

async function syncModels(models: ModelCard[], version: number): Promise<void> {
  const running = new Map<string, ModelCard>();
  const withoutRepoId: ModelCard[] = [];
  for (const model of models) {
    if (model.state !== "in_progress") {
      continue;
    }
    if (model.repo_id !== null && model.repo_id !== undefined) {
      running.set(model.repo_id, model);
    } else {
      withoutRepoId.push(model);
    }
  }

  for (const [repoId, model] of running) {
    ensureRunning(repoId, model.dir_name);
  }

  // A model with no repository id yet (its manifest is not written) and a
  // model whose job waits for the download hours: one detail read tells the
  // store which job it is.
  const toIdentify = new Map<string, ModelCard>();
  for (const model of withoutRepoId) {
    toIdentify.set(model.dir_name, model);
  }
  for (const model of models) {
    if (model.job_status === "scheduled" || model.job_status === "suspended") {
      toIdentify.set(model.dir_name, model);
    }
  }

  for (const [dirName, model] of toIdentify) {
    if (version !== storeVersion) {
      return;
    }
    const existing = [...entries.values()].find((entry) => entry.dirName === dirName);
    const waiting =
      model.job_status === "scheduled" || model.job_status === "suspended"
        ? model.job_status
        : null;
    if (existing !== undefined) {
      // A job that began by itself when the window opened is followed again.
      if (isWaitingKind(existing.kind) && waiting === null) {
        existing.kind = "connecting";
        closeStream(existing);
        openStream(existing);
      } else if (!isTerminal(existing.kind)) {
        openStream(existing);
      }
      continue;
    }
    let detail;
    try {
      detail = await getDetail(dirName);
    } catch {
      continue;
    }
    const job = detail.job;
    const repoId = job?.repo_id;
    if (version !== storeVersion || job === null || job === undefined || !repoId) {
      continue;
    }
    if (waiting === null) {
      if (detail.state !== "in_progress" || detail.repo_id == null) {
        continue;
      }
      ensureRunning(detail.repo_id, detail.dir_name, job);
      continue;
    }
    // A row must say the job waits, and offer Start now or Pause: the entry
    // carries the job, as a terminal state that nothing streams.
    const entry = defaultEntry(repoId, job.dir_name ?? dirName);
    entry.kind = waiting;
    entry.job = job;
    entry.error = job.error ?? null;
    entries.set(repoId, entry);
  }

  const byDirName = new Map(models.map((model) => [model.dir_name, model]));
  for (const [repoId, entry] of entries) {
    if (isWaitingKind(entry.kind)) {
      // It began, was paused or was deleted: the list no longer says it waits.
      const model = byDirName.get(entry.dirName);
      const status = model?.job_status ?? null;
      if (status !== "scheduled" && status !== "suspended") {
        removeEntry(repoId);
      }
      continue;
    }
    if (
      !running.has(repoId) &&
      !runningDirNames(models).has(entry.dirName) &&
      !isTerminal(entry.kind)
    ) {
      removeEntry(repoId);
    }
  }
  publish();
}

function runningDirNames(models: ModelCard[]): Set<string> {
  return new Set(
    models.filter((model) => model.state === "in_progress").map((model) => model.dir_name),
  );
}

function ensureRunning(repoId: string, dirName: string, job: JobView | null = null): void {
  const entry = entries.get(repoId) ?? defaultEntry(repoId, dirName);
  entries.set(repoId, entry);
  entry.dirName = dirName;
  entry.job = entry.job ?? job;
  if (!isTerminal(entry.kind)) {
    openStream(entry);
  }
}

async function refreshModels(): Promise<void> {
  if (modelsRequest !== null) {
    return modelsRequest;
  }
  const version = storeVersion;
  const request = (async () => {
    const response = await listModels();
    if (version === storeVersion) {
      await syncModels(response.models, version);
    }
  })().finally(() => {
    if (version === storeVersion) {
      modelsRequest = null;
    }
  });
  modelsRequest = request;
  return request;
}

/**
 * The Library read its list again (it is polled): bring the jobs that wait
 * for the download hours in line with it (D31). One that began by itself when
 * the window opened is followed again; one the owner paused, or whose model
 * was deleted, leaves the store; one the list says waits and the store does
 * not know yet is read once and added, so its row can say so and offer Start
 * now. Nothing else is touched: a running job is followed where it starts.
 */
export async function syncWaitingJobs(models: ModelCard[]): Promise<void> {
  const version = storeVersion;
  const byDirName = new Map(models.map((model) => [model.dir_name, model]));
  for (const [repoId, entry] of entries) {
    if (!isWaitingKind(entry.kind)) {
      continue;
    }
    const model = byDirName.get(entry.dirName);
    const status = model?.job_status ?? null;
    if (status === "scheduled" || status === "suspended") {
      continue;
    }
    if (model?.state === "in_progress") {
      entry.kind = "connecting";
      closeStream(entry);
      openStream(entry);
    } else {
      removeEntry(repoId);
    }
  }
  for (const model of models) {
    if (version !== storeVersion) {
      return;
    }
    const waiting =
      model.job_status === "scheduled" || model.job_status === "suspended"
        ? model.job_status
        : null;
    if (waiting === null || [...entries.values()].some((e) => e.dirName === model.dir_name)) {
      continue;
    }
    let detail;
    try {
      detail = await getDetail(model.dir_name);
    } catch {
      continue;
    }
    const job = detail.job;
    const repoId = job?.repo_id;
    if (version !== storeVersion || job === null || job === undefined || !repoId) {
      continue;
    }
    const entry = defaultEntry(repoId, job.dir_name ?? model.dir_name);
    entry.kind = waiting;
    entry.job = job;
    entry.error = job.error ?? null;
    entries.set(repoId, entry);
  }
  publish();
}

/** Begin following every running job in the archive, once for this store. */
export async function startFollowingJobs(): Promise<void> {
  if (followingStarted) {
    return;
  }
  followingStarted = true;
  try {
    await refreshModels();
  } catch {
    // The library and health views report an unreachable backend. No polling
    // starts here; a focused unknown job can ask for the models again.
  }
}

/**
 * The owner asked to pause. The job only stops at its next progress tick, which
 * can take a moment, so the entry says "pausing" from the click until the job
 * has really stopped (or the request itself failed).
 */
export function markPausing(repoId: string): void {
  if (entries.has(repoId)) {
    pauseRequested.add(repoId);
    publish();
  }
}

/** The pause request did not reach the backend: the job is not pausing. */
export function unmarkPausing(repoId: string): void {
  if (pauseRequested.delete(repoId)) {
    publish();
  }
}

/** Did the server say it no longer has this job? Cleared when it is followed again. */
export function hasVanishedJob(repoId: string): boolean {
  return vanishedJobs.has(repoId);
}

/** Ask for the archive once more because a route names a job we do not know. */
export async function focusJob(repoId: string): Promise<void> {
  if (entries.has(repoId)) {
    return;
  }
  try {
    await refreshModels();
  } catch {
    // A missing focused job stays quiet, as a 404 does.
  }
}

/** Follow a job again after Continue has started it. */
export function resumeJob(repoId: string): void {
  const entry = entries.get(repoId) ?? defaultEntry(repoId, dirNameFromRepoId(repoId));
  entries.set(repoId, entry);
  pauseRequested.delete(repoId);
  vanishedJobs.delete(repoId);
  clearTimer(entry);
  closeStream(entry);
  entry.kind = "connecting";
  entry.error = null;
  openStream(entry);
  publish();
}

/** The external-store half React reads through useSyncExternalStore. */
export function subscribeToJobs(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function getJobsSnapshot(): JobStoreSnapshot {
  return snapshot;
}

export function useJobs(): JobStoreSnapshot {
  return useSyncExternalStore(subscribeToJobs, getJobsSnapshot, getJobsSnapshot);
}

/** Is the job still running, connecting or reconnecting? */
export function isJobRunning(entry: JobEntry): boolean {
  return entry.kind === "connecting" || entry.kind === "live" || entry.kind === "reconnecting";
}

/** The job of one model directory, from the live store. */
export function useModelJob(dirName: string): JobEntry | null {
  const { jobs } = useJobs();
  return jobs.find((entry) => entry.dirName === dirName) ?? null;
}

export function useJob(repoId: string | null | undefined): JobEntry | null {
  const { jobs } = useJobs();
  if (repoId === null || repoId === undefined) {
    return null;
  }
  return jobs.find((entry) => entry.repoId === repoId) ?? null;
}

/** Reset module state between tests, optionally injecting the source factory. */
export function resetJobStore(factory: JobEventSourceFactory = defaultEventSourceFactory): void {
  storeVersion += 1;
  for (const entry of entries.values()) {
    clearTimer(entry);
    closeStream(entry);
  }
  entries = new Map();
  listeners = new Set();
  announcedStates = new Map();
  pauseRequested = new Set();
  vanishedJobs = new Set();
  lastStateChanges = [];
  snapshot = { jobs: [], stateChanges: [] };
  followingStarted = false;
  modelsRequest = null;
  eventSourceFactory = factory;
}

/** Parse a job frame; a malformed one is ignored rather than trusted. */
function parseJob(data: string): JobView | null {
  try {
    const value: unknown = JSON.parse(data);
    if (
      typeof value === "object" &&
      value !== null &&
      typeof (value as { repo_id?: unknown }).repo_id === "string" &&
      typeof (value as { dir_name?: unknown }).dir_name === "string"
    ) {
      return value as JobView;
    }
  } catch {
    return null;
  }
  return null;
}

/** Parse the final frame; a malformed one is ignored rather than trusted. */
function parseDone(data: string): JobDone | null {
  try {
    const value: unknown = JSON.parse(data);
    if (
      typeof value === "object" &&
      value !== null &&
      typeof (value as { repo_id?: unknown }).repo_id === "string" &&
      typeof (value as { dir_name?: unknown }).dir_name === "string" &&
      typeof (value as { outcome?: unknown }).outcome === "string"
    ) {
      return value as JobDone;
    }
  } catch {
    return null;
  }
  return null;
}
