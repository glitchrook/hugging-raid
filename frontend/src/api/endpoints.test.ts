import { describe, expect, it } from "vitest";
import type { JobView } from "./endpoints";
import {
  continueJob,
  deleteEdits,
  getDownloadHours,
  getUpdateCheckProgress,
  putDownloadHours,
  putEdits,
  searchHub,
  startJobNow,
  startUpdateCheck,
} from "./endpoints";
import { jsonResponse, mockApi } from "../testSupport";

const revision = "1234567890abcdef1234567890abcdef12345678";

const job: JobView = {
  repo_id: "org/model",
  dir_name: "org--model",
  status: "failed",
  running: false,
  files_done: 1,
  files_total: 2,
  bytes_done: 512,
  bytes_total: 2048,
  current_file: null,
  current_file_bytes: 0,
  current_file_total: 0,
  requested_revision: "main",
  revision,
  is_update: false,
  override_schedule: false,
  selected_files: ["model.gguf"],
  error: null,
};

describe("continueJob", () => {
  it("pins the revision and selection through the archive endpoint", async () => {
    const requests = mockApi({
      "POST /api/models": () =>
        jsonResponse({ repo_id: "org/model", dir_name: "org--model", status: "in_progress" }, 202),
    });

    await expect(continueJob(job)).resolves.toEqual({
      repo_id: "org/model",
      dir_name: "org--model",
      status: "in_progress",
    });

    expect(requests).toHaveLength(1);
    expect(requests[0]?.method).toBe("POST");
    expect(requests[0]?.url.pathname).toBe("/api/models");
    expect(requests[0]?.body).toEqual({
      repo_id: "org/model",
      revision,
      selected_files: ["model.gguf"],
    });
  });

  it("continues a failed Update through the update endpoint", async () => {
    const requests = mockApi({
      "POST /api/models/org--model/update": () =>
        jsonResponse({ repo_id: "org/model", dir_name: "org--model", status: "in_progress" }, 202),
    });

    await expect(continueJob({ ...job, is_update: true })).resolves.toEqual({
      repo_id: "org/model",
      dir_name: "org--model",
      status: "in_progress",
    });

    expect(requests).toHaveLength(1);
    expect(requests[0]?.method).toBe("POST");
    expect(requests[0]?.url.pathname).toBe("/api/models/org--model/update");
    expect(requests[0]?.body).toEqual({
      revision,
      selected_files: ["model.gguf"],
    });
  });

  it("refuses a job without a revision before any request is made", async () => {
    const requests = mockApi({});

    await expect(continueJob({ ...job, revision: null })).rejects.toThrow(
      "the job has no pinned revision, so it cannot be continued",
    );

    expect(requests).toHaveLength(0);
  });
});

describe("the edits endpoints", () => {
  it("replaces the whole edits object with PUT", async () => {
    const requests = mockApi({
      "PUT /api/models/org--model/edits": () =>
        jsonResponse({ edited_fields: ["license"], edits: { license: "mit" } }),
    });

    await expect(putEdits("org--model", { format: ["gguf"], license: "mit" })).resolves.toEqual({
      edited_fields: ["license"],
      edits: { license: "mit" },
    });

    expect(requests).toHaveLength(1);
    expect(requests[0]?.method).toBe("PUT");
    expect(requests[0]?.url.pathname).toBe("/api/models/org--model/edits");
    expect(requests[0]?.body).toEqual({ format: ["gguf"], license: "mit" });
  });

  it("drops every edit with DELETE", async () => {
    const requests = mockApi({
      "DELETE /api/models/org--model/edits": () => jsonResponse({ edited_fields: [], edits: {} }),
    });

    await expect(deleteEdits("org--model")).resolves.toEqual({
      edited_fields: [],
      edits: {},
    });

    expect(requests).toHaveLength(1);
    expect(requests[0]?.method).toBe("DELETE");
    expect(requests[0]?.url.pathname).toBe("/api/models/org--model/edits");
    expect(requests[0]?.body).toBe("");
  });
});

describe("searchHub", () => {
  it("passes the richer Hub result fields through", async () => {
    const model = {
      repo_id: "org/tiny-model",
      pipeline_tag: "text-generation",
      library_name: "transformers",
      downloads: 12300,
      likes: 450,
      gated: "manual",
      last_modified: "2024-09-25T17:00:57.000Z",
      created_at: "2024-08-14T09:15:30.000Z",
      tags: ["safetensors", "llama"],
      parameter_count: 8030211248,
    };
    const requests = mockApi({
      "GET /api/hub/search?q=tiny&limit=50": () =>
        jsonResponse({ models: [model], has_more: true }),
      "GET /api/hub/search?q=tiny&limit=50&offset=50": () =>
        jsonResponse({ models: [model], has_more: false }),
    });

    await expect(searchHub("tiny")).resolves.toEqual({ models: [model], has_more: true });
    await expect(searchHub("tiny", 50)).resolves.toEqual({ models: [model], has_more: false });

    expect(requests).toHaveLength(2);
    expect(requests[0]?.method).toBe("GET");
    expect(requests[0]?.url.pathname).toBe("/api/hub/search");
    expect(requests[0]?.url.searchParams.get("q")).toBe("tiny");
    expect(requests[0]?.url.searchParams.get("limit")).toBe("50");
    expect(requests[0]?.url.searchParams.get("offset")).toBeNull();
    expect(requests[1]?.url.searchParams.get("offset")).toBe("50");
  });
});

describe("the update-check endpoints", () => {
  it("queues every complete archive with POST", async () => {
    const requests = mockApi({
      "POST /api/updates/check": () =>
        jsonResponse({ running: true, done: 0, total: 2, failures: 0 }, 202),
    });

    await expect(startUpdateCheck(null)).resolves.toEqual({
      running: true,
      done: 0,
      total: 2,
      failures: 0,
    });

    expect(requests).toHaveLength(1);
    expect(requests[0]?.method).toBe("POST");
    expect(requests[0]?.url.pathname).toBe("/api/updates/check");
    expect(requests[0]?.body).toEqual({ dir_names: null });
  });

  it("reads the one check's progress with GET", async () => {
    const requests = mockApi({
      "GET /api/updates/check": () =>
        jsonResponse({ running: false, done: 2, total: 2, failures: 1 }),
    });

    await expect(getUpdateCheckProgress()).resolves.toEqual({
      running: false,
      done: 2,
      total: 2,
      failures: 1,
    });

    expect(requests).toHaveLength(1);
    expect(requests[0]?.method).toBe("GET");
    expect(requests[0]?.url.pathname).toBe("/api/updates/check");
    expect(requests[0]?.body).toBe("");
  });
});

describe("the download hours and Start now", () => {
  it("reads the hours with their zone", async () => {
    const requests = mockApi({
      "GET /api/download-hours": () =>
        jsonResponse({
          start: "22:00",
          end: "04:00",
          enabled: true,
          open: false,
          zone: {
            name: "UTC",
            known: true,
            now: "2026-06-08T14:00:00+00:00",
            utc_offset_minutes: 0,
          },
          next_change: "2026-06-08T22:00:00+00:00",
        }),
    });

    const hours = await getDownloadHours();

    expect(requests[0]?.method).toBe("GET");
    expect(hours.end).toBe("04:00");
    expect(hours.open).toBe(false);
  });

  it("saves two times of day as the body and nothing else", async () => {
    const requests = mockApi({
      "PUT /api/download-hours": () =>
        jsonResponse({
          start: "22:00",
          end: "04:00",
          enabled: true,
          open: false,
          zone: {
            name: "UTC",
            known: true,
            now: "2026-06-08T14:00:00+00:00",
            utc_offset_minutes: 0,
          },
          next_change: null,
        }),
    });

    await putDownloadHours("22:00", "04:00");

    expect(requests[0]?.method).toBe("PUT");
    expect(requests[0]?.body).toEqual({ start: "22:00", end: "04:00" });
  });

  it("starts a scheduled job now through its directory", async () => {
    const requests = mockApi({
      "POST /api/models/org--model/start-now": () =>
        jsonResponse({ repo_id: "org/model", dir_name: "org--model", status: "in_progress" }),
    });

    await expect(startJobNow("org--model")).resolves.toEqual({
      repo_id: "org/model",
      dir_name: "org--model",
      status: "in_progress",
    });

    expect(requests[0]?.method).toBe("POST");
    expect(requests[0]?.body).toBe("");
  });
});
