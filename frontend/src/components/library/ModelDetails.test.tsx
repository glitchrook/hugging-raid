import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { resetJobStore, resumeJob } from "../../jobs/store";
import type { ModelDetail, UpdateRecord } from "../../api/endpoints";
import { formatBytes, formatDateTime, formatInteger, t } from "../../i18n";
import {
  errorResponse,
  jsonResponse,
  mockApi,
  stubEventSource,
  stubMatchMedia,
} from "../../testSupport";
import { ModelDetails } from "./ModelDetails";

const revision = "1234567890abcdef1234567890abcdef12345678";
const upstreamRevision = "abcdef1234567890abcdef1234567890abcdef12";
const checkedAt = "2026-12-04T10:00:00Z";
const uploadedAt = "2025-06-01T08:00:00Z";
const updatedAt = "2026-12-10T14:30:00Z";
const updateRecord: UpdateRecord = {
  checked_at: checkedAt,
  created_at: uploadedAt,
  downloads: 1234,
  error: null,
  last_modified: "2026-12-01T10:00:00Z",
  likes: 56,
  requested_revision: "main",
  status: "update_available",
  upstream_revision: upstreamRevision,
};

const detail: ModelDetail = {
  archived_at: "2026-11-25T10:00:00Z",
  updated_at: null,
  dir_name: "org--model",
  edited_fields: [],
  edits: null,
  files: [
    {
      path: "weights/model <1>.gguf",
      size: 1024,
      sha256: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    },
  ],
  format: ["gguf"],
  hub: { gated: false, tags: ["tag-one"], card: {} },
  job: null,
  license: "apache-2.0",
  parameter_count: 7_000_000_000,
  partial: true,
  path: "/models/org--model",
  quantization: ["q4_k_m"],
  repo_id: "org/model",
  requested_revision: "main",
  revision,
  runtime: ["llama.cpp"],
  state: "complete",
  tags: ["tag-one"],
  tool: { version: "0.1.0", huggingface_hub: "2.4.0" },
  total_size: 1024,
  upstream_files: [
    { path: "model <1>.gguf", size: 1024 },
    { path: "other.gguf", size: 2048 },
  ],
};

const detailLoaded = vi.fn();
const changed = vi.fn();
const back = vi.fn();
const navigate = vi.fn();

const savedEdits = {
  edited_fields: ["license"],
  edits: { license: "mit" },
};

function renderModelDetails(cachedDetail?: ModelDetail) {
  return render(
    <ModelDetails
      dirName="org--model"
      cachedDetail={cachedDetail}
      onDetailLoaded={detailLoaded}
      onBack={back}
      onChanged={changed}
      onNavigate={navigate}
    />,
  );
}

function blockSection(title: string): HTMLElement {
  const section = screen.getByRole("heading", { level: 3, name: title }).closest("section");
  if (section === null) {
    throw new Error(`No section holds heading ${title}`);
  }
  return section;
}

function formFor(label: string): HTMLFormElement {
  const form = screen.getByLabelText(label).closest("form");
  if (form === null) {
    throw new Error(`No form contains ${label}`);
  }
  return form;
}

afterEach(() => {
  resetJobStore();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  vi.clearAllMocks();
});

describe("the expanded model details", () => {
  it("shows the five uniform blocks in order, with no copy buttons", async () => {
    mockApi({
      "GET /api/models/org--model": () => jsonResponse({ ...detail, updated_at: updatedAt }),
    });

    renderModelDetails();

    expect(
      await screen.findByRole("heading", { level: 3, name: t.detail.localTitle }),
    ).toBeInTheDocument();
    const headings = screen.getAllByRole("heading", { level: 3 }).map((node) => node.textContent);
    expect(headings).toEqual([
      t.detail.localTitle,
      t.detail.upstream.title,
      t.detail.infoTitle,
      t.detail.tagsTitle,
      t.detail.filesTitle,
    ]);
    expect(document.querySelectorAll(".copy-button")).toHaveLength(0);
    expect(screen.queryByText("/models/org--model")).not.toBeInTheDocument();
    expect(screen.queryByText("llama.cpp")).not.toBeInTheDocument();

    // 1. Local
    const local = blockSection(t.detail.localTitle);
    expect(within(local).getByText(t.detail.fullRevision)).toBeInTheDocument();
    expect(within(local).getByText(t.states.shortRevision(revision))).toHaveAttribute(
      "title",
      revision,
    );
    expect(screen.queryByText(revision)).not.toBeInTheDocument();
    expect(within(local).getByText(t.detail.size)).toBeInTheDocument();
    expect(within(local).getByText(formatBytes(1024))).toBeInTheDocument();
    expect(within(local).getByText(t.detail.archived)).toBeInTheDocument();
    expect(within(local).getByText(formatDateTime(detail.archived_at))).toBeInTheDocument();
    expect(within(local).getByText(t.detail.latestUpdate)).toBeInTheDocument();
    expect(within(local).getByText(formatDateTime(updatedAt))).toBeInTheDocument();

    // 3. Info
    const info = blockSection(t.detail.infoTitle);
    expect(within(info).getByText(t.detail.parameters)).toBeInTheDocument();
    expect(within(info).getByText(formatInteger(7_000_000_000, "compact"))).toBeInTheDocument();
    expect(within(info).getByText(t.detail.format)).toBeInTheDocument();
    expect(within(info).getByText("gguf")).toBeInTheDocument();
    expect(within(info).getByText(t.detail.quantization)).toBeInTheDocument();
    expect(within(info).getByText("q4_k_m")).toBeInTheDocument();
    expect(within(info).getByText(t.detail.license)).toBeInTheDocument();
    expect(within(info).getByText("apache-2.0")).toBeInTheDocument();

    // 4. Tags (pill tags + edit button in the block header)
    const tags = blockSection(t.detail.tagsTitle);
    expect(within(tags).getByText("tag-one")).toHaveClass("hub-tag");
    expect(
      within(tags).getByRole("button", { name: t.detail.edit.edit(t.detail.tags) }),
    ).toBeInTheDocument();

    // 5. Files (closed by default, opens on click with Name, Size, SHA-256)
    const files = blockSection(t.detail.filesTitle);
    const filesToggle = within(files).getByRole("button", { name: t.detail.showFiles });
    expect(filesToggle).toHaveClass("details-toggle");
    expect(filesToggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("table", { name: t.detail.filesCaption })).not.toBeInTheDocument();

    fireEvent.click(filesToggle);
    expect(filesToggle).toHaveAttribute("aria-expanded", "true");
    const table = within(files).getByRole("table", { name: t.detail.filesCaption });
    expect(
      within(table)
        .getAllByRole("columnheader")
        .map((th) => th.textContent),
    ).toEqual([t.detail.filesName, t.detail.filesSize, t.detail.filesHash]);
    expect(within(table).getByText("weights/model <1>.gguf")).toBeInTheDocument();
    expect(within(table).getByText(formatBytes(1024))).toBeInTheDocument();
    const sha = "a".repeat(64);
    expect(within(table).getByText(t.states.shortRevision(sha))).toHaveAttribute("title", sha);
    expect(screen.queryByText("a".repeat(64))).not.toBeInTheDocument();
    expect(document.querySelectorAll(".copy-button")).toHaveLength(0);
  });

  it("says Never for Latest update when the local archive has not been updated", async () => {
    mockApi({
      "GET /api/models/org--model": () => jsonResponse({ ...detail, updated_at: null }),
    });

    renderModelDetails();
    await screen.findByRole("heading", { level: 3, name: t.detail.localTitle });
    expect(
      within(blockSection(t.detail.localTitle)).getByText(t.detail.neverUpdated),
    ).toBeInTheDocument();
  });

  it("separates Back navigation from model actions in the page header", async () => {
    const requests = mockApi({
      "GET /api/models/org--model": () => jsonResponse(detail),
      "DELETE /api/models/org--model": () =>
        jsonResponse({ dir_name: "org--model", deleted: "complete" }),
    });

    renderModelDetails();
    await screen.findByRole("heading", { level: 2, name: "model" });

    const nav = document.querySelector<HTMLElement>(".model-detail-nav");
    const actions = screen.getByRole("group", { name: t.library.table.actions });
    expect(nav).not.toBeNull();
    expect(within(nav as HTMLElement).getByRole("button", { name: t.detail.back })).toBeVisible();
    expect(within(nav as HTMLElement).queryByRole("button", { name: t.states.update })).toBeNull();
    expect(within(nav as HTMLElement).queryByRole("button", { name: t.states.delete })).toBeNull();
    expect(within(actions).queryByRole("button", { name: t.detail.back })).toBeNull();
    expect(
      Array.from(actions.querySelectorAll<HTMLElement>(":scope > .icon-button")).map(
        (control) => control.getAttribute("aria-label") ?? "",
      ),
    ).toEqual([t.detail.viewHub, t.detail.upstream.checkOne, t.states.update, t.states.delete]);
    expect(within(actions).getByRole("link", { name: t.detail.viewHub })).toHaveAttribute(
      "target",
      "_blank",
    );
    expect(within(actions).getByRole("button", { name: t.detail.upstream.checkOne })).toBeEnabled();
    expect(within(actions).getByRole("button", { name: t.states.update })).toBeEnabled();
    expect(within(actions).getByRole("button", { name: t.states.delete })).toBeEnabled();

    fireEvent.click(within(nav as HTMLElement).getByRole("button", { name: t.detail.back }));
    expect(back).toHaveBeenCalledTimes(1);

    fireEvent.click(within(actions).getByRole("button", { name: t.states.delete }));
    fireEvent.click(
      within(screen.getByRole("dialog", { name: t.states.deleteTitle })).getByRole("button", {
        name: t.states.confirmDelete,
      }),
    );
    await waitFor(() => {
      expect(requests.filter((request) => request.method === "DELETE")).toHaveLength(1);
    });
    expect(changed).toHaveBeenCalledTimes(1);
    expect(back).toHaveBeenCalledTimes(2);
  });

  it("renders List of Files without a table header and with stacked size · SHA-256 on small screens", async () => {
    stubMatchMedia(true);
    mockApi({
      "GET /api/models/org--model": () => jsonResponse(detail),
    });

    renderModelDetails();
    await screen.findByRole("heading", { level: 3, name: t.detail.filesTitle });
    const files = blockSection(t.detail.filesTitle);
    fireEvent.click(within(files).getByRole("button", { name: t.detail.showFiles }));

    expect(within(files).queryByRole("table")).not.toBeInTheDocument();
    expect(within(files).queryByRole("columnheader")).not.toBeInTheDocument();
    const list = within(files).getByRole("list", { name: t.detail.filesCaption });
    const item = within(list).getByRole("listitem");
    const sha = "a".repeat(64);
    expect(item.querySelector(".file-list-name")).toHaveTextContent("weights/model <1>.gguf");
    expect(item.querySelector(".file-list-meta")).toHaveTextContent(
      `${formatBytes(1024)}${t.detail.metaSeparator}${t.states.shortRevision(sha)}`,
    );
    expect(within(item).getByText(t.states.shortRevision(sha))).toHaveAttribute("title", sha);
  });

  it("encodes the Hub link even when the repository id is untrusted", async () => {
    mockApi({
      "GET /api/models/org--model": () => jsonResponse({ ...detail, repo_id: "org/model?x=1" }),
    });

    renderModelDetails();

    await screen.findByRole("heading", { level: 3, name: t.detail.upstream.title });
    expect(
      within(screen.getByRole("group", { name: t.library.table.actions })).getByRole("link", {
        name: t.detail.viewHub,
      }),
    ).toHaveAttribute(
      "href",
      "https://huggingface.com/org/model%3Fx%3D1/tree/1234567890abcdef1234567890abcdef12345678",
    );
  });

  it("shows the upstream section before any check has run", async () => {
    mockApi({
      "GET /api/models/org--model": () => jsonResponse(detail),
    });

    renderModelDetails();
    await screen.findByRole("heading", { level: 3, name: t.detail.upstream.title });

    expect(
      screen.getByRole("heading", { level: 3, name: t.detail.upstream.title }),
    ).toBeInTheDocument();
    expect(screen.getByText(t.detail.upstream.neverChecked)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: t.detail.upstream.checkOne })).toBeInTheDocument();
    expect(screen.queryByText(t.detail.upstream.clout)).not.toBeInTheDocument();
  });

  it("shows every field from the last upstream check", async () => {
    mockApi({
      "GET /api/models/org--model": () => jsonResponse({ ...detail, update: updateRecord }),
    });

    renderModelDetails();
    await screen.findByRole("heading", { level: 3, name: t.detail.upstream.title });
    const section = blockSection(t.detail.upstream.title);

    expect(within(section).getByText(t.detail.upstream.revision)).toBeInTheDocument();
    expect(within(section).getByText(t.states.shortRevision(upstreamRevision))).toHaveAttribute(
      "title",
      upstreamRevision,
    );
    expect(within(section).getByText(t.detail.upstream.uploaded)).toBeInTheDocument();
    expect(within(section).getByText(formatDateTime(uploadedAt))).toBeInTheDocument();
    expect(within(section).getByText(t.detail.upstream.modified)).toBeInTheDocument();
    expect(within(section).getByText(formatDateTime("2026-12-01T10:00:00Z"))).toBeInTheDocument();
    expect(within(section).getByText(t.detail.upstream.clout)).toBeInTheDocument();
    expect(within(section).getByLabelText(t.hub.likesLabel(56))).toHaveTextContent(
      formatInteger(56, "compact"),
    );
    expect(within(section).getByLabelText(t.hub.downloadsLabel(1234))).toHaveTextContent(
      formatInteger(1234, "compact"),
    );
    expect(
      within(screen.getByRole("group", { name: t.library.table.actions })).getByRole("link", {
        name: t.detail.viewHub,
      }),
    ).toHaveAttribute("href", `https://huggingface.com/org/model/tree/${upstreamRevision}`);
    expect(section.querySelectorAll(".copy-button")).toHaveLength(0);
  });

  it("shows Resume in place of Pause for a paused archive, alongside all four basic actions", async () => {
    renderModelDetails({
      ...detail,
      state: "complete",
      partial: false,
      job: {
        repo_id: "org/model",
        dir_name: "org--model",
        status: "paused",
        running: false,
        files_done: 0,
        files_total: 1,
        bytes_done: 0,
        bytes_total: 1024,
        current_file_bytes: 0,
        current_file_total: 1024,
        requested_revision: "main",
        revision,
        is_update: true,
        override_schedule: false,
        selected_files: ["model.gguf"],
        error: null,
      },
    });

    await screen.findByRole("heading", { level: 2, name: "model" });
    const actions = screen.getByRole("group", { name: t.library.table.actions });
    expect(
      Array.from(actions.querySelectorAll<HTMLElement>(":scope > .icon-button")).map(
        (control) => control.getAttribute("aria-label") ?? "",
      ),
    ).toEqual([
      t.job.continueAction,
      t.detail.viewHub,
      t.detail.upstream.checkOne,
      t.states.update,
      t.states.delete,
    ]);
    expect(within(actions).getByRole("button", { name: t.job.continueAction })).toBeEnabled();
    expect(within(actions).queryByRole("button", { name: t.library.actions.pause })).toBeNull();
    expect(within(actions).getByRole("button", { name: t.states.update })).toBeDisabled();
    expect(within(actions).getByRole("button", { name: t.states.delete })).toBeEnabled();
  });

  it("checks one model without a confirmation modal, then refetches detail and list", async () => {
    let checked = false;
    const requests = mockApi({
      "GET /api/models/org--model": () =>
        jsonResponse(checked ? { ...detail, update: updateRecord } : detail),
      "POST /api/updates/check": () => {
        checked = true;
        return jsonResponse({ running: false, done: 1, total: 1, failures: 0 }, 202);
      },
    });

    renderModelDetails();
    await screen.findByRole("heading", { level: 3, name: t.detail.upstream.title });
    fireEvent.click(screen.getByRole("button", { name: t.detail.upstream.checkOne }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    expect(await screen.findByText(t.states.shortRevision(upstreamRevision))).toBeInTheDocument();
    await waitFor(() => {
      expect(changed).toHaveBeenCalledTimes(1);
    });
    expect(requests.map((request) => request.method)).toEqual(["GET", "POST", "GET"]);
    expect(requests.find((request) => request.method === "POST")?.body).toEqual({
      dir_names: ["org--model"],
    });
  });

  it("says a repository is gone, and only for that status", async () => {
    mockApi({
      "GET /api/models/org--model": () =>
        jsonResponse({ ...detail, update: { ...updateRecord, status: "gone" } }),
    });

    renderModelDetails();
    expect(
      await screen.findByText(t.detail.upstream.gone(updateRecord.requested_revision)),
    ).toBeInTheDocument();
    expect(
      screen.queryByText(t.detail.upstream.rateLimited(formatDateTime(checkedAt))),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText(t.detail.upstream.unreachable(formatDateTime(checkedAt))),
    ).not.toBeInTheDocument();
  });

  it("says the Hub limited the request, and only for that status", async () => {
    mockApi({
      "GET /api/models/org--model": () =>
        jsonResponse({ ...detail, update: { ...updateRecord, status: "rate_limited" } }),
    });

    renderModelDetails();
    expect(
      await screen.findByText(t.detail.upstream.rateLimited(formatDateTime(checkedAt))),
    ).toBeInTheDocument();
    expect(
      screen.queryByText(t.detail.upstream.gone(updateRecord.requested_revision)),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText(t.detail.upstream.unreachable(formatDateTime(checkedAt))),
    ).not.toBeInTheDocument();
  });

  it("says the Hub was unreachable, and only for that status", async () => {
    mockApi({
      "GET /api/models/org--model": () =>
        jsonResponse({ ...detail, update: { ...updateRecord, status: "unreachable" } }),
    });

    renderModelDetails();
    expect(
      await screen.findByText(t.detail.upstream.unreachable(formatDateTime(checkedAt))),
    ).toBeInTheDocument();
    expect(
      screen.queryByText(t.detail.upstream.gone(updateRecord.requested_revision)),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText(t.detail.upstream.rateLimited(formatDateTime(checkedAt))),
    ).not.toBeInTheDocument();
  });

  it("keeps the keyboard path on named links and icon actions without copy buttons", async () => {
    mockApi({
      "GET /api/models/org--model": () => jsonResponse(detail),
    });

    renderModelDetails();
    await screen.findByRole("heading", { level: 3, name: t.detail.localTitle });

    const controls = [
      screen.getByRole("link", { name: t.detail.viewHub }),
      screen.getByRole("button", { name: t.detail.upstream.checkOne }),
      screen.getByRole("button", { name: t.detail.edit.edit(t.detail.parameters) }),
      screen.getByRole("button", { name: t.detail.edit.edit(t.detail.format) }),
      screen.getByRole("button", { name: t.detail.edit.edit(t.detail.quantization) }),
      screen.getByRole("button", { name: t.detail.edit.edit(t.detail.license) }),
      screen.getByRole("button", { name: t.detail.edit.edit(t.detail.tags) }),
      screen.getByRole("button", { name: t.detail.showFiles }),
    ];

    for (const control of controls) {
      control.focus();
      expect(document.activeElement).toBe(control);
      expect(control).toHaveClass("icon-button");
      expect(control.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
    }
    expect(document.querySelectorAll(".copy-button")).toHaveLength(0);
  });

  it("shows the job block when a job exists", async () => {
    const sources = stubEventSource();
    resetJobStore();
    resumeJob("org/model");
    mockApi({
      "GET /api/models/org--model": () =>
        jsonResponse({
          ...detail,
          state: "in_progress",
          files: null,
          job: {
            repo_id: "org/model",
            dir_name: "org--model",
            status: "in_progress",
            running: true,
            files_done: 0,
            files_total: 1,
            bytes_done: 0,
            bytes_total: 1024,
            current_file: "model.gguf",
            current_file_bytes: 0,
            current_file_total: 1024,
            files: [
              {
                path: "model.gguf",
                expected_size: 1024,
                status: "pending",
                in_flight: false,
                received: 0,
              },
            ],
          },
        }),
    });

    renderModelDetails();
    await screen.findByRole("heading", { level: 3, name: t.detail.localTitle });
    sources[0].emitJob({
      repo_id: "org/model",
      dir_name: "org--model",
      status: "in_progress",
      running: true,
      files_done: 0,
      files_total: 1,
      bytes_done: 512,
      bytes_total: 1024,
      current_file: "model.gguf",
      current_file_bytes: 512,
      current_file_total: 1024,
      files: [
        {
          path: "model.gguf",
          expected_size: 1024,
          status: "downloaded",
          in_flight: false,
          received: 1024,
        },
      ],
    });

    // One line for the whole archive: the files are counted in the list below.
    expect(
      await screen.findAllByText(
        (_, element) =>
          element?.tagName === "P" &&
          element.textContent?.includes(formatBytes(512)) === true &&
          element.textContent?.includes(formatBytes(1024)) === true,
      ),
    ).toHaveLength(1);
    // A file that has arrived and is being hashed says so, not "downloaded".
    expect(screen.getByText("model.gguf").closest("li")).toHaveTextContent(
      t.job.fileStatus("downloaded"),
    );
  });

  it("shows the envelope message and a retry when the model cannot be read", async () => {
    let missing = true;
    const requests = mockApi({
      "GET /api/models/org--model": () =>
        missing ? errorResponse(404, "server-missing") : jsonResponse(detail),
    });

    renderModelDetails();
    expect(await screen.findByText(t.errors.byCode.not_found)).toBeInTheDocument();
    fireEvent.click(screen.getByText(t.errors.details));
    expect(screen.getByText("server-missing")).toBeInTheDocument();
    missing = false;
    fireEvent.click(screen.getByRole("button", { name: t.states.retry }));
    expect(
      await screen.findByRole("heading", { level: 3, name: t.detail.localTitle }),
    ).toBeInTheDocument();
    expect(requests).toHaveLength(2);
  });

  it("shows an unknown value with an edit control named for its field", async () => {
    mockApi({
      "GET /api/models/org--model": () =>
        jsonResponse({
          ...detail,
          format: [],
          license: null,
          parameter_count: null,
          tags: [],
        }),
    });

    renderModelDetails();
    await screen.findByRole("heading", { level: 3, name: t.detail.infoTitle });

    expect(screen.getAllByText(t.states.unknown).length).toBeGreaterThan(0);
    expect(
      screen.getByRole("button", { name: t.detail.edit.edit(t.detail.format) }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: t.detail.edit.edit(t.detail.license) }),
    ).toBeInTheDocument();
  });

  it("opens one edit form at a time, in place of that field's value", async () => {
    mockApi({
      "GET /api/models/org--model": () => jsonResponse(detail),
    });

    renderModelDetails();
    await screen.findByRole("heading", { level: 3, name: t.detail.infoTitle });
    fireEvent.click(screen.getByRole("button", { name: t.detail.edit.edit(t.detail.format) }));

    expect(screen.getByLabelText(t.detail.format)).toHaveValue("gguf");
    expect(screen.queryByLabelText(t.detail.license)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: t.detail.edit.edit(t.detail.license) }));

    expect(screen.getByLabelText(t.detail.license)).toHaveValue("apache-2.0");
    expect(screen.queryByLabelText(t.detail.format)).not.toBeInTheDocument();
  });

  it("cancels the edit form without calling the API or the callbacks", async () => {
    const requests = mockApi({
      "GET /api/models/org--model": () => jsonResponse(detail),
    });

    renderModelDetails();
    await screen.findByRole("heading", { level: 3, name: t.detail.infoTitle });
    fireEvent.click(screen.getByRole("button", { name: t.detail.edit.edit(t.detail.format) }));
    fireEvent.keyDown(formFor(t.detail.format), { key: "Escape" });

    expect(screen.queryByLabelText(t.detail.format)).not.toBeInTheDocument();
    expect(requests).toHaveLength(1);
    expect(changed).not.toHaveBeenCalled();
  });

  it("saves one field with the whole edits object, then refreshes detail and list", async () => {
    let saved = false;
    const requests = mockApi({
      "GET /api/models/org--model": () =>
        jsonResponse(saved ? { ...detail, license: "mit", ...savedEdits } : detail),
      "PUT /api/models/org--model/edits": () => {
        saved = true;
        return jsonResponse(savedEdits);
      },
    });

    renderModelDetails({ ...detail, edits: { format: ["gguf"] }, edited_fields: ["format"] });
    await screen.findByRole("heading", { level: 3, name: t.detail.infoTitle });
    fireEvent.click(screen.getByRole("button", { name: t.detail.edit.edit(t.detail.license) }));
    fireEvent.change(screen.getByLabelText(t.detail.license), { target: { value: "mit" } });
    fireEvent.submit(formFor(t.detail.license));

    await waitFor(() => {
      expect(changed).toHaveBeenCalledTimes(1);
    });
    expect(requests.filter((request) => request.method === "PUT")).toEqual([
      {
        method: "PUT",
        url: new URL("/api/models/org--model/edits", "http://localhost/"),
        body: { format: ["gguf"], license: "mit" },
      },
    ]);
    expect(
      requests.filter((request) => request.url.pathname === "/api/models/org--model"),
    ).toHaveLength(1);
    expect(detailLoaded).toHaveBeenLastCalledWith(
      expect.objectContaining({ dir_name: "org--model", license: "mit" }),
    );
    expect(screen.queryByLabelText(t.detail.license)).not.toBeInTheDocument();
  });

  it("trims, drops blanks and removes duplicates from comma-separated values", async () => {
    const requests = mockApi({
      "GET /api/models/org--model": () => jsonResponse(detail),
      "PUT /api/models/org--model/edits": () => jsonResponse(savedEdits),
    });

    renderModelDetails({ ...detail, edits: { license: "mit" }, edited_fields: ["license"] });
    await screen.findByRole("heading", { level: 3, name: t.detail.infoTitle });
    fireEvent.click(screen.getByRole("button", { name: t.detail.edit.edit(t.detail.format) }));
    fireEvent.change(screen.getByLabelText(t.detail.format), {
      target: { value: "a, b ,a" },
    });
    fireEvent.submit(formFor(t.detail.format));

    await waitFor(() => {
      expect(requests.find((request) => request.method === "PUT")).toBeDefined();
    });
    expect(requests.find((request) => request.method === "PUT")?.body).toEqual({
      license: "mit",
      format: ["a", "b"],
    });
  });

  it("converts parameter count from billions", async () => {
    const requests = mockApi({
      "GET /api/models/org--model": () => jsonResponse(detail),
      "PUT /api/models/org--model/edits": () => jsonResponse(savedEdits),
    });

    renderModelDetails();
    await screen.findByRole("heading", { level: 3, name: t.detail.infoTitle });
    fireEvent.click(screen.getByRole("button", { name: t.detail.edit.edit(t.detail.parameters) }));
    fireEvent.change(screen.getByLabelText(t.detail.parameters), {
      target: { value: "7.8" },
    });
    fireEvent.submit(formFor(t.detail.parameters));

    await waitFor(() => {
      expect(requests.find((request) => request.method === "PUT")).toBeDefined();
    });
    expect(requests.find((request) => request.method === "PUT")?.body).toEqual({
      parameter_count: 7_800_000_000,
    });
  });

  it("sends a whole parameter count for billions that do not divide cleanly", async () => {
    const requests = mockApi({
      "GET /api/models/org--model": () => jsonResponse(detail),
    });

    renderModelDetails();
    await screen.findByRole("heading", { level: 3, name: t.detail.infoTitle });
    fireEvent.click(screen.getByRole("button", { name: t.detail.edit.edit(t.detail.parameters) }));
    fireEvent.change(screen.getByLabelText(t.detail.parameters), {
      target: { value: "4.1" },
    });
    fireEvent.submit(formFor(t.detail.parameters));

    await waitFor(() => {
      expect(requests.find((request) => request.method === "PUT")).toBeDefined();
    });
    expect(requests.find((request) => request.method === "PUT")?.body).toEqual({
      parameter_count: 4_100_000_000,
    });
  });

  it("refuses a non-positive parameter count before any request is made", async () => {
    const requests = mockApi({
      "GET /api/models/org--model": () => jsonResponse(detail),
    });

    renderModelDetails();
    await screen.findByRole("heading", { level: 3, name: t.detail.infoTitle });
    fireEvent.click(screen.getByRole("button", { name: t.detail.edit.edit(t.detail.parameters) }));
    fireEvent.change(screen.getByLabelText(t.detail.parameters), {
      target: { value: "abc" },
    });
    fireEvent.submit(formFor(t.detail.parameters));

    expect(screen.getByText(t.detail.edit.invalidNumber)).toBeInTheDocument();
    expect(formFor(t.detail.parameters)).toBeInTheDocument();
    expect(requests).toHaveLength(1);
  });

  it("marks an edited value and offers a reset to the detected value", async () => {
    mockApi({
      "GET /api/models/org--model": () =>
        jsonResponse({
          ...detail,
          edited_fields: ["license"],
          edits: { license: "mit" },
          license: "mit",
        }),
    });

    renderModelDetails();
    await screen.findByRole("heading", { level: 3, name: t.detail.infoTitle });

    expect(screen.getByText(t.detail.edit.edited)).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: t.detail.edit.reset(t.detail.license) }),
    ).toBeInTheDocument();
  });

  it("resets the only edited field by deleting the edits file", async () => {
    const requests = mockApi({
      "GET /api/models/org--model": () => jsonResponse(detail),
      "DELETE /api/models/org--model/edits": () => jsonResponse({ edited_fields: [], edits: {} }),
    });

    renderModelDetails({ ...detail, edited_fields: ["license"], edits: { license: "mit" } });
    await screen.findByRole("heading", { level: 3, name: t.detail.infoTitle });
    fireEvent.click(screen.getByRole("button", { name: t.detail.edit.reset(t.detail.license) }));

    await waitFor(() => {
      expect(changed).toHaveBeenCalledTimes(1);
    });
    expect(requests.filter((request) => request.method === "DELETE")).toHaveLength(1);
    expect(
      requests.filter((request) => request.url.pathname === "/api/models/org--model"),
    ).toHaveLength(1);
  });

  it("resets one of two fields and leaves the other edit untouched", async () => {
    const requests = mockApi({
      "GET /api/models/org--model": () => jsonResponse(detail),
      "PUT /api/models/org--model/edits": () => jsonResponse(savedEdits),
    });

    renderModelDetails({
      ...detail,
      edited_fields: ["format", "license"],
      edits: { format: ["edited-gguf"], license: "mit" },
    });
    await screen.findByRole("heading", { level: 3, name: t.detail.infoTitle });
    fireEvent.click(screen.getByRole("button", { name: t.detail.edit.reset(t.detail.format) }));

    await waitFor(() => {
      expect(requests.find((request) => request.method === "PUT")).toBeDefined();
    });
    expect(requests.find((request) => request.method === "PUT")?.body).toEqual({
      format: null,
      license: "mit",
    });
  });

  it("deletes the edits file when emptying the only edited field", async () => {
    const requests = mockApi({
      "GET /api/models/org--model": () => jsonResponse(detail),
      "DELETE /api/models/org--model/edits": () => jsonResponse({ edited_fields: [], edits: {} }),
    });

    renderModelDetails({ ...detail, edited_fields: ["license"], edits: { license: "mit" } });
    await screen.findByRole("heading", { level: 3, name: t.detail.infoTitle });
    fireEvent.click(screen.getByRole("button", { name: t.detail.edit.edit(t.detail.license) }));
    fireEvent.change(screen.getByLabelText(t.detail.license), { target: { value: "" } });
    fireEvent.submit(formFor(t.detail.license));

    await waitFor(() => {
      expect(requests.filter((request) => request.method === "DELETE")).toHaveLength(1);
    });
  });

  it("shows the error code and keeps the form open when saving fails", async () => {
    const requests = mockApi({
      "GET /api/models/org--model": () => jsonResponse(detail),
      "PUT /api/models/org--model/edits": () => errorResponse(500, "server-edit-failed", true),
    });

    renderModelDetails();
    await screen.findByRole("heading", { level: 3, name: t.detail.infoTitle });
    fireEvent.click(screen.getByRole("button", { name: t.detail.edit.edit(t.detail.license) }));
    fireEvent.submit(formFor(t.detail.license));

    expect(await screen.findByText(t.errors.byCode.internal_server_error)).toBeInTheDocument();
    fireEvent.click(screen.getByText(t.errors.details));
    expect(screen.getByText("server-edit-failed")).toBeInTheDocument();
    expect(formFor(t.detail.license)).toBeInTheDocument();
    expect(changed).not.toHaveBeenCalled();
    expect(requests).toHaveLength(2);
  });

  it("handles a validation error from the backend", async () => {
    const requests = mockApi({
      "GET /api/models/org--model": () => jsonResponse(detail),
      "PUT /api/models/org--model/edits": () => errorResponse(422, "server-invalid"),
    });

    renderModelDetails();
    await screen.findByRole("heading", { level: 3, name: t.detail.infoTitle });
    fireEvent.click(screen.getByRole("button", { name: t.detail.edit.edit(t.detail.license) }));
    fireEvent.submit(formFor(t.detail.license));

    expect(await screen.findByText(t.errors.byCode.unprocessable_entity)).toBeInTheDocument();
    expect(formFor(t.detail.license)).toBeInTheDocument();
    expect(changed).not.toHaveBeenCalled();
    expect(requests).toHaveLength(2);
  });

  it("says the model is no longer archived when an edit answers 404", async () => {
    const requests = mockApi({
      "GET /api/models/org--model": () => jsonResponse(detail),
      "PUT /api/models/org--model/edits": () => errorResponse(404, "server-model-gone"),
    });

    renderModelDetails();
    await screen.findByRole("heading", { level: 3, name: t.detail.infoTitle });
    fireEvent.click(screen.getByRole("button", { name: t.detail.edit.edit(t.detail.license) }));
    fireEvent.submit(formFor(t.detail.license));

    expect(
      await screen.findByText(`${t.errors.byCode.not_found} ${t.detail.edit.notArchived}`),
    ).toBeInTheDocument();
    expect(formFor(t.detail.license)).toBeInTheDocument();
    expect(changed).not.toHaveBeenCalled();
    expect(requests).toHaveLength(2);
  });

  it("renders a cached model without asking for it again", () => {
    const requests = mockApi({});
    renderModelDetails(detail);

    expect(
      screen.getByRole("heading", { level: 3, name: t.detail.localTitle }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(requests).toHaveLength(0);
  });
});

describe("The update check of an unfinished archive", () => {
  afterEach(() => {
    resetJobStore();
  });

  it("is refused while the archive is incomplete, and the reason is shown", async () => {
    const stoppedJob = {
      repo_id: "org/model",
      dir_name: "org--model",
      status: "paused" as const,
      running: false,
      files_done: 0,
      files_total: 0,
      bytes_done: 0,
      bytes_total: 0,
      current_file_bytes: 0,
      current_file_total: 0,
      is_update: false,
      override_schedule: false,
      error: null,
    };
    renderModelDetails({
      ...detail,
      state: "incomplete",
      partial: false,
      update: null,
      job: stoppedJob,
    });

    await screen.findByRole("heading", { level: 3, name: t.detail.upstream.title });
    const check = screen.getByRole("button", { name: t.detail.upstream.checkOne });
    expect(check).toBeDisabled();
    expect(check).toHaveAttribute("title", t.states.checkUnavailable);
    expect(screen.getByText(t.states.checkUnavailable)).toBeInTheDocument();
  });

  it("is offered for a complete archive and for a partial one", async () => {
    const view = renderModelDetails({ ...detail, partial: false });
    expect(
      await screen.findByRole("heading", { level: 3, name: t.detail.upstream.title }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: t.detail.upstream.checkOne })).toBeEnabled();

    view.unmount();
    renderModelDetails({ ...detail, partial: true });
    expect(
      await screen.findByRole("heading", { level: 3, name: t.detail.upstream.title }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: t.detail.upstream.checkOne })).toBeEnabled();
  });

  it("is refused while a job runs", async () => {
    resetJobStore();
    stubEventSource();
    resumeJob("org/model");
    renderModelDetails({ ...detail, state: "in_progress", partial: null });

    await screen.findByRole("heading", { level: 3, name: t.detail.upstream.title });
    expect(screen.getByRole("button", { name: t.detail.upstream.checkOne })).toBeDisabled();
  });
});
