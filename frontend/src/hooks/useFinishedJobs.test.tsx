import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { FakeEventSource, jsonResponse, mockApi } from "../testSupport";
import { resetJobStore, resumeJob } from "../jobs/store";
import type { JobEventSource, JobEventSourceFactory } from "../jobs/store";
import { useFinishedJobs } from "./useFinishedJobs";

const jobFactory: JobEventSourceFactory = (url) =>
  new FakeEventSource(url) as unknown as JobEventSource;

const done = { repo_id: "org/model", dir_name: "org--model", outcome: "complete", error: null };

beforeEach(() => {
  FakeEventSource.instances = [];
  resetJobStore(jobFactory);
  mockApi({
    "GET /api/models": () => jsonResponse({ models: [], skipped: [], free_space: 1 }),
  });
});

describe("useFinishedJobs", () => {
  it("fires once when a followed job finishes, and not again for the same job", () => {
    const onFinished = vi.fn();
    const { unmount } = renderHook(() => useFinishedJobs(onFinished));
    act(() => {
      resumeJob("org/model");
    });
    const source = FakeEventSource.instances[0];
    act(() => {
      source.emitDone(done);
    });
    expect(onFinished).toHaveBeenCalledTimes(1);
    act(() => {
      source.emitDone(done);
    });
    expect(onFinished).toHaveBeenCalledTimes(1);
    unmount();
  });

  it("does not fire while a job is still running", () => {
    const onFinished = vi.fn();
    const { unmount } = renderHook(() => useFinishedJobs(onFinished));
    act(() => {
      resumeJob("org/model");
    });
    act(() => {
      FakeEventSource.instances[0].emitJob({ ...done, status: "in_progress", running: true });
    });
    expect(onFinished).not.toHaveBeenCalled();
    unmount();
  });

  it("fires for a failed job too, so the row stops saying it is at work", () => {
    const onFinished = vi.fn();
    const { unmount } = renderHook(() => useFinishedJobs(onFinished));
    act(() => {
      resumeJob("org/model");
    });
    act(() => {
      FakeEventSource.instances[0].emitDone({ ...done, status: "failed" });
    });
    expect(onFinished).toHaveBeenCalledTimes(1);
    unmount();
  });
});
