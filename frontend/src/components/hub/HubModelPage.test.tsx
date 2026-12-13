import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { PrepareResponse } from "../../api/endpoints";
import { formatBytes, formatDate, formatInteger, formatRelativeTime, t } from "../../i18n";
import { resetJobStore } from "../../jobs/store";
import type { JobEventSource, JobEventSourceFactory } from "../../jobs/store";
import { routeUrl } from "../../navigation";
import {
  FakeEventSource,
  errorResponse,
  jsonResponse,
  mockApi,
  mockFetch,
} from "../../testSupport";
import { HubModelPage } from "./HubModelPage";

const revision = "1234567890abcdef1234567890abcdef12345678";
const createdAt = "2024-01-25T10:00:00Z";
const lastModified = "2024-09-25T17:00:57Z";
const navigate = vi.fn();
const back = vi.fn();

const prepared: PrepareResponse = {
  repo_id: "org/model",
  requested_revision: "main",
  revision,
  files: [
    { path: "model-q4.gguf", size: 512 },
    { path: "model-q8.gguf", size: 1024 },
  ],
  gated: false,
  already_archived: false,
  archived_revision: null,
  free_space: 2048,
  author: "org",
  created_at: createdAt,
  last_modified: lastModified,
  downloads: 12300,
  likes: 450,
  pipeline_tag: "text-generation",
  library_name: "transformers",
  tags: ["transformers", "safetensors", "text-generation", "llama"],
  safetensors: { total: 8030211248, parameters: {} },
  card: {
    license: ["apache-2.0"],
    languages: ["en", "fr"],
    datasets: ["org/dataset"],
    base_model: ["org/base"],
  },
};

const jobFactory: JobEventSourceFactory = (url) =>
  new FakeEventSource(url) as unknown as JobEventSource;

beforeEach(() => {
  FakeEventSource.instances = [];
  resetJobStore(jobFactory);
  navigate.mockClear();
  back.mockClear();
});

afterEach(() => {
  resetJobStore();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function renderPage() {
  return render(<HubModelPage repoId="org/model" onBack={back} onNavigate={navigate} />);
}

function mockPrepare(overrides: Partial<PrepareResponse> = {}) {
  return mockApi({
    "POST /api/models/prepare": () => jsonResponse({ ...prepared, ...overrides }),
  });
}

describe("the Hub model page", () => {
  it("says what it is doing while the model loads", async () => {
    mockFetch(() => new Promise<Response>(() => {}));

    renderPage();

    expect(await screen.findByRole("status")).toHaveTextContent(t.hub.loading);
  });

  it("shows the header, facts, tags, card and revision from Prepare", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    mockPrepare();

    renderPage();

    expect(await screen.findByRole("heading", { name: "org/model" })).toBeInTheDocument();
    expect(screen.getByText(t.hub.byAuthor("org"))).toBeInTheDocument();
    const hubLink = screen.getByRole("link", { name: t.hub.openOnHub });
    const navBlock = screen.getByRole("button", { name: t.hub.back }).closest(".model-detail-nav");
    const actionBlock = screen
      .getByRole("button", { name: t.hub.startArchive })
      .closest(".hub-model-actions");
    expect(navBlock).not.toBeNull();
    expect(actionBlock).not.toBeNull();
    expect(within(navBlock as HTMLElement).getByRole("heading", { name: "org/model" }));
    expect(
      within(actionBlock as HTMLElement).queryByRole("button", { name: t.hub.back }),
    ).toBeNull();
    expect(within(actionBlock as HTMLElement).getByRole("link", { name: t.hub.openOnHub }));
    expect(hubLink).toHaveAttribute("href", `https://huggingface.co/org/model/tree/${revision}`);
    expect(hubLink).toHaveAttribute("target", "_blank");
    expect(hubLink).toHaveAttribute("rel", "noreferrer noopener");

    const downloads = screen.getByText(formatInteger(12300, "compact")).closest(".hub-fact");
    expect(downloads).toHaveAccessibleName(t.hub.downloadsLabel(12300));
    const likes = screen.getByText(formatInteger(450, "compact")).closest(".hub-fact");
    expect(likes).toHaveAccessibleName(t.hub.likesLabel(450));
    const parameterCount = formatInteger(8030211248, "compact");
    const parameters = screen
      .getAllByText(parameterCount)
      .find((element) => element.closest(".hub-fact") !== null);
    expect(parameters?.closest(".hub-fact")).toHaveAccessibleName(t.hub.parameters(parameterCount));
    const created = screen.getByText(formatDate(createdAt)).closest(".hub-fact");
    expect(created).toHaveAccessibleName(t.hub.created(formatDate(createdAt)));
    const updated = screen.getByText(formatRelativeTime(lastModified)).closest(".hub-fact");
    expect(updated).toHaveAccessibleName(t.hub.updated(formatDate(lastModified)));
    expect(updated).toHaveAttribute("title", formatDate(lastModified));

    expect(screen.getByText("text-generation")).toHaveClass("hub-tag--task");
    expect(screen.getByText("transformers")).toHaveClass("hub-tag--library");
    expect(screen.getByText("safetensors")).toHaveClass("hub-tag--neutral");
    expect(screen.getByText("llama")).toHaveClass("hub-tag--neutral");
    expect(screen.getAllByText("transformers")).toHaveLength(1);

    expect(screen.getByText(t.hub.cardLicense)).toBeInTheDocument();
    expect(screen.getByText("apache-2.0")).toBeInTheDocument();
    expect(screen.getByText(t.hub.cardLanguages)).toBeInTheDocument();
    expect(screen.getByText("en, fr")).toBeInTheDocument();
    expect(screen.getByText(t.hub.cardDatasets)).toBeInTheDocument();
    expect(screen.getByText("org/dataset")).toBeInTheDocument();
    expect(screen.getByText(t.hub.cardBaseModel)).toBeInTheDocument();
    expect(screen.getByText("org/base")).toBeInTheDocument();

    expect(screen.getByText(t.states.shortRevision(revision))).toBeInTheDocument();
    expect(screen.queryByText(revision)).not.toBeInTheDocument();
    expect(screen.getByText(t.hub.requestedRevision("main"))).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: t.states.copy(t.hub.copyRevision) }));
    expect(writeText).toHaveBeenCalledWith(revision);
  });

  it("omits an empty card group and the whole card when every group is empty", async () => {
    mockPrepare({
      card: { license: ["apache-2.0"], languages: [], datasets: [], base_model: [] },
    });
    const first = renderPage();

    expect(await screen.findByRole("heading", { name: t.hub.cardTitle })).toBeInTheDocument();
    expect(screen.getByText(t.hub.cardLicense)).toBeInTheDocument();
    expect(screen.queryByText(t.hub.cardLanguages)).not.toBeInTheDocument();
    expect(screen.queryByText(t.hub.cardDatasets)).not.toBeInTheDocument();
    expect(screen.queryByText(t.hub.cardBaseModel)).not.toBeInTheDocument();
    first.unmount();

    mockPrepare({ card: {} });
    renderPage();

    expect(await screen.findByRole("heading", { name: "org/model" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: t.hub.cardTitle })).not.toBeInTheDocument();
  });

  it("selects every file by default and shows the space it needs", async () => {
    mockPrepare();

    renderPage();

    const disclosure = await screen.findByRole("button", {
      name: t.hub.filesDisclosure(2, 2),
    });
    expect(disclosure).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("checkbox", { name: /model-q4\.gguf/ })).not.toBeInTheDocument();
    fireEvent.click(disclosure);
    const checkboxes = screen.getAllByRole("checkbox");
    expect(checkboxes).toHaveLength(2);
    expect(screen.queryByRole("button", { name: t.states.copy(t.hub.copyFile) })).toBeNull();
    for (const checkbox of checkboxes) {
      expect(checkbox).toBeChecked();
    }
    expect(
      screen.getByText(t.hub.neededSpace(formatBytes(1536), formatBytes(2048))),
    ).toBeInTheDocument();
    const neededSpace = screen.getByText(t.hub.neededSpace(formatBytes(1536), formatBytes(2048)));
    const fileDisclosure = disclosure.closest(".file-disclosure");
    expect(
      (neededSpace as Node).compareDocumentPosition(fileDisclosure as Node) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: t.hub.selectNone }));
    const start = screen.getByRole("button", { name: t.hub.startArchive });
    expect(start).toBeDisabled();
    expect(start).toHaveAttribute("title", t.hub.noFilesSelected);
  });

  it("warns and disables Start when the selection does not fit", async () => {
    mockPrepare({ free_space: 512 });

    renderPage();

    expect(await screen.findByText(t.hub.doesNotFit)).toBeInTheDocument();
    const start = screen.getByRole("button", { name: t.hub.startArchive });
    expect(start).toBeDisabled();
    expect(start).toHaveAttribute("title", t.hub.doesNotFit);
    expect(screen.getAllByRole("button", { name: t.hub.back })).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: t.hub.startArchive })).toHaveLength(1);
  });

  it("keeps Start busy while the job request is running", async () => {
    let resolveStart!: (response: Response) => void;
    const startRequest = new Promise<Response>((resolve) => {
      resolveStart = resolve;
    });
    mockFetch(async (input: RequestInfo | URL) => {
      const raw = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      const url = new URL(raw, "http://localhost/");
      if (url.pathname === "/api/models/prepare") {
        return jsonResponse(prepared);
      }
      return startRequest;
    });

    renderPage();
    await screen.findByRole("button", { name: t.hub.filesDisclosure(2, 2) });
    const start = screen.getByRole("button", { name: t.hub.startArchive });
    fireEvent.click(start);

    expect(start).toBeDisabled();
    expect(start).toHaveAttribute("aria-busy", "true");
    expect(start).toHaveAttribute("title", t.hub.startingArchive);

    resolveStart(
      jsonResponse({ repo_id: "org/model", dir_name: "org--model", status: "in_progress" }, 202),
    );
    await waitFor(() => {
      expect(navigate).toHaveBeenCalledWith({ name: "progress", repoId: "org/model" });
    });
  });

  it("shows the gated notice before anything is downloaded", async () => {
    mockPrepare({ gated: true });

    renderPage();

    // The sentence, with the link to where access is asked for (owner, 2026-12-11).
    // One sentence, with the link in the middle of it.
    const sentence = t.hub.gatedNoticeBefore + t.hub.gatedNoticeLink + t.hub.gatedNoticeAfter;
    expect(
      await screen.findByText(
        (_, element) => element?.tagName === "P" && element.textContent === sentence,
      ),
    ).toBeInTheDocument();
    const request = screen.getByRole("link", { name: t.hub.gatedNoticeLink });
    expect(request.getAttribute("href")).toMatch(/^https:\/\/huggingface\.com\/org\/model\/tree\//);
    expect(request).toHaveAttribute("target", "_blank");
    expect(request).toHaveAttribute("rel", expect.stringContaining("noreferrer"));
    expect(screen.getByText(t.hub.gatedBadge)).toHaveClass("badge--warning");
    const headerRow = screen.getByText(t.hub.gatedBadge).closest(".hub-model-header");
    expect(headerRow).not.toBeNull();
    expect(headerRow).toContainElement(screen.getByRole("heading", { name: "org/model" }));
    expect(within(headerRow as HTMLElement).getByRole("button", { name: t.hub.back }));
    expect(within(headerRow as HTMLElement).getByRole("link", { name: t.hub.openOnHub }));
  });

  it("keeps the file list in a closed disclosure that preserves the selection", async () => {
    mockPrepare();

    renderPage();

    const disclosure = await screen.findByRole("button", {
      name: t.hub.filesDisclosure(2, 2),
    });
    expect(disclosure).toHaveAttribute("aria-expanded", "false");
    const regionId = disclosure.getAttribute("aria-controls");
    expect(regionId).not.toBeNull();
    expect(document.getElementById(regionId ?? "")).toBeNull();
    expect(document.querySelector(".file-picker")).toBeNull();
    expect(screen.queryByRole("checkbox", { name: /model-q4\.gguf/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t.hub.selectAll })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t.hub.selectNone })).not.toBeInTheDocument();

    fireEvent.click(disclosure);
    expect(disclosure).toHaveAttribute("aria-expanded", "true");
    const region = document.getElementById(regionId ?? "");
    expect(region).not.toBeNull();
    expect(region).toContainElement(screen.getByRole("checkbox", { name: /model-q4\.gguf/ }));
    expect(screen.getByRole("button", { name: t.hub.selectAll })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: t.hub.selectNone })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("checkbox", { name: /model-q8\.gguf/ }));
    expect(disclosure).toHaveAccessibleName(t.hub.filesDisclosure(1, 2));

    fireEvent.click(disclosure);
    expect(disclosure).toHaveAttribute("aria-expanded", "false");
    expect(document.getElementById(regionId ?? "")).toBeNull();
    expect(screen.queryByRole("checkbox", { name: /model-q8\.gguf/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t.hub.selectAll })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t.hub.selectNone })).not.toBeInTheDocument();
    expect(disclosure).toHaveAccessibleName(t.hub.filesDisclosure(1, 2));

    fireEvent.click(disclosure);
    expect(screen.getByRole("checkbox", { name: /model-q4\.gguf/ })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: /model-q8\.gguf/ })).not.toBeChecked();
  });

  it("lists a file's name, its size and the hash the Hub states, when it states one", async () => {
    const stated = "e5486a0800a79d1d3031517082e7f6d6852a0f449bcbc5c3ea7b897b0046976f";
    mockPrepare({
      files: [
        { path: "model-q4.gguf", size: 512, sha256: stated },
        // A plain Git blob: the Hub states no hash for it.
        { path: "README.md", size: 32, sha256: null },
      ],
    });

    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: t.hub.filesDisclosure(2, 2) }));

    const [lfs, blob] = screen.getAllByRole("checkbox");
    const lfsRow = lfs.closest("label");
    const blobRow = blob.closest("label");
    if (lfsRow === null || blobRow === null) {
      throw new Error("Each file must sit in its own label");
    }
    // The name, whole on hover, and the size beside or under it.
    expect(within(lfsRow).getByText("model-q4.gguf")).toHaveClass("file-picker-name");
    expect(within(lfsRow).getByText("model-q4.gguf")).toHaveAttribute("title", "model-q4.gguf");
    expect(within(lfsRow).getByText(formatBytes(512))).toHaveClass("file-picker-size");
    // The shortened hash, with the whole one on hover; never written out.
    const short = within(lfsRow).getByText(t.states.shortRevision(stated));
    expect(short).toHaveAttribute("title", stated);
    expect(within(lfsRow).queryByText(stated)).not.toBeInTheDocument();
    // Size and hash share one line beneath the name.
    expect(short.closest(".file-picker-meta")).toBe(
      within(lfsRow).getByText(formatBytes(512)).closest(".file-picker-meta"),
    );
    // A file with no stated hash gets no placeholder.
    expect(within(blobRow).getByText(formatBytes(32))).toHaveClass("file-picker-size");
    expect(blobRow.querySelector(".file-picker-hash")).toBeNull();
  });

  it("links to the archived model's details", async () => {
    mockPrepare({ already_archived: true, archived_revision: revision });

    renderPage();

    expect(
      await screen.findByText(t.hub.alreadyArchived(t.states.shortRevision(revision))),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: t.hub.details })).toHaveAttribute(
      "href",
      routeUrl({ name: "detail", dirName: "org--model" }),
    );
  });

  it("starts the selection at the pinned revision and follows the job", async () => {
    const requests = mockApi({
      "POST /api/models/prepare": () => jsonResponse(prepared),
      "POST /api/models": () =>
        jsonResponse({ repo_id: "org/model", dir_name: "org--model", status: "in_progress" }, 202),
    });

    renderPage();
    const disclosure = await screen.findByRole("button", {
      name: t.hub.filesDisclosure(2, 2),
    });
    fireEvent.click(disclosure);
    fireEvent.click(screen.getByRole("checkbox", { name: /model-q8\.gguf/ }));
    const startButton = screen.getByRole("button", { name: t.hub.startArchive });
    expect(startButton).toBeEnabled();
    fireEvent.click(startButton);

    await waitFor(() => {
      expect(navigate).toHaveBeenCalledWith({ name: "progress", repoId: "org/model" });
    });
    expect(requests.at(-1)?.body).toEqual({
      repo_id: "org/model",
      revision,
      selected_files: ["model-q4.gguf"],
    });
    expect(FakeEventSource.instances.at(-1)?.url).toBe("/api/jobs/org%2Fmodel/events");
  });

  it("starts the default selection while the file list is closed", async () => {
    const requests = mockApi({
      "POST /api/models/prepare": () => jsonResponse(prepared),
      "POST /api/models": () =>
        jsonResponse({ repo_id: "org/model", dir_name: "org--model", status: "in_progress" }, 202),
    });

    renderPage();
    const disclosure = await screen.findByRole("button", {
      name: t.hub.filesDisclosure(2, 2),
    });
    expect(disclosure).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(screen.getByRole("button", { name: t.hub.startArchive }));

    await waitFor(() => {
      expect(navigate).toHaveBeenCalledWith({ name: "progress", repoId: "org/model" });
    });
    expect(requests.at(-1)?.body).toEqual({
      repo_id: "org/model",
      revision,
      selected_files: ["model-q4.gguf", "model-q8.gguf"],
    });
  });

  it("shows a failed start by its API code", async () => {
    mockApi({
      "POST /api/models/prepare": () => jsonResponse(prepared),
      "POST /api/models": () => errorResponse(403, "server-refused"),
    });

    renderPage();
    await screen.findByRole("button", { name: t.hub.filesDisclosure(2, 2) });
    fireEvent.click(screen.getByRole("button", { name: t.hub.startArchive }));

    expect(await screen.findByText(t.errors.byCode.forbidden)).toBeInTheDocument();
    const details = screen.getByText(t.errors.details).closest("details");
    expect(details).not.toHaveAttribute("open");
    fireEvent.click(screen.getByText(t.errors.details));
    expect(screen.getByText("server-refused")).toBeInTheDocument();
    expect(navigate).not.toHaveBeenCalled();
  });

  it("retries a failed prepare", async () => {
    let fail = true;
    const requests = mockApi({
      "POST /api/models/prepare": () =>
        fail ? errorResponse(403, "server-gated") : jsonResponse(prepared),
    });

    renderPage();
    expect(await screen.findByText(t.errors.byCode.forbidden)).toBeInTheDocument();
    expect(
      requests.filter((request) => request.url.pathname === "/api/models/prepare"),
    ).toHaveLength(1);

    fail = false;
    fireEvent.click(screen.getByRole("button", { name: t.states.retry }));
    expect(await screen.findByRole("heading", { name: "org/model" })).toBeInTheDocument();
    expect(
      requests.filter((request) => request.url.pathname === "/api/models/prepare"),
    ).toHaveLength(2);
  });
});
