import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ModelCard } from "../api/endpoints";
import { errorResponse, jsonResponse, mockApi } from "../testSupport";
import { FakeEventSource } from "../testSupport";
import {
  reattachDelayMs,
  resetJobStore,
  startFollowingJobs,
  syncWaitingJobs,
  focusJob,
  getJobsSnapshot,
} from "./store";
import type { JobEventSource, JobEventSourceFactory } from "./store";

const running: ModelCard = {
  dir_name: "org--model",
  repo_id: "org/model",
  state: "in_progress",
};

const secondRunning: ModelCard = {
  dir_name: "org--other",
  repo_id: "org/other",
  state: "in_progress",
};

const job = {
  repo_id: "org/model",
  dir_name: "org--model",
  status: "in_progress",
  running: true,
  files_done: 1,
  files_total: 2,
  bytes_done: 512,
  bytes_total: 2048,
  current_file: "model.gguf",
  current_file_bytes: 256,
  current_file_total: 1024,
  requested_revision: "main",
  revision: "1234567890abcdef1234567890abcdef12345678",
  is_update: false,
  selected_files: ["done.gguf", "model.gguf"],
  error: null,
  files: [
    { path: "done.gguf", expected_size: 512, status: "done" },
    { path: "model.gguf", expected_size: 1024, status: "downloaded" },
  ],
};

const jobFactory: JobEventSourceFactory = (url) =>
  new FakeEventSource(url) as unknown as JobEventSource;

beforeEach(() => {
  FakeEventSource.instances = [];
  resetJobStore(jobFactory);
});

afterEach(() => {
  resetJobStore();
  vi.useRealTimers();
  vi.clearAllMocks();
});

function modelsResponse(models: ModelCard[]) {
  return jsonResponse({ models, skipped: [], free_space: 1 });
}

describe("the job store", () => {
  it("learns a running card without a repository id from its detail route", async () => {
    mockApi({
      "GET /api/models": () => modelsResponse([{ dir_name: "org--model", state: "in_progress" }]),
      "GET /api/models/org--model": () =>
        jsonResponse({
          dir_name: "org--model",
          state: "in_progress",
          repo_id: "org/model",
          job,
        }),
    });

    await startFollowingJobs();

    expect(FakeEventSource.instances.map((source) => source.url)).toEqual([
      "/api/jobs/org%2Fmodel/events",
    ]);
    expect(getJobsSnapshot().jobs[0]?.job?.bytes_done).toBe(512);
  });

  it("opens one stream for every running job and only one per job", async () => {
    mockApi({
      "GET /api/models": () => modelsResponse([running, secondRunning]),
    });

    await startFollowingJobs();
    await startFollowingJobs();

    expect(FakeEventSource.instances.map((source) => source.url)).toEqual([
      "/api/jobs/org%2Fmodel/events",
      "/api/jobs/org%2Fother/events",
    ]);
  });

  it("drops the stream and refreshes the archive when a terminal frame lands", async () => {
    const requests = mockApi({
      "GET /api/models": () => modelsResponse([running]),
    });
    await startFollowingJobs();
    const source = FakeEventSource.instances[0];

    source.emitJob(job);
    source.emitDone({
      repo_id: "org/model",
      dir_name: "org--model",
      outcome: "complete",
      error: null,
    });

    await vi.waitFor(() => {
      expect(getJobsSnapshot().jobs[0]?.kind).toBe("complete");
      expect(requests).toHaveLength(2);
    });
    expect(source.close).toHaveBeenCalled();
    expect(FakeEventSource.instances).toHaveLength(1);
    expect(requests.map((request) => request.url.pathname)).toEqual(["/api/models", "/api/models"]);
  });

  it("waits, re-reads the job and subscribes again after a stream error", async () => {
    vi.useFakeTimers();
    const requests = mockApi({
      "GET /api/models": () => modelsResponse([running]),
      "GET /api/jobs/org%2Fmodel": () => jsonResponse(job),
    });
    await startFollowingJobs();
    const source = FakeEventSource.instances[0];
    source.emitJob(job);

    source.emitError();
    expect(getJobsSnapshot().jobs[0]?.kind).toBe("reconnecting");
    expect(source.close).toHaveBeenCalled();
    expect(requests).toHaveLength(1);

    await vi.advanceTimersByTimeAsync(reattachDelayMs);
    expect(requests.map((request) => request.url.pathname)).toEqual([
      "/api/models",
      "/api/jobs/org%2Fmodel",
    ]);
    expect(getJobsSnapshot().jobs[0]?.kind).toBe("live");
    expect(FakeEventSource.instances).toHaveLength(2);
    expect(FakeEventSource.instances[1]?.url).toBe("/api/jobs/org%2Fmodel/events");
  });

  it("follows a second job that joins while the first runs", async () => {
    let models = [running];
    const requests = mockApi({
      "GET /api/models": () => modelsResponse(models),
    });
    await startFollowingJobs();
    expect(FakeEventSource.instances).toHaveLength(1);

    models = [running, secondRunning];
    await focusJob("org/other");

    expect(FakeEventSource.instances.map((source) => source.url)).toEqual([
      "/api/jobs/org%2Fmodel/events",
      "/api/jobs/org%2Fother/events",
    ]);
    expect(requests).toHaveLength(2);
  });

  it("ends a 404 quietly and does not try again", async () => {
    vi.useFakeTimers();
    const requests = mockApi({
      "GET /api/models": () => modelsResponse([running]),
      "GET /api/jobs/org%2Fmodel": () => errorResponse(404, "server-no-job"),
    });
    await startFollowingJobs();
    FakeEventSource.instances[0].emitJob(job);

    FakeEventSource.instances[0].emitError();
    await vi.advanceTimersByTimeAsync(reattachDelayMs);

    expect(getJobsSnapshot().jobs).toEqual([]);
    const requestCount = requests.length;
    await vi.advanceTimersByTimeAsync(reattachDelayMs * 4);
    expect(requests).toHaveLength(requestCount);
    expect(FakeEventSource.instances).toHaveLength(1);
  });

  it("ends an entry deleted from the archive quietly", async () => {
    let models = [running, secondRunning];
    mockApi({
      "GET /api/models": () => modelsResponse(models),
    });
    await startFollowingJobs();
    const [first, second] = FakeEventSource.instances;

    models = [running];
    first.emitDone({
      repo_id: "org/model",
      dir_name: "org--model",
      outcome: "complete",
      error: null,
    });

    await vi.waitFor(() => {
      expect(getJobsSnapshot().jobs.map((entry) => entry.repoId)).toEqual(["org/model"]);
    });
    expect(second.close).toHaveBeenCalled();
  });

  it("makes no further request while nothing changes", async () => {
    const requests = mockApi({
      "GET /api/models": () => modelsResponse([running]),
    });
    await startFollowingJobs();
    FakeEventSource.instances[0].emitJob(job);
    FakeEventSource.instances[0].emitJob({ ...job, bytes_done: 1024 });
    await Promise.resolve();

    expect(requests).toHaveLength(1);
  });
});

describe("a job that waits for the download hours (D31)", () => {
  const waitingCard: ModelCard = {
    dir_name: "org--model",
    repo_id: null,
    state: "incomplete",
    job_status: "scheduled",
  };
  const waitingJob = {
    ...job,
    status: "scheduled",
    running: false,
    error: "waiting for the download hours to open",
  };

  it("is known from its row at start, so the row can say so and offer Start now", async () => {
    mockApi({
      "GET /api/models": () => modelsResponse([waitingCard]),
      "GET /api/models/org--model": () =>
        jsonResponse({
          dir_name: "org--model",
          state: "incomplete",
          repo_id: null,
          job: waitingJob,
        }),
    });

    await startFollowingJobs();

    expect(getJobsSnapshot().jobs[0]).toMatchObject({
      repoId: "org/model",
      dirName: "org--model",
      kind: "scheduled",
    });
    expect(FakeEventSource.instances).toHaveLength(0);
  });

  it("is followed again when the polled list says it began by itself", async () => {
    mockApi({
      "GET /api/models/org--model": () =>
        jsonResponse({
          dir_name: "org--model",
          state: "incomplete",
          repo_id: null,
          job: waitingJob,
        }),
    });
    await syncWaitingJobs([waitingCard]);

    await syncWaitingJobs([{ ...waitingCard, state: "in_progress", job_status: null }]);

    expect(FakeEventSource.instances.map((source) => source.url)).toEqual([
      "/api/jobs/org%2Fmodel/events",
    ]);
    expect(getJobsSnapshot().jobs[0]?.kind).toBe("connecting");
  });

  it("leaves the store when the owner paused it or its model was deleted", async () => {
    mockApi({
      "GET /api/models/org--model": () =>
        jsonResponse({
          dir_name: "org--model",
          state: "incomplete",
          repo_id: null,
          job: waitingJob,
        }),
    });
    await syncWaitingJobs([waitingCard]);
    await syncWaitingJobs([{ ...waitingCard, job_status: null }]);
    expect(getJobsSnapshot().jobs).toHaveLength(0);

    await syncWaitingJobs([waitingCard]);
    await syncWaitingJobs([]);
    expect(getJobsSnapshot().jobs).toHaveLength(0);
  });
});
