import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CheckProgress, JobView, ModelCard, UpdateRecord } from "../api/endpoints";
import { getBackendHealthSnapshot, resetBackendHealthStore } from "../backendHealth";
import { formatBytes, formatRelativeTime, t } from "../i18n";
import { DEFAULT_SORT, DEFAULT_VIEW } from "../libraryView";
import type { LibraryView, Sort } from "../libraryView";
import { libraryIdlePollMs, libraryPollMs, resetJobStore, resumeJob } from "../jobs/store";
import { routeUrl } from "../navigation";
import {
  errorResponse,
  jsonResponse,
  mockApi,
  stubEventSource,
  stubMatchMedia,
  type FetchHandler,
} from "../testSupport";
import { Library } from "./Library";
import { LibraryCards } from "./library/LibraryCards";

const complete: ModelCard = {
  archived_at: "2026-11-25T10:00:00Z",
  dir_name: "org--model",
  format: ["gguf"],
  license: "apache-2.0",
  parameter_count: 7_000_000_000,
  partial: false,
  quantization: ["q4_k_m"],
  repo_id: "org/model",
  requested_revision: "main",
  revision: "1234567890abcdef1234567890abcdef12345678",
  runtime: ["llama.cpp"],
  state: "complete",
  tags: ["tag-one", "tag-two"],
  total_size: 2 * 1024 * 1024 * 1024,
};

const second: ModelCard = {
  ...complete,
  archived_at: "2026-11-26T10:00:00Z",
  dir_name: "org--other",
  format: ["safetensors"],
  license: "mit",
  parameter_count: 1_000_000,
  partial: false,
  quantization: ["bf16"],
  repo_id: "org/other",
  requested_revision: "revision",
  revision: "abcdef1234567890abcdef1234567890abcdef12",
  runtime: ["transformers"],
  tags: ["other-tag"],
  total_size: 1024,
};

const partialArchive: ModelCard = {
  ...complete,
  dir_name: "org--partial",
  repo_id: "org/partial",
  partial: true,
};

const stoppedJob: JobView = {
  repo_id: "org/model",
  dir_name: "org--model",
  status: "failed",
  running: false,
  files_done: 0,
  files_total: 1,
  bytes_done: 0,
  bytes_total: 512,
  current_file: null,
  current_file_bytes: 0,
  current_file_total: 512,
  requested_revision: "main",
  revision: "1234567890abcdef1234567890abcdef12345678",
  is_update: false,
  override_schedule: false,
  selected_files: ["model.gguf"],
  error: null,
  files: [
    { path: "model.gguf", expected_size: 512, status: "pending", in_flight: true, received: 0 },
  ],
};

const upstreamRevision = "abcdef1234567890abcdef1234567890abcdef12";
const checkedAt = new Date(0).toISOString();

function updateRecord(status: UpdateRecord["status"]): UpdateRecord {
  return {
    checked_at: checkedAt,
    downloads: 1234,
    error: null,
    last_modified: "2026-12-01T10:00:00Z",
    likes: 56,
    requested_revision: "main",
    status,
    upstream_revision: upstreamRevision,
  };
}

function progress(running: boolean, done: number, total: number, failures = 0): CheckProgress {
  return { running, done, total, failures };
}

const navigate = vi.fn();

function renderLibrary(
  view: LibraryView = DEFAULT_VIEW,
  sort: Sort = DEFAULT_SORT,
  models: ModelCard[] = [complete],
  handlers: Record<string, FetchHandler> = {},
) {
  const requests = mockApi({
    "GET /api/models": () =>
      jsonResponse({
        models,
        skipped: [],
        free_space: 10 * 1024 ** 3,
        total_space: 20 * 1024 ** 3,
      }),
    ...handlers,
  });
  const result = render(<Library view={view} sort={sort} onNavigate={navigate} />);
  return { ...result, requests };
}

function renderLibraryWithJob(
  job: JobView,
  model: ModelCard = complete,
  handlers: Record<string, FetchHandler> = {},
) {
  const sources = stubEventSource();
  resetJobStore();
  const requests = mockApi({
    "GET /api/models": () =>
      jsonResponse({ models: [model], skipped: [], free_space: 10 * 1024 ** 3 }),
    ...handlers,
  });
  resumeJob("org/model");
  sources[0].emitJob(job);
  sources[0].emitDone({
    repo_id: "org/model",
    dir_name: "org--model",
    outcome: job.status === "in_progress" ? "complete" : job.status,
    error: job.error ?? null,
  });
  const result = render(<Library view={DEFAULT_VIEW} sort={DEFAULT_SORT} onNavigate={navigate} />);
  return { ...result, requests };
}

function rowFor(name: string): HTMLTableRowElement {
  const row = screen.getByRole("link", { name }).closest("tr");
  if (row === null) {
    throw new Error(`No table row contains ${name}`);
  }
  return row as HTMLTableRowElement;
}

function buttonNames(button: HTMLElement): string {
  return button.getAttribute("aria-label") ?? button.textContent ?? "";
}

afterEach(() => {
  vi.useRealTimers();
  resetBackendHealthStore();
  resetJobStore();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

beforeEach(() => {
  vi.clearAllMocks();
});

describe("the Library table", () => {
  it("shows the columns and one roomy row per model, with the free space", async () => {
    renderLibrary(DEFAULT_VIEW, DEFAULT_SORT, [complete, partialArchive]);

    const table = await screen.findByRole("table");
    expect(
      within(table)
        .getAllByRole("columnheader")
        .map((header) => header.getAttribute("aria-label") ?? header.textContent),
    ).toEqual([
      t.library.table.name,
      t.library.table.laboratory,
      t.library.table.size,
      t.library.table.status,
      t.library.table.actions,
    ]);
    expect(document.querySelector(".library-toolbar")).toBeNull();
    const headingTools = document.querySelector<HTMLElement>(
      ".screen-heading .library-heading-tools",
    );
    expect(headingTools).not.toBeNull();
    expect(headingTools?.querySelector(".storage-bar")).not.toBeNull();
    const headingActions = headingTools?.querySelector<HTMLElement>(".library-heading-actions");
    expect(
      Array.from(headingActions?.children ?? []).map((child) => child.getAttribute("aria-label")),
    ).toEqual([t.library.rescan, t.library.update.checkAll]);
    const row = rowFor("model");
    expect(row.querySelector(".model-secondary")).toBeNull();
    expect(within(row).getByRole("link", { name: "model" })).toHaveAttribute(
      "href",
      routeUrl({ name: "detail", dirName: "org--model" }),
    );
    expect(within(row).getByText("org")).toBeInTheDocument();
    expect(within(row).queryByText("org/model")).not.toBeInTheDocument();
    expect(within(row).getByText(formatBytes(2 * 1024 ** 3))).toBeInTheDocument();
    expect(within(row).getByText(t.states.modelState("complete"))).toBeInTheDocument();
    expect(within(row).queryByText(t.states.partial)).not.toBeInTheDocument();
    const partialRow = rowFor("partial");
    expect(partialRow.querySelectorAll(".badge--partial")).toHaveLength(1);
    expect(partialRow.querySelector(".badge--partial")).toHaveTextContent(t.states.partial);
    expect(within(partialRow).queryByText(t.states.modelState("complete"))).not.toBeInTheDocument();
    // One bar of the disk, at the title's far end: the archived models, the
    // rest of the disk, and what is free (owner, 2026-12-11: one bare number
    // could be read as either the archive's size or the free space).
    const bar = document.querySelector<HTMLElement>(".screen-heading .storage-bar");
    expect(bar).not.toBeNull();
    const archivedBytes = (complete.total_size ?? 0) + (partialArchive.total_size ?? 0);
    const freeBytes = 10 * 1024 ** 3;
    const totalBytes = 20 * 1024 ** 3;
    const otherBytes = totalBytes - freeBytes - archivedBytes;
    expect(bar).toHaveTextContent(
      t.library.storageShort(formatBytes(archivedBytes), formatBytes(totalBytes)),
    );
    const label = t.library.storageLabel(
      formatBytes(archivedBytes),
      formatBytes(otherBytes),
      formatBytes(freeBytes),
      formatBytes(totalBytes),
    );
    expect(bar).toHaveAttribute("title", label);
    expect(bar).toHaveAttribute("aria-label", label);
    const share = (bytes: number) => `${(bytes / totalBytes) * 100}%`;
    const fills = bar?.querySelectorAll(".storage-fill");
    expect(fills).toHaveLength(3);
    expect(fills?.[0]).toHaveStyle({ width: share(archivedBytes) });
    expect(fills?.[1]).toHaveStyle({ width: share(otherBytes) });
    expect(fills?.[2]).toHaveStyle({ width: share(freeBytes) });
    // The words are the description only: nothing of them is written out.
    expect(screen.queryByText(label)).not.toBeInTheDocument();
    expect(screen.queryByText("Every model in this archive.")).not.toBeInTheDocument();
  });

  it("gives every state its status badge and row actions, always including Update", async () => {
    const inProgress: ModelCard = {
      ...complete,
      dir_name: "org--running",
      repo_id: "org/running",
      state: "in_progress",
      partial: false,
    };
    const incomplete: ModelCard = {
      ...complete,
      dir_name: "org--incomplete",
      repo_id: "org/incomplete",
      state: "incomplete",
      partial: false,
    };
    renderLibrary(DEFAULT_VIEW, DEFAULT_SORT, [complete, partialArchive, inProgress, incomplete]);

    await screen.findByRole("table");
    const completeRow = rowFor("model");
    const runningRow = rowFor("running");
    const incompleteRow = rowFor("incomplete");

    const partialRow = rowFor("partial");
    for (const [row, state] of [
      [completeRow, "complete"],
      [partialRow, "partial"],
      [runningRow, "in_progress"],
      [incompleteRow, "incomplete"],
    ] as const) {
      expect(row).toHaveAttribute("data-state", state);
      expect(row.querySelector(".state-icon")).toBeNull();
      expect(row.querySelector(".details-toggle")).toBeNull();
      expect(row.querySelector(".model-state-badges")).toHaveTextContent(
        t.states.modelState(state),
      );
    }
    // All four basic actions appear in order; Pause/Resume share the extra leading slot.
    const rowControls = (row: HTMLElement) =>
      Array.from(row.querySelectorAll<HTMLElement>(".model-actions > .icon-button")).map(
        buttonNames,
      );
    expect(rowControls(completeRow)).toEqual([
      t.detail.viewHub,
      t.detail.upstream.checkOne,
      t.states.update,
      t.states.delete,
    ]);
    expect(within(completeRow).getByRole("link", { name: t.detail.viewHub })).toHaveAttribute(
      "target",
      "_blank",
    );
    expect(
      within(completeRow).getByRole("button", { name: t.detail.upstream.checkOne }),
    ).toBeEnabled();
    expect(within(completeRow).getByRole("button", { name: t.states.update })).toBeEnabled();
    expect(within(completeRow).getByRole("button", { name: t.states.delete })).toBeEnabled();
    expect(within(partialRow).getByRole("button", { name: t.states.update })).toBeEnabled();
    expect(rowControls(runningRow)).toEqual([
      t.library.actions.pause,
      t.detail.viewHub,
      t.detail.upstream.checkOne,
      t.states.update,
      t.states.delete,
    ]);
    expect(
      within(runningRow).getByRole("button", { name: t.detail.upstream.checkOne }),
    ).toBeDisabled();
    expect(within(runningRow).getByRole("button", { name: t.states.update })).toBeDisabled();
    expect(within(runningRow).getByRole("button", { name: t.states.delete })).toBeDisabled();
    expect(rowControls(incompleteRow)).toEqual([
      t.job.continueAction,
      t.detail.viewHub,
      t.detail.upstream.checkOne,
      t.states.update,
      t.states.delete,
    ]);
    expect(
      within(incompleteRow).getByRole("button", { name: t.detail.upstream.checkOne }),
    ).toBeDisabled();
    expect(within(incompleteRow).getByRole("button", { name: t.states.update })).toBeDisabled();
    expect(within(incompleteRow).getByRole("button", { name: t.states.delete })).toBeEnabled();
    // Update uses a distinct icon from Check all for updates.
    const checkAllPath = screen
      .getByRole("button", { name: t.library.update.checkAll })
      .querySelector("svg")?.innerHTML;
    const updatePath = within(completeRow)
      .getByRole("button", { name: t.states.update })
      .querySelector("svg")?.innerHTML;
    expect(updatePath).toBeTruthy();
    expect(updatePath).not.toBe(checkAllPath);
  });

  it("runs Check for updates directly from a row without confirmation and lets View on the Hub open without navigating", async () => {
    const requests = mockApi({
      "GET /api/models": () => jsonResponse({ models: [complete], skipped: [], free_space: 100 }),
      "POST /api/updates/check": () =>
        jsonResponse({ running: false, done: 1, total: 1, failures: 0 }, 202),
    });
    render(<Library view={DEFAULT_VIEW} sort={DEFAULT_SORT} onNavigate={navigate} />);
    await screen.findByRole("link", { name: "model" });
    const row = rowFor("model");

    const hubLink = within(row).getByRole("link", { name: t.detail.viewHub });
    expect(hubLink).toHaveAttribute(
      "href",
      `https://huggingface.com/org/model/tree/${complete.revision}`,
    );
    expect(hubLink).toHaveAttribute("target", "_blank");
    fireEvent.click(hubLink);
    expect(navigate).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    fireEvent.click(within(row).getByRole("button", { name: t.detail.upstream.checkOne }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await waitFor(() => {
      expect(requests.find((request) => request.method === "POST")?.body).toEqual({
        dir_names: ["org--model"],
      });
    });
    expect(navigate).not.toHaveBeenCalled();
  });

  it("splits laboratory and model name, falling back when repo_id is missing", async () => {
    const qwen: ModelCard = {
      ...complete,
      dir_name: "qwen--qwen4-35b-a3b",
      repo_id: "qwen/qwen4-35b-a3b",
    };
    const orphan: ModelCard = {
      ...complete,
      dir_name: "orphan-dir",
      repo_id: null,
      state: "incomplete",
    };
    renderLibrary(DEFAULT_VIEW, DEFAULT_SORT, [qwen, orphan]);

    await screen.findByRole("link", { name: "qwen4-35b-a3b" });
    const qwenRow = rowFor("qwen4-35b-a3b");
    expect(within(qwenRow).getByText("qwen")).toBeInTheDocument();
    expect(within(qwenRow).queryByText("qwen/qwen4-35b-a3b")).not.toBeInTheDocument();

    const orphanRow = rowFor("orphan-dir");
    expect(within(orphanRow).getByText(t.states.unknown)).toBeInTheDocument();
  });

  it("marks only an update and a gone repository, beside the state badge", async () => {
    const withStatus = (status: UpdateRecord["status"], name: string): ModelCard => ({
      ...complete,
      dir_name: `org--${name}`,
      repo_id: `org/${name}`,
      update: updateRecord(status),
    });
    renderLibrary(DEFAULT_VIEW, DEFAULT_SORT, [
      withStatus("update_available", "newer"),
      withStatus("gone", "gone"),
      withStatus("current", "current"),
      withStatus("rate_limited", "limited"),
      withStatus("unreachable", "offline"),
      { ...complete, dir_name: "org--never", repo_id: "org/never", update: null },
    ]);

    await screen.findByRole("table");
    const newerRow = rowFor("newer");
    const goneRow = rowFor("gone");
    const expectedTitle = t.library.update.markerTitle(
      t.states.shortRevision(upstreamRevision),
      formatRelativeTime(checkedAt),
    );
    const updateBadge = within(newerRow).getByText(t.library.update.markerUpdate);
    const goneBadge = within(goneRow).getByText(t.library.update.markerGone);

    expect(updateBadge).toHaveClass("badge--update");
    expect(updateBadge).toHaveAttribute("title", expectedTitle);
    expect(goneBadge).toHaveClass("badge--warning");
    expect(goneBadge).toHaveAttribute("title", expectedTitle);
    expect(newerRow.querySelector(".model-state-badges .badge")).toHaveTextContent(
      t.states.modelState("complete"),
    );
    expect(goneRow.querySelector(".model-state-badges .badge")).toHaveTextContent(
      t.states.modelState("complete"),
    );
    for (const name of ["current", "limited", "offline", "never"]) {
      expect(
        within(rowFor(name)).queryByText(t.library.update.markerUpdate),
      ).not.toBeInTheDocument();
      expect(within(rowFor(name)).queryByText(t.library.update.markerGone)).not.toBeInTheDocument();
    }
  });

  it("puts the same marker in a stacked card beside its state", async () => {
    stubMatchMedia(true);
    renderLibrary(DEFAULT_VIEW, DEFAULT_SORT, [
      { ...complete, update: updateRecord("update_available") },
    ]);

    const card = await screen.findByRole("listitem");
    const stateCell = within(card).getByText(t.states.modelState("complete")).closest("dd");
    expect(stateCell?.querySelector(".badge")).toHaveTextContent(t.states.modelState("complete"));
    expect(within(card).getByText(t.library.update.markerUpdate)).toHaveClass("badge--update");
    expect(within(card).getByText(t.library.update.markerUpdate)).toHaveAttribute(
      "title",
      t.library.update.markerTitle(
        t.states.shortRevision(upstreamRevision),
        formatRelativeTime(checkedAt),
      ),
    );
  });

  it("switches the table for stacked cards below 800px", async () => {
    stubMatchMedia(true);
    renderLibrary();

    const cards = await screen.findByRole("list", { name: t.library.table.caption });
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(within(cards).getAllByRole("listitem")).toHaveLength(1);
  });

  it("opens the model detail page from a stacked card on small screens", async () => {
    stubMatchMedia(true);
    renderLibrary();
    const card = await screen.findByRole("listitem");
    const name = within(card).getByRole("link", { name: "model" });

    fireEvent.click(name);
    expect(navigate).toHaveBeenCalledWith({ name: "detail", dirName: "org--model" });
    expect(card.querySelector(".card-details")).toBeNull();
  });

  it("keeps the stacked card free of chevron and state icon, with data, actions and navigation", () => {
    const open = vi.fn();
    render(
      <LibraryCards
        models={[partialArchive]}
        onOpen={open}
        onNavigate={navigate}
        onChanged={() => undefined}
      />,
    );
    const card = screen.getByRole("listitem");

    expect(within(card).getByRole("link", { name: "partial" })).toHaveAttribute(
      "href",
      routeUrl({ name: "detail", dirName: "org--partial" }),
    );
    expect(card.querySelector(".model-secondary")).toBeNull();
    expect(card.querySelector(".details-toggle")).toBeNull();
    expect(card.querySelector(".state-icon")).toBeNull();
    expect(within(card).getByText(t.library.table.laboratory)).toBeInTheDocument();
    expect(within(card).getByText("org")).toBeInTheDocument();
    expect(within(card).getByText(t.library.table.size)).toBeInTheDocument();
    expect(within(card).getByText(formatBytes(complete.total_size ?? 0))).toBeInTheDocument();
    expect(within(card).getByText(t.library.table.status)).toBeInTheDocument();
    expect(card.querySelectorAll(".badge--partial")).toHaveLength(1);
    expect(card.querySelector(".badge--partial")).toHaveTextContent(t.states.partial);
    expect(within(card).queryByText(t.states.modelState("complete"))).not.toBeInTheDocument();
    expect(
      Array.from(card.querySelectorAll<HTMLElement>(".model-actions > .icon-button")).map(
        buttonNames,
      ),
    ).toEqual([t.detail.viewHub, t.detail.upstream.checkOne, t.states.update, t.states.delete]);

    fireEvent.click(within(card).getByRole("link", { name: "partial" }));
    expect(open).toHaveBeenCalledWith("org--partial");
    vi.clearAllMocks();
    fireEvent.click(within(card).getByText("org"));
    expect(open).toHaveBeenCalledWith("org--partial");
  });

  it("sorts the rows with the selected sort", async () => {
    renderLibrary(DEFAULT_VIEW, "date", [complete, second]);

    expect((await screen.findAllByRole("row"))[1]).toBe(rowFor("other"));
  });

  it("navigates from a row click and from the name link", async () => {
    renderLibrary();
    await screen.findByRole("table");
    const row = rowFor("model");

    fireEvent.click(within(row).getByText("org"));
    expect(navigate).toHaveBeenCalledWith({ name: "detail", dirName: "org--model" });
    expect(navigate).toHaveBeenCalledTimes(1);
    vi.clearAllMocks();

    fireEvent.click(within(row).getByRole("link", { name: "model" }));
    expect(navigate).toHaveBeenCalledWith({ name: "detail", dirName: "org--model" });
    expect(navigate).toHaveBeenCalledTimes(1);
  });

  it("confirms before updating a row from Actions", async () => {
    const sources = stubEventSource();
    resetJobStore();
    const requests = mockApi({
      "GET /api/models": () => jsonResponse({ models: [complete], skipped: [], free_space: 100 }),
      "POST /api/models/org--model/update": () =>
        jsonResponse({ repo_id: "org/model", dir_name: "org--model", status: "in_progress" }, 202),
    });
    render(<Library view={DEFAULT_VIEW} sort={DEFAULT_SORT} onNavigate={navigate} />);
    await screen.findByRole("link", { name: "model" });
    const row = rowFor("model");

    fireEvent.click(within(row).getByRole("button", { name: t.states.update }));
    const dialog = screen.getByRole("dialog", { name: t.states.updateTitle });
    expect(dialog).toHaveTextContent(t.states.updateMessage("org/model"));
    expect(requests.map((request) => request.method)).toEqual(["GET"]);

    fireEvent.click(within(dialog).getByRole("button", { name: t.states.cancel }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    expect(requests.map((request) => request.method)).toEqual(["GET"]);

    fireEvent.click(within(row).getByRole("button", { name: t.states.update }));
    fireEvent.click(
      within(screen.getByRole("dialog", { name: t.states.updateTitle })).getByRole("button", {
        name: t.states.confirmUpdate,
      }),
    );
    await waitFor(() => {
      const request = requests.find((candidate) => candidate.method === "POST");
      expect(request?.url.pathname).toBe("/api/models/org--model/update");
      expect(request?.body).toEqual({ revision: "main", selected_files: null });
    });
    expect(sources[0]?.url).toBe("/api/jobs/org%2Fmodel/events");
    expect(navigate).toHaveBeenCalledWith({ name: "progress", repoId: "org/model" });
  });

  it("confirms before pausing an in-progress row by cancelling its job", async () => {
    const sources = stubEventSource();
    resetJobStore();
    resumeJob("org/model");
    const { requests } = renderLibrary(
      DEFAULT_VIEW,
      DEFAULT_SORT,
      [{ ...complete, state: "incomplete", partial: false }],
      {
        "POST /api/jobs/org%2Fmodel/cancel": () =>
          jsonResponse({ repo_id: "org/model", status: "cancelling" }),
      },
    );
    await screen.findByRole("link", { name: "model" });
    expect(sources).toHaveLength(1);

    const row = rowFor("model");
    fireEvent.click(within(row).getByRole("button", { name: t.library.actions.pause }));
    const dialog = screen.getByRole("dialog", { name: t.states.pauseTitle });
    expect(requests.filter((request) => request.method === "POST")).toHaveLength(0);
    fireEvent.click(within(dialog).getByRole("button", { name: t.states.confirmPause }));
    await waitFor(() => {
      expect(requests.at(-1)?.url.pathname).toBe("/api/jobs/org%2Fmodel/cancel");
    });
    expect(navigate).not.toHaveBeenCalled();
  });

  it("confirms before continuing a stopped row at the pinned revision", async () => {
    const { requests } = renderLibraryWithJob(
      stoppedJob,
      { ...complete, state: "incomplete", partial: false },
      {
        "POST /api/models": () =>
          jsonResponse(
            { repo_id: "org/model", dir_name: "org--model", status: "in_progress" },
            202,
          ),
      },
    );
    await screen.findByRole("link", { name: "model" });
    const row = rowFor("model");

    const continueButton = await within(row).findByRole("button", {
      name: t.job.continueAction,
    });
    await waitFor(() => {
      expect(continueButton).toBeEnabled();
    });
    fireEvent.click(continueButton);
    const dialog = screen.getByRole("dialog", { name: t.states.continueTitle });
    expect(requests.filter((request) => request.method === "POST")).toHaveLength(0);
    fireEvent.click(within(dialog).getByRole("button", { name: t.states.confirmContinue }));
    await waitFor(() => {
      const request = requests.find((candidate) => candidate.method === "POST");
      expect(request?.url.pathname).toBe("/api/models");
      expect(request?.body).toEqual({
        repo_id: "org/model",
        revision: "1234567890abcdef1234567890abcdef12345678",
        selected_files: ["model.gguf"],
      });
    });
    expect(navigate).toHaveBeenCalledWith({ name: "progress", repoId: "org/model" });
  });

  it("disables Continue and says why when the row has no pinned revision", async () => {
    const { requests } = renderLibraryWithJob(
      { ...stoppedJob, revision: null, selected_files: [] },
      { ...complete, state: "incomplete", partial: false },
    );
    await screen.findByRole("link", { name: "model" });
    const row = rowFor("model");

    const continueButton = await within(row).findByRole("button", {
      name: t.job.continueAction,
    });
    expect(continueButton).toBeDisabled();
    expect(within(row).getByText(t.job.continueUnavailable)).toBeInTheDocument();
    fireEvent.click(continueButton);
    expect(requests.filter((request) => request.method !== "GET")).toHaveLength(0);
    expect(navigate).not.toHaveBeenCalledWith({ name: "progress", repoId: "org/model" });
  });

  it("confirms before deleting a row", async () => {
    const requests = mockApi({
      "GET /api/models": () => jsonResponse({ models: [complete], skipped: [], free_space: 100 }),
      "DELETE /api/models/org--model": () =>
        jsonResponse({ dir_name: "org--model", deleted: "complete" }),
    });
    render(<Library view={DEFAULT_VIEW} sort={DEFAULT_SORT} onNavigate={navigate} />);
    await screen.findByRole("link", { name: "model" });
    const row = rowFor("model");

    fireEvent.click(within(row).getByRole("button", { name: t.states.delete }));
    expect(requests.map((request) => request.method)).toEqual(["GET"]);

    // A dialog, not a second icon where Delete was: a double click removes nothing.
    const dialog = await screen.findByRole("dialog", { name: t.states.deleteTitle });
    expect(dialog).toHaveTextContent(t.states.deleteMessage("org/model"));
    expect(within(row).getByRole("button", { name: t.states.delete })).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: t.states.keepIt }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    expect(requests.map((request) => request.method)).toEqual(["GET"]);

    fireEvent.click(within(row).getByRole("button", { name: t.states.delete }));
    fireEvent.click(
      await within(screen.getByRole("dialog")).getByRole("button", {
        name: t.states.confirmDelete,
      }),
    );
    await waitFor(() => {
      const request = requests.find((candidate) => candidate.method === "DELETE");
      expect(request?.url.pathname).toBe("/api/models/org--model");
    });
    expect(navigate).not.toHaveBeenCalled();
  });

  it("keeps the name link and row actions reachable and named", async () => {
    renderLibrary();
    await screen.findByRole("table");
    const row = rowFor("model");
    const link = within(row).getByRole("link", { name: "model" });
    const buttons = within(row).getAllByRole("button");

    link.focus();
    expect(link).toHaveFocus();
    expect(buttons.map(buttonNames)).toEqual([
      t.detail.upstream.checkOne,
      t.states.update,
      t.states.delete,
    ]);
    for (const button of buttons) {
      button.focus();
      expect(button).toHaveFocus();
      expect(button).toHaveAttribute("aria-label", buttonNames(button));
      expect(button).toHaveAttribute("title", buttonNames(button));
    }
  });

  it("sorts by column headers and toggles ascending and descending on repeat click", async () => {
    const view = { q: "org", format: "gguf", state: "complete" } as const;
    const alpha: ModelCard = {
      ...complete,
      dir_name: "zeta--alpha",
      repo_id: "zeta/alpha",
      total_size: 1024,
    };
    const omega: ModelCard = {
      ...complete,
      dir_name: "beta--omega",
      repo_id: "beta/omega",
      total_size: 4096,
    };
    const first = renderLibrary(DEFAULT_VIEW, "name", [omega, alpha]);
    const table = await screen.findByRole("table");

    const nameHeader = within(table).getByRole("columnheader", { name: t.library.table.name });
    expect(nameHeader).toHaveAttribute("aria-sort", "ascending");
    expect(within(table).getAllByRole("row")[1]).toBe(rowFor("alpha"));

    // Clicking the active column toggles descending without leaving the route.
    fireEvent.click(within(nameHeader).getByRole("button", { name: t.library.table.name }));
    expect(nameHeader).toHaveAttribute("aria-sort", "descending");
    expect(within(table).getAllByRole("row")[1]).toBe(rowFor("omega"));
    expect(navigate).not.toHaveBeenCalled();

    // Clicking another column navigates with the new sort.
    fireEvent.click(within(table).getByRole("button", { name: t.library.table.laboratory }));
    expect(navigate).toHaveBeenCalledWith({
      name: "library",
      q: DEFAULT_VIEW.q,
      format: DEFAULT_VIEW.format,
      state: DEFAULT_VIEW.state,
      sort: "laboratory",
    });
    vi.clearAllMocks();

    // Actions column is not sortable.
    const actionsHeader = within(table).getByRole("columnheader", {
      name: t.library.table.actions,
    });
    expect(within(actionsHeader).queryByRole("button")).toBeNull();

    // Keeps existing filter view when clicking Size.
    first.unmount();
    renderLibrary(view, "name", [complete, second]);
    const filteredTable = await screen.findByRole("table");
    fireEvent.click(within(filteredTable).getByRole("button", { name: t.library.table.size }));
    expect(navigate).toHaveBeenCalledWith({
      name: "library",
      q: "org",
      format: "gguf",
      state: "complete",
      sort: "size",
    });
  });

  it("checks every archive, polls progress, reloads and then stops polling", async () => {
    let polls = 0;
    const requests = mockApi({
      "GET /api/models": () =>
        jsonResponse({ models: [complete, second], skipped: [], free_space: 10 * 1024 ** 3 }),
      "POST /api/updates/check": () => jsonResponse(progress(true, 0, 2), 202),
      "GET /api/updates/check": () => {
        polls += 1;
        return jsonResponse(polls === 1 ? progress(true, 1, 2) : progress(false, 2, 2, 1));
      },
    });
    render(<Library view={DEFAULT_VIEW} sort={DEFAULT_SORT} onNavigate={navigate} />);
    await screen.findByRole("table");
    vi.useFakeTimers();

    fireEvent.click(screen.getByRole("button", { name: t.library.update.checkAll }));
    await act(async () => {
      await Promise.resolve();
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_000);
    });
    expect(screen.getByRole("status")).toHaveTextContent(t.library.update.checking(1, 2));
    expect(screen.getByRole("button", { name: t.library.update.checkAll })).toBeDisabled();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_000);
    });
    expect(screen.getByRole("status")).toHaveTextContent(t.library.update.checked(2, 1));
    expect(screen.getByRole("button", { name: t.library.update.checkAll })).toBeEnabled();
    expect(requests.map((request) => `${request.method} ${request.url.pathname}`)).toEqual([
      "GET /api/models",
      "POST /api/updates/check",
      "GET /api/updates/check",
      "GET /api/updates/check",
      "GET /api/models",
    ]);
    expect(requests.find((request) => request.method === "POST")?.body).toEqual({
      dir_names: null,
    });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5_000);
    });
    expect(
      requests.filter((request) => request.url.pathname === "/api/updates/check"),
    ).toHaveLength(3);
  });

  it("adopts a check that is already running instead of showing an error", async () => {
    const requests = mockApi({
      "GET /api/models": () =>
        jsonResponse({ models: [complete], skipped: [], free_space: 10 * 1024 ** 3 }),
      "POST /api/updates/check": () => errorResponse(409, "already-running", false),
      "GET /api/updates/check": () => jsonResponse(progress(true, 1, 2)),
    });
    render(<Library view={DEFAULT_VIEW} sort={DEFAULT_SORT} onNavigate={navigate} />);
    await screen.findByRole("table");

    fireEvent.click(screen.getByRole("button", { name: t.library.update.checkAll }));
    await act(async () => {
      await Promise.resolve();
    });

    expect(requests.map((request) => `${request.method} ${request.url.pathname}`)).toEqual([
      "GET /api/models",
      "POST /api/updates/check",
      "GET /api/updates/check",
    ]);
    expect(screen.getByRole("button", { name: t.library.update.checkAll })).toBeDisabled();
    expect(screen.getByRole("status")).toHaveTextContent(t.library.update.checking(1, 2));
    expect(screen.queryByText(t.library.update.checkFailedTitle)).not.toBeInTheDocument();
    expect(screen.queryByText(t.errors.byCode.conflict)).not.toBeInTheDocument();
  });

  it("keeps the listed library when starting a check cannot reach the backend", async () => {
    resetBackendHealthStore();
    const statuses: Array<UpdateRecord["status"] | null> = [
      null,
      "current",
      "update_available",
      "gone",
      "rate_limited",
      "unreachable",
    ];
    const models = statuses.map((update, index): ModelCard => ({
      ...complete,
      dir_name: `org--model-${index}`,
      repo_id: `org/model-${index}`,
      update: update === null ? null : updateRecord(update),
    }));
    const requests = mockApi({
      "GET /api/models": () => jsonResponse({ models, skipped: [], free_space: 10 * 1024 ** 3 }),
      "POST /api/updates/check": () => {
        throw new TypeError("network down");
      },
    });
    render(<Library view={DEFAULT_VIEW} sort={DEFAULT_SORT} onNavigate={navigate} />);
    await screen.findByRole("table");
    fireEvent.click(screen.getByRole("button", { name: t.library.update.checkAll }));
    await act(async () => {
      await Promise.resolve();
    });

    expect(getBackendHealthSnapshot()).toEqual({ unreachable: true, revision: 1 });
    expect(screen.queryByText(t.library.update.checkFailedTitle)).not.toBeInTheDocument();
    expect(screen.getAllByText(t.states.modelState("complete"))).toHaveLength(6);
    expect(screen.getByText(t.library.update.markerUpdate)).toBeInTheDocument();
    expect(screen.getByText(t.library.update.markerGone)).toBeInTheDocument();
    expect(requests.map((request) => request.method)).toEqual(["GET", "POST"]);
  });

  it("shows the empty state when no model is archived", async () => {
    mockApi({
      "GET /api/models": () => jsonResponse({ models: [], skipped: [], free_space: 0 }),
    });
    render(<Library view={DEFAULT_VIEW} sort={DEFAULT_SORT} onNavigate={navigate} />);

    expect(await screen.findByText(t.library.empty.title)).toBeInTheDocument();
    expect(screen.getByText(t.library.empty.body)).toBeInTheDocument();
    // The only actions are the toolbar's: a real scan of the disks, and the
    // update check. The empty state itself offers none.
    expect(screen.getAllByRole("button")).toEqual([
      screen.getByRole("button", { name: t.library.rescan }),
      screen.getByRole("button", { name: t.library.update.checkAll }),
    ]);
    expect(screen.getByRole("button", { name: t.library.update.checkAll })).toBeDisabled();
    expect(screen.getByRole("button", { name: t.library.update.checkAll })).toHaveAttribute(
      "title",
      t.library.update.checkAllUnavailable,
    );
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it("leaves Check all disabled when no archive is complete", async () => {
    renderLibrary(DEFAULT_VIEW, DEFAULT_SORT, [
      { ...complete, state: "in_progress", partial: false },
      { ...complete, dir_name: "org--broken", repo_id: "org/broken", state: "incomplete" },
    ]);

    const checkAll = await screen.findByRole("button", { name: t.library.update.checkAll });
    expect(checkAll).toBeDisabled();
    expect(checkAll).toHaveAttribute("title", t.library.update.checkAllUnavailable);
  });

  it("shows no match with no action when the search is empty", async () => {
    renderLibrary({ q: "", format: "all", state: "in_progress" }, DEFAULT_SORT, [complete, second]);

    expect(await screen.findByText(t.library.noMatch.title)).toBeInTheDocument();
    expect(screen.getByText(t.library.noMatch.body(""))).toBeInTheDocument();
    // The only actions are the toolbar's: a real scan of the disks, and the
    // update check. The empty state itself offers none.
    expect(screen.getAllByRole("button")).toEqual([
      screen.getByRole("button", { name: t.library.rescan }),
      screen.getByRole("button", { name: t.library.update.checkAll }),
    ]);
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it("shows no match and points at the header search for the term", async () => {
    renderLibrary({ q: "nothing", format: "all", state: "all" }, DEFAULT_SORT, [complete, second]);

    expect(await screen.findByText(t.library.noMatch.title)).toBeInTheDocument();
    expect(screen.getByText(t.library.noMatch.body("nothing"))).toBeInTheDocument();
    // The only actions are the toolbar's: a real scan of the disks, and the
    // update check. The empty state itself offers none.
    expect(screen.getAllByRole("button")).toEqual([
      screen.getByRole("button", { name: t.library.rescan }),
      screen.getByRole("button", { name: t.library.update.checkAll }),
    ]);
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it("renders three hundred models client-side", async () => {
    const models = Array.from({ length: 300 }, (_, index): ModelCard => {
      const number = `${index + 1}`.padStart(3, "0");
      return {
        ...complete,
        repo_id: `org/model-${number}`,
        dir_name: `org--model-${number}`,
      };
    });
    const { container } = renderLibrary(DEFAULT_VIEW, DEFAULT_SORT, models);

    await screen.findByRole("table");
    expect(container.querySelectorAll("tbody tr.model-row")).toHaveLength(300);
  });

  it("shows the backend's message and retries when the archive root is missing", async () => {
    let missing = true;
    const requests = mockApi({
      "GET /api/models": () =>
        missing
          ? errorResponse(503, "server-root-missing")
          : jsonResponse({ models: [], skipped: [], free_space: 1 }),
    });

    render(<Library view={DEFAULT_VIEW} sort={DEFAULT_SORT} onNavigate={navigate} />);
    expect(await screen.findByText(t.errors.byCode.service_unavailable)).toBeInTheDocument();
    fireEvent.click(screen.getByText(t.errors.details));
    expect(screen.getByText("server-root-missing")).toBeInTheDocument();
    missing = false;
    fireEvent.click(screen.getByRole("button", { name: t.states.retry }));
    expect(await screen.findByText(t.library.empty.title)).toBeInTheDocument();
    expect(requests).toHaveLength(2);
  });

  it("is read again every few seconds while a job runs, without a click", async () => {
    // Owner, 2026-12-09: the page never changed unless something was clicked.
    const sources = stubEventSource();
    resetJobStore();
    const running: ModelCard = { ...complete, state: "in_progress", partial: false };
    let models = [running];
    const requests = mockApi({
      "GET /api/models": () => jsonResponse({ models, skipped: [], free_space: 1 }),
    });
    resumeJob("org/model");
    // The clock is fake before the screen mounts, so the poll is on it.
    vi.useFakeTimers();
    render(<Library view={DEFAULT_VIEW} sort={DEFAULT_SORT} onNavigate={navigate} />);
    await act(async () => {});
    expect(screen.getByRole("link", { name: "model" })).toBeInTheDocument();
    expect(requests.filter((request) => request.url.pathname === "/api/models")).toHaveLength(1);

    // A job started elsewhere, in another tab: the next read brings its row.
    models = [running, { ...complete, dir_name: "org--other", repo_id: "org/other" }];
    await act(async () => {
      await vi.advanceTimersByTimeAsync(libraryPollMs);
    });
    vi.useRealTimers();

    expect(
      await screen.findByRole("link", { name: "other" }, { timeout: 3000 }),
    ).toBeInTheDocument();
    sources[0].close();
  });

  it("is read again slowly once every entry is settled, and never from the disks", async () => {
    const requests = mockApi({
      "GET /api/models": () => jsonResponse({ models: [complete], skipped: [], free_space: 1 }),
    });
    vi.useFakeTimers();
    render(<Library view={DEFAULT_VIEW} sort={DEFAULT_SORT} onNavigate={navigate} />);
    await act(async () => {});
    const reads = () => requests.filter((request) => request.url.pathname === "/api/models");
    expect(reads()).toHaveLength(1);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(libraryPollMs);
    });
    // The quick rate is for while a job runs.
    expect(reads()).toHaveLength(1);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(libraryIdlePollMs - libraryPollMs);
    });
    vi.useRealTimers();

    // A poll costs a few files under /config: none of them asks for the disks (D29).
    expect(reads()).toHaveLength(2);
    expect(reads().every((request) => request.url.search === "")).toBe(true);
  });

  it("reads the archive disks when asked, and then shows what is there", async () => {
    // The page itself never reads them (owner, 2026-12-09): this button does.
    const requests = mockApi({
      "GET /api/models": () => jsonResponse({ models: [complete], skipped: [], free_space: 1 }),
      "GET /api/models?scan=true": () =>
        jsonResponse({
          models: [complete, { ...complete, dir_name: "org--other", repo_id: "org/other" }],
          skipped: [],
          free_space: 1,
        }),
    });
    render(<Library view={DEFAULT_VIEW} sort={DEFAULT_SORT} onNavigate={navigate} />);
    await screen.findByRole("link", { name: "model" });
    expect(screen.queryByRole("link", { name: "other" })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: t.library.rescan }));

    expect(await screen.findByRole("link", { name: "other" })).toBeInTheDocument();
    expect(
      requests.filter(
        (request) => request.url.pathname === "/api/models" && request.url.search === "?scan=true",
      ),
    ).toHaveLength(1);
  });

  it("polls without rebuilding the page: what is on it stays where it was", async () => {
    // Owner, 2026-12-09: every poll reloaded the page, back to the top.
    // A poll swaps the data; the table and rows stay mounted.
    const requests = mockApi({
      "GET /api/models": () => jsonResponse({ models: [complete], skipped: [], free_space: 1 }),
    });
    vi.useFakeTimers();
    render(<Library view={DEFAULT_VIEW} sort={DEFAULT_SORT} onNavigate={navigate} />);
    await act(async () => {});
    const libraryTable = () => screen.getByRole("table", { name: t.library.table.caption });
    const table = libraryTable();
    const row = rowFor("model");
    const reads = () => requests.filter((r) => r.url.pathname === "/api/models").length;
    expect(reads()).toBe(1);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(libraryIdlePollMs * 3);
    });
    vi.useRealTimers();

    expect(reads()).toBe(4);
    // The same table and row, not built again.
    expect(libraryTable()).toBe(table);
    expect(rowFor("model")).toBe(row);
    expect(screen.queryByText(t.library.loading)).not.toBeInTheDocument();
  });

  it("keeps an open delete dialog through a poll", async () => {
    mockApi({
      "GET /api/models": () => jsonResponse({ models: [complete], skipped: [], free_space: 1 }),
    });
    vi.useFakeTimers();
    render(<Library view={DEFAULT_VIEW} sort={DEFAULT_SORT} onNavigate={navigate} />);
    await act(async () => {});
    fireEvent.click(within(rowFor("model")).getByRole("button", { name: t.states.delete }));
    const dialog = screen.getByRole("dialog", { name: t.states.deleteTitle });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(libraryIdlePollMs);
    });
    vi.useRealTimers();

    expect(screen.getByRole("dialog")).toBe(dialog);
  });

  it("keeps the list on screen when a poll fails", async () => {
    let reads = 0;
    mockApi({
      "GET /api/models": () => {
        reads += 1;
        return reads === 1
          ? jsonResponse({ models: [complete], skipped: [], free_space: 1 })
          : errorResponse(503, "server-away");
      },
    });
    vi.useFakeTimers();
    render(<Library view={DEFAULT_VIEW} sort={DEFAULT_SORT} onNavigate={navigate} />);
    await act(async () => {});

    await act(async () => {
      await vi.advanceTimersByTimeAsync(libraryIdlePollMs);
    });
    vi.useRealTimers();

    // The unreachable-backend toast (in App) says what happened; the page keeps its content.
    expect(screen.getByRole("link", { name: "model" })).toBeInTheDocument();
    expect(screen.queryByText(t.library.unavailableTitle)).not.toBeInTheDocument();
  });

  it("shows no spinner while a poll runs", async () => {
    let reads = 0;
    mockApi({
      "GET /api/models": () => {
        reads += 1;
        // The second read never answers: the poll is still running.
        return reads === 1
          ? jsonResponse({ models: [complete], skipped: [], free_space: 1 })
          : // The mock's handler type says Response; this one never answers at all.
            (new Promise<Response>(() => {}) as unknown as Response);
      },
    });
    vi.useFakeTimers();
    render(<Library view={DEFAULT_VIEW} sort={DEFAULT_SORT} onNavigate={navigate} />);
    await act(async () => {});

    await act(async () => {
      await vi.advanceTimersByTimeAsync(libraryIdlePollMs);
    });
    vi.useRealTimers();

    expect(reads).toBe(2);
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: t.library.rescan })).toBeInTheDocument();
    expect(screen.queryByText(t.library.loading)).not.toBeInTheDocument();
  });

  it("is read again when the tab is shown again", async () => {
    let models = [complete];
    const requests = mockApi({
      "GET /api/models": () => jsonResponse({ models, skipped: [], free_space: 1 }),
    });
    const visibility = vi.spyOn(document, "visibilityState", "get");
    visibility.mockReturnValue("hidden");
    render(<Library view={DEFAULT_VIEW} sort={DEFAULT_SORT} onNavigate={navigate} />);
    await screen.findByRole("link", { name: "model" });
    const reads = () => requests.filter((request) => request.url.pathname === "/api/models").length;
    const before = reads();

    fireEvent(document, new Event("visibilitychange"));
    expect(reads()).toBe(before);
    models = [complete, { ...complete, dir_name: "org--other", repo_id: "org/other" }];
    visibility.mockReturnValue("visible");
    fireEvent(document, new Event("visibilitychange"));

    expect(await screen.findByRole("link", { name: "other" })).toBeInTheDocument();
    visibility.mockRestore();
  });

  it("updates the State cell and leading icon live from the store", async () => {
    const sources = stubEventSource();
    resetJobStore();
    resumeJob("org/model");
    const { requests } = renderLibrary(
      DEFAULT_VIEW,
      DEFAULT_SORT,
      [{ ...complete, state: "incomplete", partial: false, repo_id: null }],
      {
        "POST /api/jobs/org%2Fmodel/cancel": () =>
          jsonResponse({ repo_id: "org/model", status: "cancelling" }),
      },
    );
    await screen.findByRole("link", { name: "model" });
    const row = rowFor("model");
    expect(row).toHaveAttribute("data-state", "in_progress");
    // A running job says what it is doing, not "Incomplete" (owner, 2026-12-09).
    expect(within(row).getByText(t.states.downloading)).toBeInTheDocument();
    expect(within(row).queryByText(t.states.modelState("incomplete"))).not.toBeInTheDocument();

    const source = sources[0];
    source.emitJob({
      repo_id: "org/model",
      dir_name: "org--model",
      status: "in_progress",
      running: true,
      files_done: 1,
      files_total: 2,
      bytes_done: 512,
      bytes_total: 1024,
      current_file: "model.gguf",
      current_file_bytes: 256,
      current_file_total: 512,
      files: [
        { path: "done.gguf", expected_size: 512, status: "done" },
        { path: "model.gguf", expected_size: 512, status: "pending" },
      ],
    });

    await waitFor(() => {
      expect(row).toHaveAttribute("data-state", "in_progress");
    });
    expect(within(row).getByText(t.states.downloading)).toBeInTheDocument();
    fireEvent.click(within(row).getByRole("button", { name: t.library.actions.pause }));
    fireEvent.click(
      within(screen.getByRole("dialog", { name: t.states.pauseTitle })).getByRole("button", {
        name: t.states.confirmPause,
      }),
    );
    await waitFor(() => {
      expect(requests.at(-1)?.url.pathname).toBe("/api/jobs/org%2Fmodel/cancel");
    });

    // Asked, not yet landed: the job is still running, and still says so.
    expect(within(row).getByText(t.job.pausing)).toBeInTheDocument();
    source.emitJob({
      repo_id: "org/model",
      dir_name: "org--model",
      status: "in_progress",
      running: true,
      files_done: 1,
      files_total: 2,
      bytes_done: 640,
      bytes_total: 1024,
      current_file: "model.gguf",
      current_file_bytes: 384,
      current_file_total: 512,
    });
    await waitFor(() => {
      expect(within(row).getByText(t.job.pausing)).toBeInTheDocument();
    });

    // Landed, without a reload: the archive is unfinished and the job is paused.
    source.emitDone({
      repo_id: "org/model",
      dir_name: "org--model",
      outcome: "paused",
      error: null,
    });
    await waitFor(() => {
      expect(row).toHaveAttribute("data-state", "incomplete");
    });
    expect(within(row).getByText(t.states.paused)).toBeInTheDocument();
    expect(within(row).queryByText(t.job.pausing)).not.toBeInTheDocument();

    // Continued: an Update says so too.
    resumeJob("org/model");
    sources[1].emitJob({
      repo_id: "org/model",
      dir_name: "org--model",
      status: "in_progress",
      running: true,
      is_update: true,
      override_schedule: false,
      files_done: 0,
      files_total: 2,
      bytes_done: 0,
      bytes_total: 1024,
    });
    await waitFor(() => {
      expect(within(row).getByText(t.states.updating)).toBeInTheDocument();
    });

    sources[1].emitDone({
      repo_id: "org/model",
      dir_name: "org--model",
      outcome: "complete",
      error: null,
    });
    await waitFor(() => {
      expect(row).toHaveAttribute("data-state", "complete");
    });
    expect(within(row).getByText(t.states.modelState("complete"))).toBeInTheDocument();
  });

  it("renders unknown for missing laboratory and size on an incomplete entry", async () => {
    mockApi({
      "GET /api/models": () =>
        jsonResponse({
          models: [
            {
              ...complete,
              repo_id: null,
              total_size: null,
              format: [],
              quantization: undefined,
              runtime: [],
              archived_at: null,
              license: null,
              revision: null,
              tags: [],
              parameter_count: null,
            },
          ],
          skipped: [],
          free_space: 1,
        }),
    });

    render(<Library view={DEFAULT_VIEW} sort={DEFAULT_SORT} onNavigate={navigate} />);

    const row = await screen.findByRole("link", { name: "org--model" });
    expect(within(row.closest("tr") as HTMLElement).getAllByText(t.states.unknown)).toHaveLength(2);
  });

  it("makes no Hub request while listing the archive", async () => {
    const requests = mockApi({
      "GET /api/models": () => jsonResponse({ models: [complete], skipped: [], free_space: 1 }),
    });

    render(<Library view={DEFAULT_VIEW} sort={DEFAULT_SORT} onNavigate={navigate} />);
    await screen.findByRole("link", { name: "model" });

    expect(requests.map((request) => request.url.pathname)).toEqual(["/api/models"]);
  });
});
