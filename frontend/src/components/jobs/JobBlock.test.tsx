import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../../App";
import type { ModelCard } from "../../api/endpoints";
import { formatBytes, t } from "../../i18n";
import { reattachDelayMs, resetJobStore, resumeJob } from "../../jobs/store";
import type { JobEventSource, JobEventSourceFactory } from "../../jobs/store";
import {
  FakeEventSource,
  errorResponse,
  jsonResponse,
  mockApi,
  resetWindowLocation,
} from "../../testSupport";
import type { FetchHandler } from "../../testSupport";

const revision = "1234567890abcdef1234567890abcdef12345678";

const running: ModelCard = {
  dir_name: "org--model",
  repo_id: "org/model",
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
  revision,
  is_update: false,
  selected_files: ["done.gguf", "model.gguf"],
  error: null,
  files: [
    { path: "done.gguf", expected_size: 512, status: "done", in_flight: false, received: 512 },
    { path: "model.gguf", expected_size: 1024, status: "pending", in_flight: true, received: 256 },
  ],
};

const jobFactory: JobEventSourceFactory = (url) =>
  new FakeEventSource(url) as unknown as JobEventSource;

beforeEach(() => {
  FakeEventSource.instances = [];
  resetJobStore(jobFactory);
});

afterEach(() => {
  resetWindowLocation();
  resetJobStore();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  vi.clearAllMocks();
});

/** The app at the job route, whose answer for the model is *detail*. */
function renderJobRoute(
  handlers: Record<string, FetchHandler> = {},
  detail: Record<string, unknown> = {},
  models: ModelCard[] = [running],
) {
  const requests = mockApi({
    "GET /api/health": () => jsonResponse({ status: "ok", version: "0.1.0.dev0" }),
    "GET /api/models": () => jsonResponse({ models, skipped: [], free_space: 1 }),
    "GET /api/models/org--model": () =>
      jsonResponse({
        dir_name: "org--model",
        path: "/models/org--model",
        state: "in_progress",
        repo_id: "org/model",
        revision,
        files: [],
        job,
        ...detail,
      }),
    ...handlers,
  });
  window.location.hash = "#/jobs/org%2Fmodel";
  render(<App />);
  return requests;
}

async function runningSource() {
  return vi.waitFor(() => {
    const source = FakeEventSource.instances[0];
    expect(source).toBeDefined();
    return source;
  });
}

function block(): HTMLElement {
  const heading = screen.getByRole("heading", { level: 3, name: "org/model" });
  const element = heading.closest("article");
  if (element === null) {
    throw new Error("No job block holds the job's heading");
  }
  return element;
}

function pageHeader(): HTMLElement {
  const element = document.querySelector<HTMLElement>(".model-detail-header");
  if (element === null) {
    throw new Error("No model detail header is rendered");
  }
  return element;
}

describe("a job on its model's detail page", () => {
  it("follows a job whose model directory does not exist yet, as right after Start", async () => {
    // Seen on the real server (owner, 2026-12-09): a job starts before its
    // model directory exists, so the first detail read answers 404.
    let archived = false;
    renderJobRoute(
      {
        "GET /api/models": () =>
          jsonResponse({
            models: archived ? [running] : [],
            skipped: [],
            free_space: 1,
          }),
        "GET /api/models/org--model": () =>
          archived
            ? jsonResponse({
                dir_name: "org--model",
                path: "/models/org--model",
                state: "in_progress",
                repo_id: "org/model",
                revision,
                files: [],
                job,
              })
            : errorResponse(404, "server-no-model"),
      },
      {},
      [],
    );
    // What Start does: follow the job, then open its route.
    act(() => {
      resumeJob("org/model");
    });

    expect(screen.getByRole("button", { name: t.detail.back })).toBeInTheDocument();
    archived = true;
    const source = await runningSource();
    source.emitJob(job);

    expect(
      await screen.findByRole("heading", { level: 3, name: "org/model" }, { timeout: 4000 }),
    ).toBeInTheDocument();
    expect(
      await screen.findByText(t.job.progress(1, 2, formatBytes(512), formatBytes(2048))),
    ).toBeInTheDocument();
    expect(
      await screen.findByRole(
        "heading",
        { level: 3, name: t.detail.localTitle },
        { timeout: 4000 },
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(t.detail.unavailableTitle)).not.toBeInTheDocument();
  });

  it("shows the job of an Update on a complete archive, whose detail carries no job", async () => {
    // The scanner says in progress from the job state; the detail is the one
    // that still describes the complete archive, without a job.
    const complete = running;
    renderJobRoute(
      {},
      {
        state: "complete",
        job: null,
        files: [{ path: "done.gguf", size: 512, sha256: "a".repeat(64) }],
      },
      [complete],
    );
    // What Update does.
    act(() => {
      resumeJob("org/model");
    });
    const source = await runningSource();
    source.emitJob(job);

    source.emitJob({ ...job, is_update: true });
    expect(await screen.findByText(t.states.updating)).toBeInTheDocument();
    expect(within(block()).getByRole("button", { name: t.job.cancel })).toBeInTheDocument();
    // No Update of an archive that is being updated (owner, 2026-12-09).
    const update = within(pageHeader()).getByRole("button", { name: t.states.update });
    expect(update).toBeDisabled();
  });

  it("opens the model's detail page from the job route and follows its progress", async () => {
    renderJobRoute();
    expect(await runningSource()).toBeDefined();

    expect(await screen.findByRole("heading", { level: 3, name: "org/model" })).toBeInTheDocument();
    expect(within(pageHeader()).getByRole("button", { name: t.detail.back })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Activity/ })).not.toBeInTheDocument();
  });

  it("follows per-file and overall progress", async () => {
    renderJobRoute();
    const source = await runningSource();
    await screen.findByRole("heading", { level: 3, name: "org/model" });
    expect(source.url).toBe("/api/jobs/org%2Fmodel/events");
    source.emitJob(job);

    expect(
      await screen.findByText(t.job.progress(1, 2, formatBytes(512), formatBytes(2048))),
    ).toBeInTheDocument();
    // The list says which file is arriving, and how far it is (owner, 2026-12-09).
    expect(screen.getByText(t.job.downloadingFiles(1))).toBeInTheDocument();
    const arriving = screen.getByText("model.gguf").closest("li");
    expect(arriving).toHaveAttribute("data-in-flight", "true");
    expect(arriving).toHaveTextContent(t.job.fileDownloading);
    expect(arriving).toHaveTextContent(t.job.fileReceived(formatBytes(256), formatBytes(1024)));
    expect(arriving?.querySelector("progress")).toHaveAttribute("value", "256");
    expect(screen.getByText("done.gguf").closest("li")).not.toHaveAttribute("data-in-flight");
    expect(screen.getByText("done.gguf").closest("li")).toHaveTextContent("done");
    expect(
      screen.getByText(t.job.progress(1, 2, formatBytes(512), formatBytes(2048))),
    ).toHaveAttribute("aria-live", "polite");
    expect(screen.getByText("done.gguf")).toBeInTheDocument();
    expect(within(block()).getByRole("button", { name: t.job.cancel })).toBeInTheDocument();
  });

  it("says Pausing from the click until the job has really stopped", async () => {
    const requests = renderJobRoute({
      "POST /api/jobs/org%2Fmodel/cancel": () =>
        jsonResponse({ repo_id: "org/model", status: "cancelling" }),
    });
    const source = await runningSource();
    await screen.findByRole("heading", { level: 3, name: "org/model" });
    source.emitJob(job);
    await screen.findByText(t.job.progress(1, 2, formatBytes(512), formatBytes(2048)));

    // The pause in the page header.
    fireEvent.click(within(pageHeader()).getByRole("button", { name: t.library.actions.pause }));
    fireEvent.click(
      within(await screen.findByRole("dialog", { name: t.states.pauseTitle })).getByRole("button", {
        name: t.states.confirmPause,
      }),
    );
    await waitFor(() => {
      expect(requests.at(-1)?.url.pathname).toBe("/api/jobs/org%2Fmodel/cancel");
    });

    // The job is still running, so nothing may look as if it had stopped.
    const waiting = await within(pageHeader()).findByRole("button", { name: t.job.pausing });
    expect(waiting).toBeDisabled();
    expect(waiting).toHaveClass("is-waiting");
    expect(within(pageHeader()).getByText(t.job.pausing)).toBeInTheDocument();
    const pausedInBlock = await within(block()).findByRole("button", { name: t.job.pausing });
    expect(pausedInBlock).toBeDisabled();
    expect(within(block()).getByText(t.activity.pausing)).toBeInTheDocument();
    source.emitJob({ ...job, bytes_done: 768 });
    await screen.findByText(t.job.progress(1, 2, formatBytes(768), formatBytes(2048)));
    expect(within(block()).getByText(t.activity.pausing)).toBeInTheDocument();

    source.emitDone({
      repo_id: "org/model",
      dir_name: "org--model",
      outcome: "cancelled",
      error: null,
    });
    expect(await screen.findByText(t.job.canceled)).toBeInTheDocument();
    expect(screen.queryByText(t.activity.pausing)).not.toBeInTheDocument();
  });

  it("pauses from the block too, and takes Pausing back when the request fails", async () => {
    const requests = renderJobRoute({
      "POST /api/jobs/org%2Fmodel/cancel": () => errorResponse(500, "server-broken"),
    });
    const source = await runningSource();
    await screen.findByRole("heading", { level: 3, name: "org/model" });
    source.emitJob(job);

    fireEvent.click(within(block()).getByRole("button", { name: t.job.cancel }));
    fireEvent.click(
      within(await screen.findByRole("dialog", { name: t.states.pauseTitle })).getByRole("button", {
        name: t.states.confirmPause,
      }),
    );
    await waitFor(() => {
      expect(requests.at(-1)?.url.pathname).toBe("/api/jobs/org%2Fmodel/cancel");
    });

    expect(await within(block()).findByText(t.job.actionFailedTitle)).toBeInTheDocument();
    expect(screen.queryByText(t.activity.pausing)).not.toBeInTheDocument();
    expect(
      within(pageHeader()).getByRole("button", { name: t.library.actions.pause }),
    ).toBeEnabled();
  });

  it("closes the stream, reloads the model and stays on the detail page when the job completes", async () => {
    let finished = false;
    renderJobRoute({
      "GET /api/models/org--model": () =>
        jsonResponse({
          dir_name: "org--model",
          path: "/models/org--model",
          state: finished ? "complete" : "in_progress",
          repo_id: "org/model",
          revision,
          files: [],
          job: finished ? null : job,
        }),
    });
    const source = await runningSource();
    await screen.findByRole("heading", { level: 3, name: "org/model" });
    finished = true;
    source.emitDone({ repo_id: "org/model", dir_name: "org--model", outcome: "complete" });

    // The block goes, and the details say what was archived, not what was running.
    await waitFor(() => {
      expect(
        screen.queryByRole("heading", { level: 3, name: "org/model" }),
      ).not.toBeInTheDocument();
    });
    expect(
      await within(pageHeader()).findByText(t.states.modelState("complete")),
    ).toBeInTheDocument();
    expect(
      within(pageHeader()).queryByText(t.states.modelState("in_progress")),
    ).not.toBeInTheDocument();
    expect(source.close).toHaveBeenCalled();
    expect(
      screen.getByRole("heading", { level: 3, name: t.detail.localTitle }),
    ).toBeInTheDocument();
  });

  it("shows a failed job: the outcome in bold, the sentence written out, the actions in the header", async () => {
    let deleted = false;
    const requests = renderJobRoute({
      // The library no longer lists a model once it is deleted.
      "GET /api/models": () =>
        jsonResponse({
          models: deleted ? [] : [running],
          skipped: [],
          free_space: 1,
        }),
      "POST /api/models": () =>
        jsonResponse({ repo_id: "org/model", dir_name: "org--model", status: "in_progress" }, 202),
      "DELETE /api/models/org--model": () => {
        deleted = true;
        return jsonResponse({ dir_name: "org--model", deleted: "incomplete" });
      },
    });
    const source = await runningSource();
    await screen.findByRole("heading", { level: 3, name: "org/model" });
    source.emitJob({ ...job, status: "failed", running: false, error: "server-401" });
    source.emitDone({
      repo_id: "org/model",
      dir_name: "org--model",
      outcome: "failed",
      error: "server-401",
    });

    // The outcome is the bold line, and the sentence is written out: no
    // disclosure to open, and no action in the block (owner, 2026-12-11).
    const outcome = await screen.findByText(t.job.failed);
    expect(outcome.tagName).toBe("STRONG");
    expect(screen.getByText("server-401")).toBeVisible();
    expect(screen.queryByText(t.errors.details)).not.toBeInTheDocument();
    expect(
      within(block())
        .queryAllByRole("button")
        .map((button) => button.getAttribute("aria-label")),
    ).not.toContain(t.job.continueAction);
    expect(within(block()).queryByRole("button", { name: t.states.delete })).toBeNull();
    // Continue and Delete are in the header above.
    const continueButton = within(pageHeader()).getByRole("button", {
      name: t.job.continueAction,
    });
    expect(continueButton).toHaveAttribute("title", t.job.continueTooltip);
    fireEvent.click(continueButton);
    fireEvent.click(
      within(await screen.findByRole("dialog", { name: t.states.continueTitle })).getByRole(
        "button",
        {
          name: t.states.confirmContinue,
        },
      ),
    );
    await waitFor(() => {
      expect(requests.at(-1)?.url.pathname).toBe("/api/models");
      expect(requests.at(-1)?.body).toEqual({
        repo_id: "org/model",
        revision,
        selected_files: ["done.gguf", "model.gguf"],
      });
    });
    const restarted = FakeEventSource.instances.at(-1);
    restarted?.emitJob({ ...job, status: "failed", running: false, error: "server-401" });
    restarted?.emitDone({
      repo_id: "org/model",
      dir_name: "org--model",
      outcome: "failed",
      error: "server-401",
    });
    await screen.findByText(t.job.failed);

    fireEvent.click(within(pageHeader()).getByRole("button", { name: t.states.delete }));
    fireEvent.click(
      within(await screen.findByRole("dialog", { name: t.states.deleteTitle })).getByRole(
        "button",
        {
          name: t.states.confirmDelete,
        },
      ),
    );
    await waitFor(() => {
      expect(
        requests.filter(
          (request) =>
            request.method === "DELETE" && request.url.pathname === "/api/models/org--model",
        ),
      ).toHaveLength(1);
    });
    // The model is gone, so the detail page returns to the library.
    await waitFor(() => {
      expect(window.location.hash).toBe("#/library");
    });
  });

  it("says in the header why Continue is unavailable when the job has no revision", async () => {
    const requests = renderJobRoute();
    const source = await runningSource();
    await screen.findByRole("heading", { level: 3, name: "org/model" });
    source.emitJob({ ...job, status: "failed", running: false, revision: null });
    source.emitDone({
      repo_id: "org/model",
      dir_name: "org--model",
      outcome: "failed",
      error: "server-401",
    });

    const continueButton = await within(pageHeader()).findByRole("button", {
      name: t.job.continueAction,
    });
    expect(continueButton).toBeDisabled();
    expect(continueButton).toHaveAttribute("title", t.job.continueUnavailable);
    expect(within(pageHeader()).getByText(t.job.continueUnavailable)).toBeInTheDocument();
    fireEvent.click(continueButton);
    expect(requests.filter((request) => request.method === "POST")).toHaveLength(0);
  });

  it("says canceled in bold, and the header offers delete", async () => {
    renderJobRoute();
    const source = await runningSource();
    await screen.findByRole("heading", { level: 3, name: "org/model" });
    source.emitDone({
      repo_id: "org/model",
      dir_name: "org--model",
      outcome: "cancelled",
      error: null,
    });

    expect((await screen.findByText(t.job.canceled)).tagName).toBe("STRONG");
    expect(within(pageHeader()).getByRole("button", { name: t.states.delete })).toBeInTheDocument();
    expect(within(block()).queryByRole("button", { name: t.states.delete })).toBeNull();
  });

  it("says Reconnecting and follows the job again after the delay", async () => {
    renderJobRoute({ "GET /api/jobs/org%2Fmodel": () => jsonResponse(job) });
    await screen.findByRole("heading", { level: 3, name: "org/model" });
    const source = await runningSource();
    source.emitJob(job);
    vi.useFakeTimers();
    source.emitError();
    await act(async () => {});

    expect(screen.getByText(t.activity.reconnecting)).toBeInTheDocument();
    await vi.advanceTimersByTimeAsync(reattachDelayMs);

    expect(FakeEventSource.instances).toHaveLength(2);
    FakeEventSource.instances[1].emitJob({ ...job, bytes_done: 1024 });
    await act(async () => {});
    expect(
      screen.getByText(t.job.progress(1, 2, formatBytes(1024), formatBytes(2048))),
    ).toBeInTheDocument();
    expect(screen.queryByText(t.activity.reconnecting)).not.toBeInTheDocument();
  });

  it("ends a missing job quietly", async () => {
    renderJobRoute({
      "GET /api/jobs/org%2Fmodel": () => errorResponse(404, "server-no-job"),
    });
    await screen.findByRole("heading", { level: 3, name: "org/model" });
    const source = await runningSource();
    source.emitJob(job);
    vi.useFakeTimers();
    source.emitError();
    await vi.advanceTimersByTimeAsync(reattachDelayMs);

    // Not rebuilt from the detail's old copy of the job.
    await act(async () => {});
    expect(screen.queryByRole("heading", { level: 3, name: "org/model" })).not.toBeInTheDocument();
    expect(
      screen.getByRole("heading", { level: 3, name: t.detail.localTitle }),
    ).toBeInTheDocument();
  });

  it("announces state changes without repeating every byte", async () => {
    renderJobRoute();
    await screen.findByRole("heading", { level: 3, name: "org/model" });
    const source = await runningSource();
    const live = screen.getByLabelText(t.activity.liveLabel);
    expect(live).toHaveAttribute("aria-live", "polite");

    source.emitJob(job);
    await screen.findByText(t.job.progress(1, 2, formatBytes(512), formatBytes(2048)));
    expect(live.textContent).toBe(
      t.activity.announcement("org/model", t.states.modelState("in_progress")),
    );

    source.emitJob({ ...job, bytes_done: 1024 });
    await screen.findByText(t.job.progress(1, 2, formatBytes(1024), formatBytes(2048)));
    expect(live.textContent).toBe(
      t.activity.announcement("org/model", t.states.modelState("in_progress")),
    );

    source.emitDone({
      repo_id: "org/model",
      dir_name: "org--model",
      outcome: "failed",
      error: "server-401",
    });
    await screen.findByText(t.job.failed);
    expect(live.textContent).toBe(t.activity.announcement("org/model", t.job.failed));
  });
});
