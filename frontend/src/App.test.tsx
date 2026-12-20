import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ModelDetail } from "./api/endpoints";
import type { ModelCard } from "./api/endpoints";
import { App } from "./App";
import { resetBackendHealthStore } from "./backendHealth";
import { t } from "./i18n";
import { resetJobStore } from "./jobs/store";
import type { JobEventSource, JobEventSourceFactory } from "./jobs/store";
import {
  FakeEventSource,
  jsonResponse,
  mockApi,
  mockFetch,
  resetWindowLocation,
  stubEventSource,
} from "./testSupport";

/** Keep requests other than the library quiet while a test checks the shell. */
function mockPendingExceptLibrary() {
  return mockFetch(async (input: RequestInfo | URL) => {
    const raw = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    const url = new URL(raw, "http://localhost/");
    if (url.pathname === "/api/models") {
      return jsonResponse({ models: [], skipped: [], free_space: 1 });
    }
    return new Promise<Response>(() => {});
  });
}

const revision = "1234567890abcdef1234567890abcdef12345678";

/** No schedule: the download hours are disabled (D30). */
const downloadHours = {
  start: "00:00",
  end: "00:00",
  enabled: false,
  open: true,
  zone: { name: "UTC", known: true, now: "2026-06-08T14:00:00+00:00", utc_offset_minutes: 0 },
  next_change: null,
};

const jobFactory: JobEventSourceFactory = (url) =>
  new FakeEventSource(url) as unknown as JobEventSource;

const detail: ModelDetail = {
  archived_at: "2026-11-25T10:00:00Z",
  dir_name: "org--model",
  files: [],
  format: [],
  hub: { gated: false, tags: [], card: {} },
  job: null,
  license: null,
  parameter_count: null,
  partial: false,
  path: "/models/org--model",
  quantization: [],
  repo_id: "org/model",
  requested_revision: "main",
  revision,
  runtime: [],
  state: "complete",
  tags: [],
  tool: { version: "0.1.0", huggingface_hub: "2.4.0" },
  total_size: 0,
  upstream_files: [],
};

const libraryModels: ModelCard[] = [
  {
    archived_at: "2026-11-25T10:00:00Z",
    dir_name: "org--model",
    format: ["gguf"],
    license: "apache-2.0",
    parameter_count: 7_000_000_000,
    partial: true,
    quantization: ["q4_k_m"],
    repo_id: "org/model",
    requested_revision: "main",
    revision,
    runtime: ["llama.cpp"],
    state: "complete",
    tags: ["tag-one"],
    total_size: 2 * 1024 ** 3,
  },
  {
    archived_at: "2026-11-26T10:00:00Z",
    dir_name: "org--other",
    format: ["safetensors"],
    license: "mit",
    parameter_count: 1_000_000,
    partial: false,
    quantization: ["bf16"],
    repo_id: "org/other",
    requested_revision: "main",
    revision,
    runtime: ["transformers"],
    state: "complete",
    tags: ["other-tag"],
    total_size: 1024,
  },
];

const ROUTES = ["#/library", "#/models/org--model", "#/add", "#/settings", "#/jobs/org%2Fmodel"];

/** Every answer the shell can ask for on any route; a test overrides what it needs. */
function mockShell(models: ModelCard[] = []) {
  return mockApi({
    "GET /api/health": () => jsonResponse({ status: "ok", version: "9" }),
    "GET /api/download-hours": () => jsonResponse(downloadHours),
    "GET /api/models": () => jsonResponse({ models, skipped: [], free_space: 1 }),
    "GET /api/models/org--model": () => jsonResponse(detail),
    "GET /api/jobs/org/model": () =>
      jsonResponse({
        repo_id: "org/model",
        dir_name: "org--model",
        status: "in_progress",
        error: null,
        running: true,
        files_done: 0,
        files_total: 1,
        bytes_done: 0,
        bytes_total: 1024,
        current_file: "model.gguf",
        current_file_bytes: 0,
        current_file_total: 1024,
        files: [],
      }),
  });
}

/** One region of the main area, by the class name the stylesheet lays out. */
function pane(container: HTMLElement, name: "library"): HTMLElement {
  const element = container.querySelector<HTMLElement>(`.pane-${name}`);
  if (element === null) {
    throw new Error(`The shell has no .pane-${name} here`);
  }
  return element;
}

/** A viewport under 900px, but still wide enough for the table. */
function stubBelow900(): void {
  vi.stubGlobal(
    "matchMedia",
    vi.fn((query: string) => ({
      matches: query === "(max-width: 899px)",
      media: query,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
    })),
  );
}

afterEach(() => {
  resetJobStore();
  resetBackendHealthStore();
  resetWindowLocation();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

beforeEach(() => {
  FakeEventSource.instances = [];
  resetJobStore(jobFactory);
  stubEventSource();
  sessionStorage.clear();
  window.location.hash = "#/add";
});

describe("the header", () => {
  it("shows the application name and what it is", () => {
    mockPendingExceptLibrary();

    render(<App />);

    const logo = screen.getByRole("img", { name: t.shell.productName });
    expect(logo).toHaveAttribute("src", "/logo.png");
    expect(logo).toHaveAttribute("width", "96");
    expect(logo).toHaveAttribute("height", "99");
    expect(screen.getByRole("link", { name: t.shell.productName })).toBeInTheDocument();
  });

  it("announces a network-level library failure as one toast", async () => {
    window.location.hash = "#/library";
    mockApi({
      "GET /api/models": () => {
        throw new TypeError("network down");
      },
    });

    render(<App />);

    const title = await screen.findByText(t.backend.unreachableTitle);
    const toast = title.closest(".toast");
    expect(toast).not.toBeNull();
    expect(toast).toHaveAttribute("role", "status");
    expect(toast).toHaveAttribute("aria-live", "polite");
    expect(screen.getByText(t.backend.unreachableMessage)).toBeInTheDocument();
    expect(
      within(toast as HTMLElement).getByRole("button", { name: t.states.retry }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: t.toast.dismiss })).toBeInTheDocument();
    const header = screen.getByRole("banner");
    expect(header.querySelector(".status-indicator")).toBeNull();
    expect(screen.queryByTestId("backend-status")).not.toBeInTheDocument();
  });

  it("keeps the library and announces a failed update check as one toast", async () => {
    window.location.hash = "#/library";
    const requests = mockApi({
      "GET /api/models": () => jsonResponse({ models: libraryModels, skipped: [], free_space: 1 }),
      "POST /api/updates/check": () => {
        throw new TypeError("network down");
      },
    });

    render(<App />);
    await screen.findByRole("button", { name: t.library.update.checkAll });
    fireEvent.click(screen.getByRole("button", { name: t.library.update.checkAll }));

    const title = await screen.findByText(t.backend.unreachableTitle);
    const toast = title.closest(".toast");
    expect(toast).not.toBeNull();
    expect(screen.getByText(t.backend.unreachableMessage)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "model" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "other" })).toBeInTheDocument();
    expect(screen.queryByText(t.library.update.checkFailedTitle)).not.toBeInTheDocument();
    expect(
      requests.filter((request) => request.method === "POST").map((request) => request.body),
    ).toEqual([{ dir_names: null }]);
  });

  it("shows no toast while the models load", async () => {
    window.location.hash = "#/library";
    mockApi({
      "GET /api/models": () => jsonResponse({ models: [], skipped: [], free_space: 1 }),
    });

    render(<App />);

    await screen.findByRole("heading", { name: t.library.title });
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.queryByText(t.backend.unreachableTitle)).not.toBeInTheDocument();
  });

  it("reloads the library from the toast and recovers when the retry succeeds", async () => {
    window.location.hash = "#/library";
    let failRequests = true;
    const fetchMock = mockFetch(async (input: RequestInfo | URL) => {
      const raw = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      if (new URL(raw, "http://localhost/").pathname !== "/api/models") {
        return jsonResponse({});
      }
      if (failRequests) {
        throw new TypeError("network down");
      }
      return jsonResponse({ models: [], skipped: [], free_space: 1 });
    });

    render(<App />);
    await screen.findByText(t.backend.unreachableTitle);
    failRequests = false;
    const toast = screen.getByText(t.backend.unreachableTitle).closest(".toast");
    fireEvent.click(within(toast as HTMLElement).getByRole("button", { name: t.states.retry }));

    await screen.findByRole("heading", { name: t.library.title });
    await waitFor(() => {
      expect(screen.queryByText(t.backend.unreachableTitle)).not.toBeInTheDocument();
      expect(screen.queryByText(t.library.unavailableTitle)).not.toBeInTheDocument();
    });
    const modelCalls = fetchMock.mock.calls.filter(([input]) => {
      const raw = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      return new URL(raw, "http://localhost/").pathname === "/api/models";
    });
    expect(modelCalls.length).toBeGreaterThanOrEqual(3);
  });

  it("shows the toast again when a retry still fails", async () => {
    window.location.hash = "#/library";
    const failRequests = true;
    mockFetch(async (input: RequestInfo | URL) => {
      const raw = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      if (new URL(raw, "http://localhost/").pathname !== "/api/models") {
        return jsonResponse({});
      }
      if (failRequests) {
        throw new TypeError("network down");
      }
      return jsonResponse({ models: [], skipped: [], free_space: 1 });
    });

    render(<App />);
    const toast = (await screen.findByText(t.backend.unreachableTitle)).closest(".toast");
    fireEvent.click(within(toast as HTMLElement).getByRole("button", { name: t.states.retry }));

    expect(await screen.findByText(t.backend.unreachableTitle)).toBeInTheDocument();
    expect(failRequests).toBe(true);
  });

  it("carries the workbench controls on every route", () => {
    for (const hash of ROUTES) {
      stubEventSource();
      mockShell();
      window.location.hash = hash;
      const { unmount } = render(<App />);
      const header = screen.getByRole("banner");
      const brand = within(header).getByRole("link", { name: t.shell.productName });
      expect(brand).toHaveAttribute("href", "#/library");
      expect(
        within(header).getByRole("searchbox", { name: t.shell.searchLabel }),
      ).toBeInTheDocument();
      expect(within(header).getByRole("link", { name: t.shell.add })).toHaveAttribute(
        "href",
        "#/add",
      );
      expect(
        within(header).getByRole("button", { name: t.shell.switchToDarkTheme }),
      ).toBeInTheDocument();
      expect(within(header).queryByRole("link", { name: "Settings" })).not.toBeInTheDocument();
      unmount();
    }
  });

  it("opens the Add screen from one header control without stealing focus", async () => {
    window.location.hash = "#/library";
    mockShell();

    render(<App />);
    await screen.findByRole("heading", { name: t.library.title });
    const header = screen.getByRole("banner");
    const addControl = within(header).getAllByRole("link", { name: t.shell.add });
    expect(addControl).toHaveLength(1);
    expect(within(header).queryByText(t.shell.add)).not.toBeInTheDocument();

    fireEvent.click(addControl[0] as HTMLElement);
    expect(window.location.hash).toBe("#/add");
    fireEvent(window, new Event("hashchange"));

    await screen.findByRole("heading", { name: t.add.title });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: t.library.title })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: t.shell.add })).toHaveAttribute("aria-current", "page");
    const search = screen.getByRole("textbox", { name: t.add.searchLabel });
    expect(search).toHaveValue("");
    expect(search).not.toHaveFocus();
  });

  it("opens the Add screen with the library search and focuses it", async () => {
    window.location.hash = "#/library?q=llama";
    mockApi({
      "GET /api/health": () => jsonResponse({ status: "ok", version: "9" }),
      "GET /api/models": () => jsonResponse({ models: [], skipped: [], free_space: 1 }),
      "GET /api/hub/search?q=llama&limit=50": () => jsonResponse({ models: [] }),
    });

    render(<App />);
    await screen.findByRole("heading", { name: t.library.title });
    const add = screen.getByRole("link", { name: t.shell.add });
    expect(add).toHaveAttribute("href", "#/add?q=llama");

    add.focus();
    fireEvent.click(add);
    expect(window.location.hash).toBe("#/add?q=llama");
    fireEvent(window, new Event("hashchange"));

    expect(await screen.findByRole("heading", { name: t.add.title })).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: t.library.title })).not.toBeInTheDocument();
    expect(screen.getByRole("searchbox", { name: t.shell.searchLabel })).toHaveValue("llama");
    const search = screen.getByRole("textbox", { name: t.add.searchLabel });
    expect(search).toHaveValue("llama");
    expect(search).toHaveFocus();
  });

  it("carries the download hours on every route and opens them in one modal", async () => {
    mockShell();
    const { unmount } = render(<App />);
    const header = screen.getByRole("banner");
    const clock = within(header).getByRole("button", { name: t.shell.downloadHours });
    expect(clock).toHaveAttribute("aria-haspopup", "dialog");
    expect(clock.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    fireEvent.click(clock);

    expect(await screen.findByRole("dialog", { name: t.hours.title })).toBeInTheDocument();
    expect(clock).toHaveAttribute("aria-expanded", "true");
    const enable = await screen.findByRole("checkbox", { name: t.hours.enable });
    expect(enable).not.toBeChecked();

    fireEvent.click(screen.getByRole("button", { name: t.hours.close }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(clock).toHaveAttribute("aria-expanded", "false");
    unmount();
  });

  it("decorates the header controls without changing their names", () => {
    mockPendingExceptLibrary();

    render(<App />);
    const header = screen.getByRole("banner");
    const search = within(header).getByRole("searchbox", { name: t.shell.searchLabel });
    const searchIcon = search.closest(".search-field")?.querySelector("svg");
    const addIcon = within(header).getByRole("link", { name: t.shell.add }).querySelector("svg");
    const themeIcon = within(header)
      .getByRole("button", { name: t.shell.switchToDarkTheme })
      .querySelector("svg");

    for (const icon of [searchIcon, addIcon, themeIcon]) {
      expect(icon).not.toBeNull();
      expect(icon).toHaveAttribute("aria-hidden", "true");
      expect(icon).toHaveAttribute("focusable", "false");
    }
  });

  it("marks Add as the current page on its own route", () => {
    mockShell();
    const first = render(<App />);
    expect(screen.getByRole("link", { name: t.shell.add })).toHaveAttribute("aria-current", "page");
    first.unmount();

    window.location.hash = "#/settings";
    render(<App />);
    expect(screen.getByRole("link", { name: t.shell.add })).not.toHaveAttribute("aria-current");
  });

  it("navigates between the hand-written hash routes", async () => {
    window.location.hash = "#/library";
    mockShell(libraryModels);

    render(<App />);
    expect(await screen.findByRole("heading", { name: t.library.title })).toBeInTheDocument();
    window.location.hash = "#/add";
    fireEvent(window, new Event("hashchange"));
    expect(window.location.hash).toBe("#/add");
    expect(await screen.findByRole("heading", { name: t.add.title })).toBeInTheDocument();
    window.location.hash = "#/models/org--model";
    fireEvent(window, new Event("hashchange"));
    expect(await screen.findByRole("heading", { name: t.detail.localTitle })).toBeInTheDocument();
  });
});

describe("the workbench shell", () => {
  it("puts the header search into the library route", async () => {
    window.location.hash = "#/library";
    mockShell(libraryModels);

    render(<App />);
    await screen.findByRole("table");
    const search = screen.getByRole("searchbox", { name: t.shell.searchLabel });

    fireEvent.change(search, { target: { value: "other" } });

    expect(window.location.hash).toBe("#/library?q=other");
    fireEvent(window, new Event("hashchange"));
    expect(search).toHaveValue("other");
    expect(screen.getByRole("link", { name: "other" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "model" })).not.toBeInTheDocument();
  });

  it("restores a deep-linked library view and keeps its query in the header", async () => {
    window.location.hash = "#/library?q=other&format=safetensors&state=complete&sort=date";
    mockShell(libraryModels);

    render(<App />);
    await screen.findByRole("table");

    expect(screen.getByRole("searchbox", { name: t.shell.searchLabel })).toHaveValue("other");
    expect(screen.getAllByRole("row")[1]).toHaveTextContent("other");
    expect(screen.getAllByRole("row")[1]).toHaveTextContent("org");
    expect(screen.queryByRole("link", { name: "model" })).not.toBeInTheDocument();
  });

  it("carries the current view while typing on the library route", async () => {
    window.location.hash = "#/library?format=safetensors&state=complete&sort=date";
    mockShell(libraryModels);

    render(<App />);
    await screen.findByRole("table");

    fireEvent.change(screen.getByRole("searchbox", { name: t.shell.searchLabel }), {
      target: { value: "tag" },
    });

    expect(window.location.hash).toBe(
      "#/library?q=tag&format=safetensors&state=complete&sort=date",
    );
  });

  it("brings a detail-route search back to the library with the term", async () => {
    window.location.hash = "#/models/org--model";
    mockShell(libraryModels);

    render(<App />);
    await screen.findByRole("heading", { name: t.detail.localTitle });
    const search = screen.getByRole("searchbox", { name: t.shell.searchLabel });
    expect(search).toHaveValue("");

    fireEvent.change(search, { target: { value: "gguf" } });

    expect(window.location.hash).toBe("#/library?q=gguf");
    fireEvent(window, new Event("hashchange"));
    await screen.findByRole("table");
    expect(screen.getByRole("link", { name: "model" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "other" })).not.toBeInTheDocument();
  });

  it("shows one full-width library pane", async () => {
    window.location.hash = "#/library";
    mockShell();

    const { container } = render(<App />);

    expect(
      await within(pane(container, "library")).findByRole("heading", { name: t.library.title }),
    ).toBeInTheDocument();
    expect(container.querySelector(".pane-detail")).toBeNull();
    expect(container.querySelector(".pane-full")).toBeNull();
  });

  it("opens a deep-linked model as a full-area detail page with Back", async () => {
    window.location.hash = "#/models/org--model";
    mockShell(libraryModels);

    const { container } = render(<App />);

    expect(await screen.findByRole("heading", { level: 2, name: "model" })).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { level: 3, name: t.detail.localTitle }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: t.detail.back })).toBeInTheDocument();
    expect(container.querySelector(".pane-full")).not.toBeNull();
    expect(container.querySelector(".pane-library")).toBeNull();
  });

  it("keeps the library view under the detail page and restores it on Back", async () => {
    const libraryHash = "#/library?q=model&format=gguf&state=partial&sort=date";
    window.location.hash = libraryHash;
    mockShell(libraryModels);
    const { container } = render(<App />);
    await screen.findByRole("table");

    window.location.hash = "#/models/org--model";
    fireEvent(window, new Event("hashchange"));
    await screen.findByRole("heading", { level: 3, name: t.detail.localTitle });
    expect(container.querySelector(".workbench")).not.toHaveClass("workbench--detail");
    expect(container.querySelector(".pane-full")).not.toBeNull();

    fireEvent.click(screen.getByRole("button", { name: t.detail.back }));
    expect(window.location.hash).toBe(libraryHash);
    fireEvent(window, new Event("hashchange"));
    await screen.findByRole("table");

    expect(screen.getByRole("searchbox", { name: t.shell.searchLabel })).toHaveValue("model");
    expect(screen.getByRole("link", { name: "model" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "other" })).not.toBeInTheDocument();
  });

  it("shows the full-area detail page below 900px too", async () => {
    stubBelow900();
    window.location.hash = "#/models/org--model";
    mockShell(libraryModels);

    const { container } = render(<App />);

    expect(await screen.findByRole("heading", { name: t.detail.localTitle })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: t.detail.back })).toBeInTheDocument();
    expect(container.querySelector(".pane-full")).not.toBeNull();
  });

  it("shows the Library for the removed Settings route", async () => {
    window.location.hash = "#/settings";
    stubEventSource();
    mockShell();

    const { container } = render(<App />);

    expect(
      await within(pane(container, "library")).findByRole("heading", { name: t.library.title }),
    ).toBeInTheDocument();
    expect(container.querySelector(".pane-full")).toBeNull();
    expect(screen.queryByRole("link", { name: "Settings" })).not.toBeInTheDocument();
  });

  it("shows the Add screen as the main area's own full-area page", async () => {
    window.location.hash = "#/add";
    mockShell(libraryModels);

    const { container } = render(<App />);

    expect(await screen.findByRole("heading", { name: t.add.title })).toBeInTheDocument();
    expect(container.querySelector(".pane-full")).not.toBeNull();
    expect(container.querySelector(".pane-library")).toBeNull();
    expect(screen.queryByRole("heading", { name: t.library.title })).not.toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: t.shell.add })).toHaveAttribute("aria-current", "page");
  });

  it("prefills the Add search from the route query", async () => {
    window.location.hash = "#/add?q=tiny";
    mockApi({
      "GET /api/health": () => jsonResponse({ status: "ok", version: "9" }),
      "GET /api/models": () => jsonResponse({ models: [], skipped: [], free_space: 1 }),
      "GET /api/hub/search?q=tiny&limit=50": () => jsonResponse({ models: [] }),
    });

    render(<App />);

    expect(screen.getByRole("link", { name: t.shell.add })).toHaveAttribute("href", "#/add?q=tiny");
    const search = await screen.findByRole("textbox", { name: t.add.searchLabel });
    expect(search).toHaveValue("tiny");
    expect(search).not.toHaveFocus();
    expect(await screen.findByText(t.add.resultCount(0))).toBeInTheDocument();
  });

  it("opens a search result as a full-area page, starts it and follows the job", async () => {
    window.location.hash = "#/add?q=tiny";
    let models: ModelCard[] = [];
    mockApi({
      "GET /api/health": () => jsonResponse({ status: "ok", version: "9" }),
      "GET /api/models": () => jsonResponse({ models, skipped: [], free_space: 1 }),
      "GET /api/hub/search?q=tiny&limit=50": () =>
        jsonResponse({
          models: [
            {
              repo_id: "org/model",
              pipeline_tag: null,
              library_name: null,
              downloads: null,
              likes: null,
              gated: null,
              last_modified: null,
              tags: [],
              parameter_count: null,
            },
          ],
        }),
      "POST /api/models/prepare": () =>
        jsonResponse({
          repo_id: "org/model",
          requested_revision: "main",
          revision,
          files: [{ path: "model.gguf", size: 1024 }],
          gated: false,
          already_archived: false,
          archived_revision: null,
          free_space: 2048,
        }),
      "POST /api/models": () => {
        models = [
          {
            dir_name: "org--model",
            repo_id: "org/model",
            state: "in_progress",
          },
        ];
        return jsonResponse(
          { repo_id: "org/model", dir_name: "org--model", status: "in_progress" },
          202,
        );
      },
    });

    const { container } = render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: /org\/model/ }));
    expect(window.location.hash).toBe("#/hub/org/model");
    fireEvent(window, new Event("hashchange"));

    await screen.findByRole("heading", { name: "org/model" });
    expect(container.querySelector(".pane-full")).not.toBeNull();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: t.library.title })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: t.hub.startArchive }));

    await waitFor(() => {
      expect(window.location.hash).toBe("#/jobs/org%2Fmodel");
    });
    fireEvent(window, new Event("hashchange"));
    expect(await screen.findByRole("heading", { level: 2, name: "model" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    const source = await vi.waitFor(() => {
      const eventSource = FakeEventSource.instances.at(-1);
      expect(eventSource).toBeDefined();
      return eventSource as FakeEventSource;
    });
    expect(source.url).toBe("/api/jobs/org%2Fmodel/events");
    // The started job shows on its model's dedicated detail page.
    expect(screen.getByRole("button", { name: t.detail.back })).toBeInTheDocument();
    expect(container.querySelector(".pane-full")).not.toBeNull();
  });

  it("returns from the Hub model page to the Add search that led there", async () => {
    window.location.hash = "#/add?q=tiny";
    mockApi({
      "GET /api/health": () => jsonResponse({ status: "ok", version: "9" }),
      "GET /api/models": () => jsonResponse({ models: [], skipped: [], free_space: 1 }),
      "GET /api/hub/search?q=tiny&limit=50": () =>
        jsonResponse({
          models: [
            {
              repo_id: "org/model",
              pipeline_tag: null,
              library_name: null,
              downloads: null,
              likes: null,
              gated: null,
              last_modified: null,
              tags: [],
              parameter_count: null,
            },
          ],
        }),
      "POST /api/models/prepare": () =>
        jsonResponse({
          repo_id: "org/model",
          requested_revision: "main",
          revision,
          files: [{ path: "model.gguf", size: 1024 }],
          gated: false,
          already_archived: false,
          archived_revision: null,
          free_space: 2048,
        }),
    });

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: /org\/model/ }));
    fireEvent(window, new Event("hashchange"));
    await screen.findByRole("heading", { name: "org/model" });

    fireEvent.click(screen.getAllByRole("button", { name: t.hub.back })[0] as HTMLElement);
    expect(window.location.hash).toBe("#/add?q=tiny");
    fireEvent(window, new Event("hashchange"));

    expect(await screen.findByRole("heading", { name: t.add.title })).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: t.add.searchLabel })).toHaveValue("tiny");
  });

  it("passes a Hub model revision from the route to the prepare request", async () => {
    window.location.hash = "#/hub/org%2Fmodel?rev=main";
    const requests = mockApi({
      "GET /api/health": () => jsonResponse({ status: "ok", version: "9" }),
      "GET /api/models": () => jsonResponse({ models: [], skipped: [], free_space: 1 }),
      "POST /api/models/prepare": () =>
        jsonResponse({
          repo_id: "org/model",
          requested_revision: "main",
          revision,
          files: [{ path: "model.gguf", size: 1024 }],
          gated: false,
          already_archived: false,
          archived_revision: null,
          free_space: 2048,
        }),
    });

    render(<App />);

    expect(await screen.findByRole("heading", { name: "org/model" })).toBeInTheDocument();
    expect(requests.at(-1)?.body).toEqual({ input: "org/model", revision: "main" });
  });

  it("opens the model's detail page on the job route, with no dock", async () => {
    window.location.hash = "#/jobs/org%2Fmodel";
    stubEventSource();
    mockShell([
      {
        archived_at: null,
        dir_name: "org--model",
        format: [],
        license: null,
        parameter_count: null,
        partial: null,
        quantization: [],
        repo_id: "org/model",
        requested_revision: "main",
        revision: null,
        runtime: [],
        state: "in_progress",
        tags: [],
        total_size: null,
      },
    ]);

    const { container } = render(<App />);

    expect(await screen.findByRole("heading", { level: 2, name: "model" })).toBeInTheDocument();
    expect(container.querySelector(".pane-full")).not.toBeNull();
    expect(screen.queryByRole("button", { name: /Activity/ })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: t.detail.back })).toBeInTheDocument();
  });
});
