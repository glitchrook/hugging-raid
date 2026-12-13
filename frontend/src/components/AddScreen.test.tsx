import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { HubSearchModel } from "../api/endpoints";
import { taskHues } from "../addView";
import { formatDate, formatInteger, formatRelativeTime, t } from "../i18n";
import { errorResponse, jsonResponse, mockApi, mockFetch } from "../testSupport";
import { AddScreen } from "./AddScreen";

const navigate = vi.fn();

beforeEach(() => {
  navigate.mockClear();
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.clearAllMocks();
});

function renderAdd(query?: string) {
  return render(<AddScreen query={query} onNavigate={navigate} />);
}

function renderAddView(
  query: string,
  view: {
    sort?: "relevance" | "downloads" | "likes" | "updated" | "created";
    library?: string;
    task?: string;
  },
) {
  return render(<AddScreen query={query} {...view} onNavigate={navigate} />);
}

function searchModel(overrides: Partial<HubSearchModel> = {}): HubSearchModel {
  return {
    repo_id: "org/tiny-model",
    pipeline_tag: null,
    library_name: null,
    downloads: null,
    likes: null,
    gated: null,
    last_modified: null,
    created_at: null,
    tags: [],
    parameter_count: null,
    ...overrides,
  };
}

function searchHandler(models: HubSearchModel[]): Record<string, () => Response> {
  return { "GET /api/hub/search?q=tiny&limit=50": () => jsonResponse({ models }) };
}

function deferredResponse() {
  let resolve!: (response: Response) => void;
  const promise = new Promise<Response>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

function requestUrl(input: RequestInfo | URL): URL {
  const raw = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
  return new URL(raw, "http://localhost/");
}

function resultId(result: HTMLElement): string {
  return result.querySelector(".search-result-id")?.textContent ?? "";
}

describe("the Add screen", () => {
  it("shows the search bar alone before a search has been made", () => {
    const requests = mockApi({});
    renderAdd();

    expect(screen.getByRole("heading", { name: t.add.title })).toBeInTheDocument();
    const backButton = screen.getByRole("button", { name: t.detail.back });
    expect(backButton.closest(".model-detail-nav")).not.toBeNull();
    expect(screen.getByRole("textbox", { name: t.add.searchLabel })).toHaveValue("");
    expect(document.querySelector(".add-entry .search-field > svg")).toBeNull();
    expect(screen.getByRole("button", { name: t.add.search })).toBeDisabled();
    expect(screen.getByRole("button", { name: t.add.clearSearch })).toBeDisabled();
    expect(screen.queryByText(t.add.typeToSearch)).not.toBeInTheDocument();
    expect(screen.queryByRole("list")).not.toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t.hub.startArchive })).not.toBeInTheDocument();
    expect(requests).toHaveLength(0);

    fireEvent.click(backButton);
    expect(navigate).toHaveBeenCalledWith({ name: "library" });
  });

  it("loads the route's query at once and shows its complete result facts", async () => {
    const lastModified = "2024-09-25T17:00:57.000Z";
    const parameterCount = 8_030_211_248;
    const requests = mockApi(
      searchHandler([
        searchModel({
          pipeline_tag: "text-generation",
          downloads: 12_300,
          likes: 450,
          gated: "manual",
          last_modified: lastModified,
          parameter_count: parameterCount,
          tags: ["transformers", "text-generation", "pytorch"],
        }),
      ]),
    );
    renderAdd("tiny");

    expect(screen.getByRole("textbox", { name: t.add.searchLabel })).toHaveValue("tiny");
    const result = await screen.findByRole("button", { name: /org\/tiny-model/ });
    const id = result.querySelector(".search-result-id");
    const facts = result.querySelector(".search-result-facts");
    expect(id?.textContent).toBe("org/tiny-model");
    expect(
      (id as Node).compareDocumentPosition(facts as Node) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(within(result).getByText("text-generation")).toHaveClass("hub-tag--task");
    expect(screen.queryByText("transformers")).not.toBeInTheDocument();
    const pills = result.querySelectorAll(".hub-tag");
    expect(pills).toHaveLength(1);
    expect(pills[0]).toHaveClass("hub-tag--task");
    expect(within(result).getByTitle(t.add.gatedManual)).toHaveAccessibleName(t.add.gatedManual);
    const updated = within(result).getByText(formatRelativeTime(lastModified));
    expect(updated.closest(".search-result-metric")).toHaveAccessibleName(
      t.add.updated(formatDate(lastModified)),
    );
    const parameters = within(result).getByText(formatInteger(parameterCount, "compact"));
    expect(parameters.closest(".search-result-metric")).toHaveAccessibleName(
      t.add.parameters(formatInteger(parameterCount, "compact")),
    );
    const downloads = screen.getByText(formatInteger(12_300, "compact"));
    const downloadsMetric = downloads.closest(".search-result-metric");
    expect(downloadsMetric).toHaveAccessibleName(t.add.downloadsLabel(12_300));
    expect(downloadsMetric?.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
    const likes = screen.getByText(formatInteger(450, "compact"));
    const likesMetric = likes.closest(".search-result-metric");
    expect(likesMetric).toHaveAccessibleName(t.add.likesLabel(450));
    expect(likesMetric?.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
    expect(requests).toHaveLength(1);

    fireEvent.click(result);
    expect(navigate).toHaveBeenCalledWith({ name: "hub", repoId: "org/tiny-model" });
    expect(requests).toHaveLength(1);
  });

  it("shows a count of zero for an empty result", async () => {
    const requests = mockApi(searchHandler([]));
    renderAdd("tiny");

    expect(await screen.findByText(t.add.resultCount(0))).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: t.add.noResultsTitle("tiny") })).toBeInTheDocument();
    expect(screen.getByText(t.add.noResultsBody)).toBeInTheDocument();
    expect(screen.queryByRole("list")).not.toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: t.add.filters.sort })).not.toBeInTheDocument();
    expect(requests).toHaveLength(1);
  });

  it("shows no result toolbar before there is a result", () => {
    mockApi({});
    renderAdd();

    expect(screen.queryByRole("combobox", { name: t.add.filters.sort })).not.toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: t.add.filters.library })).not.toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: t.add.filters.task })).not.toBeInTheDocument();
  });

  it("shows the toolbar for a result and builds its options from that result", async () => {
    const requests = mockApi(
      searchHandler([
        searchModel({
          repo_id: "org/gguf",
          library_name: "gguf",
          pipeline_tag: "text-generation",
        }),
        searchModel({ repo_id: "org/none" }),
      ]),
    );
    renderAdd("tiny");

    expect(await screen.findByRole("combobox", { name: t.add.filters.sort })).toBeInTheDocument();
    const library = screen.getByRole("combobox", { name: t.add.filters.library });
    const task = screen.getByRole("combobox", { name: t.add.filters.task });
    expect(
      within(library)
        .getAllByRole("option")
        .map((option) => (option as HTMLOptionElement).value),
    ).toEqual(["", "none", "gguf"]);
    expect(
      within(task)
        .getAllByRole("option")
        .map((option) => (option as HTMLOptionElement).value),
    ).toEqual(["", "none", "text-generation"]);
    expect(requests).toHaveLength(1);
  });

  it("navigates with the new sort and reorders the answer without another request", async () => {
    const requests = mockApi(
      searchHandler([
        searchModel({ repo_id: "org/low", downloads: 1 }),
        searchModel({ repo_id: "org/high", downloads: 3 }),
      ]),
    );
    const view = renderAdd("tiny");
    await screen.findByRole("button", { name: /org\/low/ });

    fireEvent.change(screen.getByRole("combobox", { name: t.add.filters.sort }), {
      target: { value: "downloads" },
    });

    expect(navigate).toHaveBeenCalledWith({
      name: "add",
      q: "tiny",
      sort: "downloads",
      library: "",
      task: "",
    });
    expect(requests).toHaveLength(1);

    view.rerender(
      <AddScreen query="tiny" sort="downloads" library="" task="" onNavigate={navigate} />,
    );

    const results = screen.getAllByRole("button", { name: /^org\// });
    expect(results.map((result) => resultId(result))).toEqual(["org/high", "org/low"]);
    expect(requests).toHaveLength(1);
  });

  it("navigates with the library filter and hides rows without another request", async () => {
    const requests = mockApi(
      searchHandler([
        searchModel({ repo_id: "org/gguf", library_name: "gguf" }),
        searchModel({ repo_id: "org/transformers", library_name: "transformers" }),
      ]),
    );
    const view = renderAdd("tiny");
    await screen.findByRole("button", { name: /org\/gguf/ });

    fireEvent.change(screen.getByRole("combobox", { name: t.add.filters.library }), {
      target: { value: "gguf" },
    });

    expect(navigate).toHaveBeenCalledWith({
      name: "add",
      q: "tiny",
      sort: "relevance",
      library: "gguf",
      task: "",
    });
    expect(requests).toHaveLength(1);

    view.rerender(<AddScreen query="tiny" library="gguf" onNavigate={navigate} />);

    expect(screen.getByRole("button", { name: /org\/gguf/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /org\/transformers/ })).not.toBeInTheDocument();
    expect(requests).toHaveLength(1);
  });

  it("navigates with the task filter and hides rows without another request", async () => {
    const requests = mockApi(
      searchHandler([
        searchModel({ repo_id: "org/chat", pipeline_tag: "text-generation" }),
        searchModel({ repo_id: "org/vision", pipeline_tag: "image-classification" }),
      ]),
    );
    const view = renderAdd("tiny");
    await screen.findByRole("button", { name: /org\/chat/ });

    fireEvent.change(screen.getByRole("combobox", { name: t.add.filters.task }), {
      target: { value: "text-generation" },
    });

    expect(navigate).toHaveBeenCalledWith({
      name: "add",
      q: "tiny",
      sort: "relevance",
      library: "",
      task: "text-generation",
    });
    expect(requests).toHaveLength(1);

    view.rerender(<AddScreen query="tiny" task="text-generation" onNavigate={navigate} />);

    expect(screen.getByRole("button", { name: /org\/chat/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /org\/vision/ })).not.toBeInTheDocument();
    expect(requests).toHaveLength(1);
  });

  it("shows the filtered-empty state and clears the filters but keeps the query", async () => {
    const requests = mockApi(
      searchHandler([searchModel({ repo_id: "org/gguf", library_name: "gguf" })]),
    );
    const view = renderAddView("tiny", { library: "transformers" });
    expect(await screen.findByText(t.add.resultCount(1))).toBeInTheDocument();

    expect(screen.getByRole("heading", { name: t.add.filteredEmptyTitle })).toBeInTheDocument();
    expect(screen.queryByRole("list")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: t.add.clearFilters }));

    expect(navigate).toHaveBeenCalledWith({ name: "add", q: "tiny" });

    view.rerender(<AddScreen query="tiny" onNavigate={navigate} />);

    expect(await screen.findByRole("button", { name: /org\/gguf/ })).toBeInTheDocument();
    expect(requests).toHaveLength(1);
  });

  it("shows no empty state for a whitespace-only route query", () => {
    const requests = mockApi({});
    renderAdd("   ");

    expect(screen.queryByText(t.add.typeToSearch)).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { level: 3 })).not.toBeInTheDocument();
    expect(screen.queryByText(t.add.resultCount(0))).not.toBeInTheDocument();
    expect(requests).toHaveLength(0);
  });

  it("offers the model page directly when an empty result names one repository", async () => {
    const requests = mockApi({
      "GET /api/hub/search?q=owner%2Fname&limit=50": () => jsonResponse({ models: [] }),
    });
    renderAdd("owner/name");

    expect(await screen.findByText(t.add.resultCount(0))).toBeInTheDocument();
    const link = screen.getByRole("link", { name: t.add.openRepository("owner/name") });
    expect(link).toHaveAttribute("href", "#/hub/owner/name");
    expect(link).toHaveAttribute("title", t.add.openRepository("owner/name"));

    // A plain left click is taken over by the app's own navigation.
    expect(fireEvent.click(link)).toBe(false);

    expect(navigate).toHaveBeenCalledWith({ name: "hub", repoId: "owner/name" });
    expect(requests).toHaveLength(1);
    expect(requests[0]?.url.pathname).toBe("/api/hub/search");
  });

  it.each([
    ["https://huggingface.co/org/model/tree/main", "org/model"],
    ["hf://org/model", "org/model"],
  ])("reduces a URL-shaped query (%s) to the model page's link", async (query, repoId) => {
    const requests = mockApi({
      [`GET /api/hub/search?q=${encodeURIComponent(query)}&limit=50`]: () =>
        jsonResponse({ models: [] }),
    });
    renderAdd(query);

    const link = await screen.findByRole("link", { name: t.add.openRepository(repoId) });
    expect(link).toHaveAttribute("href", `#/hub/${repoId}`);
    expect(screen.getByText(t.add.noResultsTitle(query))).toBeInTheDocument();
    expect(requests).toHaveLength(1);
  });

  it("leaves a modified click on the safety net to the browser", async () => {
    const requests = mockApi({
      "GET /api/hub/search?q=owner%2Fname&limit=50": () => jsonResponse({ models: [] }),
    });
    renderAdd("owner/name");
    const link = await screen.findByRole("link", { name: t.add.openRepository("owner/name") });

    // fireEvent returns false when the handler prevented the default.
    expect(fireEvent.click(link, { button: 1 })).toBe(true);
    expect(fireEvent.click(link, { metaKey: true })).toBe(true);

    expect(navigate).not.toHaveBeenCalled();
    expect(requests).toHaveLength(1);
  });

  it("does not search again when only the route query's whitespace changes", async () => {
    const requests = mockApi({
      "GET /api/hub/search?q=tiny&limit=50": () => jsonResponse({ models: [searchModel()] }),
    });
    const view = renderAdd(" tiny ");
    expect(await screen.findByRole("button", { name: /org\/tiny-model/ })).toBeInTheDocument();

    view.rerender(<AddScreen query="  tiny  " onNavigate={navigate} />);

    expect(screen.getByRole("button", { name: /org\/tiny-model/ })).toBeInTheDocument();
    expect(requests.map((request) => `${request.method} ${request.url.pathname}`)).toEqual([
      "GET /api/hub/search",
    ]);
  });

  it("offers no direct model page when an empty result is free text", async () => {
    const requests = mockApi({
      "GET /api/hub/search?q=xyz&limit=50": () => jsonResponse({ models: [] }),
    });
    renderAdd("xyz");

    expect(
      await screen.findByRole("heading", { name: t.add.noResultsTitle("xyz") }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    expect(requests).toHaveLength(1);
  });

  it("names automatic gating differently from manual gating", async () => {
    const requests = mockApi(
      searchHandler([searchModel({ repo_id: "org/auto-gated", gated: "auto" })]),
    );
    renderAdd("tiny");

    const result = await screen.findByRole("button", { name: /org\/auto-gated/ });
    expect(within(result).getByTitle(t.add.gatedAuto)).toHaveAccessibleName(t.add.gatedAuto);
    expect(screen.queryByTitle(t.add.gatedManual)).not.toBeInTheDocument();
    expect(requests).toHaveLength(1);
  });

  it("omits missing Hub facts instead of calling them unknown", async () => {
    const requests = mockApi(searchHandler([searchModel()]));
    renderAdd("tiny");
    const result = await screen.findByRole("button", { name: /org\/tiny-model/ });

    expect(result.querySelector(".hub-tag")).toBeNull();
    expect(screen.queryByText(/unknown/i)).not.toBeInTheDocument();
    const metrics = document.querySelectorAll(".search-result-metric");
    expect(metrics).toHaveLength(2);
    expect(metrics[0]).toHaveAccessibleName(t.add.downloadsUnavailable);
    expect(metrics[1]).toHaveAccessibleName(t.add.likesUnavailable);
    expect(requests).toHaveLength(1);
  });
  it("makes no request while the box changes", async () => {
    const requests = mockApi(searchHandler([searchModel()]));
    renderAdd();
    fireEvent.change(screen.getByRole("textbox", { name: t.add.searchLabel }), {
      target: { value: "tiny" },
    });

    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 550));
    });

    expect(screen.getByRole("textbox", { name: t.add.searchLabel })).toHaveValue("tiny");
    expect(screen.queryByRole("button", { name: /org\/tiny-model/ })).not.toBeInTheDocument();
    expect(requests).toHaveLength(0);
  });

  it("shows nothing from the old query on the first frame of a new one", async () => {
    const next = deferredResponse();
    const requests: string[] = [];
    mockFetch(async (input) => {
      const query = requestUrl(input).searchParams.get("q") ?? "";
      requests.push(query);
      return query === "old"
        ? jsonResponse({ models: [searchModel({ repo_id: "org/old" })] })
        : next.promise;
    });
    const view = renderAdd("old");
    expect(await screen.findByRole("button", { name: /org\/old/ })).toBeInTheDocument();
    expect(screen.getByText(t.add.resultCount(1))).toBeInTheDocument();

    view.rerender(<AddScreen query="new" onNavigate={navigate} />);

    expect(screen.queryByRole("button", { name: /org\/old/ })).not.toBeInTheDocument();
    expect(screen.queryByText(t.add.resultCount(1))).not.toBeInTheDocument();
    expect(screen.queryByText(t.errors.byCode.internal_server_error)).not.toBeInTheDocument();
    expect(screen.getByText(t.add.searching)).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: t.add.searchLabel })).toHaveValue("new");
    expect(requests).toEqual(["old", "new"]);

    next.resolve(jsonResponse({ models: [searchModel({ repo_id: "org/new" })] }));

    expect(await screen.findByRole("button", { name: /org\/new/ })).toBeInTheDocument();
    expect(screen.getByText(t.add.resultCount(1))).toBeInTheDocument();
    expect(requests).toEqual(["old", "new"]);
  });

  it("does not carry an old search error into a new query", async () => {
    const next = deferredResponse();
    mockFetch(async (input) => {
      const query = requestUrl(input).searchParams.get("q") ?? "";
      return query === "old" ? errorResponse(500, "the old search failed", true) : next.promise;
    });
    const view = renderAdd("old");
    expect(await screen.findByText(t.errors.byCode.internal_server_error)).toBeInTheDocument();

    view.rerender(<AddScreen query="new" onNavigate={navigate} />);

    expect(screen.queryByText(t.errors.byCode.internal_server_error)).not.toBeInTheDocument();
    expect(screen.queryByText(t.add.searchFailedTitle)).not.toBeInTheDocument();
    expect(screen.getByText(t.add.searching)).toBeInTheDocument();

    next.resolve(jsonResponse({ models: [searchModel({ repo_id: "org/new" })] }));

    expect(await screen.findByRole("button", { name: /org\/new/ })).toBeInTheDocument();
    expect(screen.queryByText(t.errors.byCode.internal_server_error)).not.toBeInTheDocument();
  });

  it("keeps the new result when the old request resolves after it", async () => {
    const oldResponse = deferredResponse();
    const newResponse = deferredResponse();
    const requests: string[] = [];
    mockFetch(async (input) => {
      const query = requestUrl(input).searchParams.get("q") ?? "";
      requests.push(query);
      return query === "old" ? oldResponse.promise : newResponse.promise;
    });
    const view = renderAdd("old");

    view.rerender(<AddScreen query="new" onNavigate={navigate} />);
    await act(async () => {
      await Promise.resolve();
    });
    await act(async () => {
      newResponse.resolve(jsonResponse({ models: [searchModel({ repo_id: "org/new" })] }));
      await newResponse.promise;
    });
    expect(await screen.findByRole("button", { name: /org\/new/ })).toBeInTheDocument();
    expect(screen.getByText(t.add.resultCount(1))).toBeInTheDocument();

    await act(async () => {
      oldResponse.resolve(jsonResponse({ models: [searchModel({ repo_id: "org/old" })] }));
      await oldResponse.promise;
    });

    expect(screen.getByRole("button", { name: /org\/new/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /org\/old/ })).not.toBeInTheDocument();
    expect(screen.getByText(t.add.resultCount(1))).toBeInTheDocument();
    expect(screen.queryByText(t.add.searching)).not.toBeInTheDocument();
    expect(requests).toEqual(["old", "new"]);
  });

  it("drops the results when the route returns to no query", async () => {
    const requests = mockApi({
      "GET /api/hub/search?q=old&limit=50": () =>
        jsonResponse({ models: [searchModel({ repo_id: "org/old" })] }),
    });
    const view = renderAdd("old");
    expect(await screen.findByRole("button", { name: /org\/old/ })).toBeInTheDocument();

    view.rerender(<AddScreen query={undefined} onNavigate={navigate} />);

    expect(screen.queryByRole("button", { name: /org\/old/ })).not.toBeInTheDocument();
    expect(screen.queryByText(t.add.resultCount(1))).not.toBeInTheDocument();
    expect(screen.queryByText(t.add.typeToSearch)).not.toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: t.add.searchLabel })).toHaveValue("");
    expect(screen.getByRole("button", { name: t.add.clearSearch })).toBeDisabled();
    expect(requests).toHaveLength(1);
  });

  it("puts the earlier route query back in the box on a Back-like rerender", async () => {
    const requests = mockApi({
      "GET /api/hub/search?q=old&limit=50": () =>
        jsonResponse({ models: [searchModel({ repo_id: "org/old" })] }),
      "GET /api/hub/search?q=new&limit=50": () =>
        jsonResponse({ models: [searchModel({ repo_id: "org/new" })] }),
    });
    const view = renderAdd("old");
    expect(await screen.findByRole("button", { name: /org\/old/ })).toBeInTheDocument();
    view.rerender(<AddScreen query="new" onNavigate={navigate} />);
    expect(await screen.findByRole("button", { name: /org\/new/ })).toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox", { name: t.add.searchLabel }), {
      target: { value: "unsent draft" },
    });

    view.rerender(<AddScreen query="old" onNavigate={navigate} />);

    expect(screen.getByRole("textbox", { name: t.add.searchLabel })).toHaveValue("old");
    expect(screen.queryByRole("button", { name: /org\/new/ })).not.toBeInTheDocument();
    expect(await screen.findByRole("button", { name: /org\/old/ })).toBeInTheDocument();
    expect(requests.map((request) => request.url.searchParams.get("q"))).toEqual([
      "old",
      "new",
      "old",
    ]);
  });

  it("submits the trimmed box text from Enter without calling the API", () => {
    const requests = mockApi(searchHandler([searchModel()]));
    renderAdd();
    const box = screen.getByRole("textbox", { name: t.add.searchLabel });
    fireEvent.change(box, { target: { value: "  tiny  " } });
    fireEvent.submit(box.closest("form") as HTMLFormElement);

    expect(navigate).toHaveBeenCalledWith({ name: "add", q: "tiny" });
    expect(navigate).toHaveBeenCalledTimes(1);
    expect(requests).toHaveLength(0);
  });

  it("submits the trimmed box text from Search without calling the API", () => {
    const requests = mockApi(searchHandler([searchModel()]));
    renderAdd();
    fireEvent.change(screen.getByRole("textbox", { name: t.add.searchLabel }), {
      target: { value: "  tiny  " },
    });
    fireEvent.click(screen.getByRole("button", { name: t.add.search }));

    expect(navigate).toHaveBeenCalledWith({ name: "add", q: "tiny" });
    expect(navigate).toHaveBeenCalledTimes(1);
    expect(requests).toHaveLength(0);
  });

  it("keeps focus in the box when a search changes the route query", async () => {
    const requests = mockApi(searchHandler([searchModel()]));
    const view = renderAdd();
    const box = screen.getByRole("textbox", { name: t.add.searchLabel });
    fireEvent.change(box, { target: { value: "tiny" } });
    fireEvent.click(screen.getByRole("button", { name: t.add.search }));

    expect(box).toHaveFocus();
    view.rerender(<AddScreen query="tiny" onNavigate={navigate} />);
    expect(await screen.findByRole("button", { name: /org\/tiny-model/ })).toBeInTheDocument();
    expect(box).toHaveFocus();
    expect(box).toHaveValue("tiny");
    expect(requests).toHaveLength(1);
  });

  it("submits the current query once and keeps focus when Enter is pressed again", async () => {
    const requests = mockApi(searchHandler([searchModel()]));
    const view = renderAdd();
    const box = screen.getByRole("textbox", { name: t.add.searchLabel });
    fireEvent.change(box, { target: { value: "tiny" } });
    box.focus();
    fireEvent.submit(box.closest("form") as HTMLFormElement);
    view.rerender(<AddScreen query="tiny" onNavigate={navigate} />);
    await screen.findByRole("button", { name: /org\/tiny-model/ });
    navigate.mockClear();

    fireEvent.submit(box.closest("form") as HTMLFormElement);

    expect(navigate).toHaveBeenCalledTimes(1);
    expect(navigate).toHaveBeenCalledWith({ name: "add", q: "tiny" });
    expect(box).toHaveFocus();
    expect(requests).toHaveLength(1);
  });

  it("resets the sort and filters when a new query is submitted", async () => {
    const requests = mockApi(
      searchHandler([searchModel({ library_name: "gguf", pipeline_tag: "text-generation" })]),
    );
    renderAddView("tiny", {
      sort: "created",
      library: "gguf",
      task: "text-generation",
    });
    await screen.findByRole("button", { name: /org\/tiny-model/ });
    const box = screen.getByRole("textbox", { name: t.add.searchLabel });
    fireEvent.change(box, { target: { value: "next" } });

    fireEvent.submit(box.closest("form") as HTMLFormElement);

    expect(navigate).toHaveBeenCalledTimes(1);
    expect(navigate).toHaveBeenCalledWith({ name: "add", q: "next" });
    expect(requests).toHaveLength(1);
  });

  it("keeps Search and Clear off while the box is blank and no route query exists", () => {
    mockApi({});
    renderAdd();

    expect(screen.getByRole("button", { name: t.add.search })).toBeDisabled();
    expect(screen.getByRole("button", { name: t.add.clearSearch })).toBeDisabled();
  });

  it("clears the box, returns to the bare Add route, and keeps focus", async () => {
    const requests = mockApi(searchHandler([searchModel()]));
    const view = renderAdd("tiny");
    await screen.findByRole("button", { name: /org\/tiny-model/ });
    const clear = screen.getByRole("button", { name: t.add.clearSearch });

    fireEvent.click(clear);

    const box = screen.getByRole("textbox", { name: t.add.searchLabel });
    expect(navigate).toHaveBeenCalledWith({ name: "add" });
    expect(box).toHaveValue("");
    expect(box).toHaveFocus();
    expect(requests).toHaveLength(1);

    view.rerender(<AddScreen query={undefined} onNavigate={navigate} />);
    expect(screen.queryByRole("button", { name: /org\/tiny-model/ })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: t.add.clearSearch })).toBeDisabled();
    expect(requests).toHaveLength(1);
  });

  it("clears the sort and filters with the query", async () => {
    const requests = mockApi(
      searchHandler([searchModel({ library_name: "gguf", pipeline_tag: "text-generation" })]),
    );
    renderAddView("tiny", { sort: "created", library: "gguf", task: "text-generation" });
    await screen.findByRole("button", { name: /org\/tiny-model/ });

    fireEvent.click(screen.getByRole("button", { name: t.add.clearSearch }));

    expect(navigate).toHaveBeenCalledWith({ name: "add" });
    expect(requests).toHaveLength(1);
  });

  it("restores the previous sort on a Back-like rerender", async () => {
    const requests = mockApi(
      searchHandler([
        searchModel({ repo_id: "org/low", likes: 1, downloads: 2 }),
        searchModel({ repo_id: "org/high", likes: 3, downloads: 1 }),
      ]),
    );
    const view = renderAddView("tiny", { sort: "likes" });
    expect(await screen.findByRole("button", { name: /org\/low/ }));
    expect(
      screen.getAllByRole("button", { name: /^org\// }).map((result) => resultId(result)),
    ).toEqual(["org/high", "org/low"]);

    view.rerender(<AddScreen query="tiny" sort="downloads" onNavigate={navigate} />);
    expect(
      screen.getAllByRole("button", { name: /^org\// }).map((result) => resultId(result)),
    ).toEqual(["org/low", "org/high"]);

    view.rerender(<AddScreen query="tiny" sort="likes" onNavigate={navigate} />);

    expect(
      screen.getAllByRole("button", { name: /^org\// }).map((result) => resultId(result)),
    ).toEqual(["org/high", "org/low"]);
    expect(requests).toHaveLength(1);
  });

  it("announces a running search politely", async () => {
    mockFetch(async (input) => {
      const url = new URL(
        typeof input === "string" ? input : input.toString(),
        "http://localhost/",
      );
      return url.pathname === "/api/hub/search"
        ? new Promise<Response>(() => {})
        : jsonResponse({ models: [] });
    });
    renderAdd("tiny");

    const status = await screen.findByText(t.add.searching);
    expect(status).toHaveAttribute("aria-live", "polite");
  });

  it("names a search failure by its envelope code and can retry it", async () => {
    const requests = mockApi({
      "GET /api/hub/search?q=tiny&limit=50": () => errorResponse(500, "hidden", true),
    });
    renderAdd("tiny");

    expect(await screen.findByText(t.errors.byCode.internal_server_error)).toBeInTheDocument();
    expect(screen.getByText(t.add.searchFailedTitle)).toBeInTheDocument();
    const status = document.querySelector('p[aria-live="polite"]');
    expect(status).toBeInTheDocument();
    expect(status).toBeEmptyDOMElement();
    expect(screen.queryByText(t.add.typeToSearch)).not.toBeInTheDocument();
    expect(requests).toHaveLength(1);

    mockApi({
      "GET /api/hub/search?q=tiny&limit=50": () => jsonResponse({ models: [searchModel()] }),
    });
    fireEvent.click(screen.getByRole("button", { name: t.states.retry }));

    expect(await screen.findByRole("button", { name: /org\/tiny-model/ })).toBeInTheDocument();
    expect(screen.queryByText(t.errors.byCode.internal_server_error)).not.toBeInTheDocument();
  });

  it("retries the same search once and keeps the query focused", async () => {
    let retrying = false;
    const requests = mockApi({
      "GET /api/hub/search?q=tiny&limit=50": () =>
        retrying ? jsonResponse({ models: [searchModel()] }) : errorResponse(500, "hidden", true),
    });
    renderAdd("tiny");
    const box = screen.getByRole("textbox", { name: t.add.searchLabel });
    expect(await screen.findByText(t.errors.byCode.internal_server_error)).toBeInTheDocument();
    expect(box).toHaveValue("tiny");

    retrying = true;
    fireEvent.click(screen.getByRole("button", { name: t.states.retry }));

    expect(await screen.findByRole("button", { name: /org\/tiny-model/ })).toBeInTheDocument();
    expect(box).toHaveValue("tiny");
    expect(box).toHaveFocus();
    expect(requests.map((request) => `${request.method} ${request.url.pathname}`)).toEqual([
      "GET /api/hub/search",
      "GET /api/hub/search",
    ]);
    expect(requests.map((request) => request.url.searchParams.get("q"))).toEqual(["tiny", "tiny"]);
  });

  it("loads 50 results at a time and appends the next page when More is clicked", async () => {
    const firstPage = Array.from({ length: 50 }, (_, index) =>
      searchModel({ repo_id: `org/model-${index + 1}` }),
    );
    const secondPage = [
      searchModel({ repo_id: "org/model-50" }), // duplicate from ranking drift is deduplicated
      searchModel({ repo_id: "org/model-51" }),
      searchModel({ repo_id: "org/model-52" }),
    ];
    const requests = mockApi({
      "GET /api/hub/search?q=tiny&limit=50": () =>
        jsonResponse({ models: firstPage, has_more: true }),
      "GET /api/hub/search?q=tiny&limit=50&offset=50": () =>
        jsonResponse({ models: secondPage, has_more: false }),
    });

    renderAdd("tiny");

    expect(await screen.findByText(t.add.resultCount(50))).toBeInTheDocument();
    const moreButton = screen.getByRole("button", { name: t.add.loadMore });
    expect(moreButton).toBeEnabled();

    fireEvent.click(moreButton);

    expect(await screen.findByRole("button", { name: /org\/model-52/ })).toBeInTheDocument();
    expect(screen.getByText(t.add.resultCount(52))).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t.add.loadMore })).not.toBeInTheDocument();
    expect(requests.map((request) => request.url.search)).toEqual([
      "?q=tiny&limit=50",
      "?q=tiny&limit=50&offset=50",
    ]);
  });

  it("keeps loaded results when loading more fails and lets Retry append them", async () => {
    let failMore = true;
    mockApi({
      "GET /api/hub/search?q=tiny&limit=50": () =>
        jsonResponse({ models: [searchModel({ repo_id: "org/first" })], has_more: true }),
      "GET /api/hub/search?q=tiny&limit=50&offset=1": () =>
        failMore
          ? errorResponse(500, "hub-down", true)
          : jsonResponse({ models: [searchModel({ repo_id: "org/second" })], has_more: false }),
    });

    renderAdd("tiny");
    expect(await screen.findByRole("button", { name: /org\/first/ })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: t.add.loadMore }));
    expect(await screen.findByText(t.errors.byCode.internal_server_error)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /org\/first/ })).toBeInTheDocument();

    failMore = false;
    fireEvent.click(screen.getByRole("button", { name: t.states.retry }));
    expect(await screen.findByRole("button", { name: /org\/second/ })).toBeInTheDocument();
    expect(screen.queryByText(t.errors.byCode.internal_server_error)).not.toBeInTheDocument();
  });

  it("shows each result's task once, as a pill, and adds no dot for the small screen", async () => {
    mockApi(
      searchHandler([
        searchModel({ repo_id: "org/chat", pipeline_tag: "text-generation" }),
        searchModel({ repo_id: "org/vision", pipeline_tag: "image-classification" }),
        searchModel({ repo_id: "org/plain" }),
      ]),
    );
    renderAdd("tiny");
    await screen.findByRole("button", { name: /org\/plain/ });

    // One pill per result that has a task, and none for the one without. The
    // stylesheet hides the pill below 800px; nothing stands in for it.
    const pills = document.querySelectorAll(".hub-tag--task");
    expect(pills).toHaveLength(2);
    expect(pills[0]).toHaveTextContent("text-generation");
    expect(pills[1]).toHaveTextContent("image-classification");
    expect(document.querySelector(".task-dot")).toBeNull();
    expect(document.querySelector(".search-result-task")).toBeNull();
  });

  it("names each task in the Task filter in a colour of its own, with the list plain", async () => {
    const models = [
      searchModel({ repo_id: "org/chat", pipeline_tag: "text-generation" }),
      searchModel({ repo_id: "org/vision", pipeline_tag: "image-classification" }),
      searchModel({ repo_id: "org/plain" }),
    ];
    mockApi(searchHandler(models));
    renderAdd("tiny");
    await screen.findByRole("button", { name: /org\/plain/ });

    const filter = screen.getByRole("combobox", { name: t.add.filters.task });
    const hues = taskHues(models);

    for (const task of ["text-generation", "image-classification"]) {
      const option = within(filter).getByRole("option", { name: task });
      expect(option).toHaveClass("task-option");
      expect(option.style.getPropertyValue("--task-hue")).toBe(String(hues.get(task)));
    }
    // Two tasks, two colours.
    expect(new Set([...hues.values()]).size).toBe(2);
    // "All" and "None" are not tasks and carry no colour.
    for (const plain of [t.add.filters.all, t.add.filters.none]) {
      const option = within(filter).getByRole("option", { name: plain });
      expect(option).not.toHaveClass("task-option");
      expect(option.style.getPropertyValue("--task-hue")).toBe("");
    }
    // Only the filter's options carry a task colour: nothing in the list does.
    const coloured = [...document.querySelectorAll<HTMLElement>("[style*='--task-hue']")];
    expect(coloured).toHaveLength(2);
    for (const element of coloured) {
      expect(element.tagName).toBe("OPTION");
      expect(filter).toContainElement(element);
    }
  });

  it("makes Search the form's primary action", () => {
    mockApi({});
    renderAdd();

    expect(screen.getByRole("button", { name: t.add.search })).toHaveClass("button--primary");
    // Clearing is not the thing the form is for.
    expect(screen.getByRole("button", { name: t.add.clearSearch })).not.toHaveClass(
      "button--primary",
    );
  });

  it("carries the date twice: relative from 800px up, and written out below", async () => {
    const lastModified = "2024-09-25T17:00:57.000Z";
    mockApi(searchHandler([searchModel({ last_modified: lastModified })]));
    renderAdd("tiny");

    // The stylesheet picks which is seen; both are in the DOM, so nothing is
    // refetched or rebuilt when the viewport changes.
    const since = await screen.findByText(formatRelativeTime(lastModified));
    const date = screen.getByText(formatDate(lastModified));
    expect(since).toHaveClass("search-result-since");
    expect(date).toHaveClass("search-result-date");
    expect(since.closest(".search-result-metric")).toBe(date.closest(".search-result-metric"));
    // Spoken once, in full, either way.
    expect(since).toHaveAttribute("aria-hidden", "true");
    expect(date).toHaveAttribute("aria-hidden", "true");
    expect(since.closest(".search-result-metric")).toHaveAccessibleName(
      t.add.updated(formatDate(lastModified)),
    );
  });
});
