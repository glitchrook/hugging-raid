import { describe, expect, it } from "vitest";
import type { HubSearchModel } from "./api/endpoints";
import {
  DEFAULT_SEARCH_FILTERS,
  DEFAULT_SEARCH_SORT,
  NO_VALUE,
  filterResults,
  libraryOptions,
  sortResults,
  taskHueStyle,
  taskHues,
  taskOptions,
} from "./addView";
import type { SearchFilters, SearchSort } from "./addView";

function model(overrides: Partial<HubSearchModel> & { repo_id: string }): HubSearchModel {
  return {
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

function ids(models: HubSearchModel[]): string[] {
  return models.map((entry) => entry.repo_id);
}

function filters(overrides: Partial<SearchFilters> = {}): SearchFilters {
  return { ...DEFAULT_SEARCH_FILTERS, ...overrides };
}

describe("filtering Hub search results", () => {
  it("keeps every result when no filter is set", () => {
    const models = [
      model({ repo_id: "org/transformers", library_name: "transformers", pipeline_tag: "chat" }),
      model({ repo_id: "org/other" }),
    ];

    expect(ids(filterResults(models, filters()))).toEqual(ids(models));
  });

  it("filters by an exact library, including the none value", () => {
    const models = [
      model({ repo_id: "org/transformers", library_name: "transformers" }),
      model({ repo_id: "org/gguf", library_name: "gguf" }),
      model({ repo_id: "org/none" }),
      model({ repo_id: "org/empty", library_name: "" }),
    ];

    expect(ids(filterResults(models, filters({ library: "gguf" })))).toEqual(["org/gguf"]);
    expect(ids(filterResults(models, filters({ library: NO_VALUE })))).toEqual([
      "org/none",
      "org/empty",
    ]);
  });

  it("filters by an exact task, including the none value", () => {
    const models = [
      model({ repo_id: "org/chat", pipeline_tag: "text-generation" }),
      model({ repo_id: "org/vision", pipeline_tag: "image-classification" }),
      model({ repo_id: "org/none" }),
    ];

    expect(ids(filterResults(models, filters({ task: "image-classification" })))).toEqual([
      "org/vision",
    ]);
    expect(ids(filterResults(models, filters({ task: NO_VALUE })))).toEqual(["org/none"]);
  });

  it("combines both filters", () => {
    const models = [
      model({
        repo_id: "org/both",
        library_name: "transformers",
        pipeline_tag: "text-generation",
      }),
      model({ repo_id: "org/library-only", library_name: "transformers" }),
      model({ repo_id: "org/task-only", pipeline_tag: "text-generation" }),
    ];

    const result = filterResults(
      models,
      filters({ library: "transformers", task: "text-generation" }),
    );

    expect(ids(result)).toEqual(["org/both"]);
  });

  it("never mutates the input array", () => {
    const models = [
      model({ repo_id: "org/one", library_name: "transformers", downloads: 1 }),
      model({ repo_id: "org/two", library_name: "gguf", downloads: 2 }),
    ];

    filterResults(models, filters({ library: "gguf" }));
    sortResults(models, "downloads");

    expect(ids(models)).toEqual(["org/one", "org/two"]);
  });
});

describe("sorting Hub search results", () => {
  it("keeps the Hub's order for relevance", () => {
    const models = [
      model({ repo_id: "org/second", downloads: 2 }),
      model({ repo_id: "org/first", downloads: 1 }),
    ];

    expect(ids(sortResults(models, "relevance"))).toEqual(["org/second", "org/first"]);
  });

  it.each([
    ["downloads", "downloads"],
    ["likes", "likes"],
  ])("sorts by %s, descending, with missing values last and ids breaking ties", (sort, field) => {
    const models = [
      model({ repo_id: "org/missing" }),
      model({ repo_id: "org/low", [field]: 1 }),
      model({ repo_id: "org/high", [field]: 3 }),
      model({ repo_id: "org/a-tie", [field]: 2 }),
      model({ repo_id: "org/b-tie", [field]: 2 }),
    ];

    expect(ids(sortResults(models, sort as SearchSort))).toEqual([
      "org/high",
      "org/a-tie",
      "org/b-tie",
      "org/low",
      "org/missing",
    ]);
  });

  it.each([
    ["updated", "last_modified"],
    ["created", "created_at"],
  ])("sorts by %s, newest first, with missing values last and ids breaking ties", (sort, field) => {
    const models = [
      model({ repo_id: "org/missing" }),
      model({ repo_id: "org/old", [field]: "2024-01-01T00:00:00.000Z" }),
      model({ repo_id: "org/new", [field]: "2026-01-01T00:00:00.000Z" }),
      model({ repo_id: "org/a-tie", [field]: "2025-01-01T00:00:00.000Z" }),
      model({ repo_id: "org/b-tie", [field]: "2025-01-01T00:00:00.000Z" }),
    ];

    expect(ids(sortResults(models, sort as SearchSort))).toEqual([
      "org/new",
      "org/a-tie",
      "org/b-tie",
      "org/old",
      "org/missing",
    ]);
  });

  it("treats an unparsable timestamp as missing", () => {
    const models = [
      model({ repo_id: "org/broken", last_modified: "not-a-date" }),
      model({ repo_id: "org/value", last_modified: "2025-01-01T00:00:00.000Z" }),
    ];

    expect(ids(sortResults(models, "updated"))).toEqual(["org/value", "org/broken"]);
  });

  it("exports the route's defaults", () => {
    expect(DEFAULT_SEARCH_SORT satisfies SearchSort).toBe("relevance");
    expect(DEFAULT_SEARCH_FILTERS).toEqual({ library: "", task: "" });
  });
});

describe("Hub search result options", () => {
  it("lists the distinct libraries, sorted, with none only when it is present", () => {
    const models = [
      model({ repo_id: "org/transformers", library_name: "transformers" }),
      model({ repo_id: "org/again", library_name: "transformers" }),
      model({ repo_id: "org/mlx", library_name: "mlx" }),
      model({ repo_id: "org/none" }),
    ];

    expect(libraryOptions(models)).toEqual([NO_VALUE, "mlx", "transformers"]);
    expect(
      libraryOptions([model({ repo_id: "org/transformers", library_name: "transformers" })]),
    ).toEqual(["transformers"]);
  });

  it("lists the distinct tasks, sorted, with none only when it is present", () => {
    const models = [
      model({ repo_id: "org/chat", pipeline_tag: "text-generation" }),
      model({ repo_id: "org/again", pipeline_tag: "text-generation" }),
      model({ repo_id: "org/vision", pipeline_tag: "image-classification" }),
      model({ repo_id: "org/none" }),
    ];

    expect(taskOptions(models)).toEqual([NO_VALUE, "image-classification", "text-generation"]);
    expect(taskOptions([model({ repo_id: "org/chat", pipeline_tag: "chat" })])).toEqual(["chat"]);
  });

  it("gives every task among the results a hue of its own", () => {
    const tasks = [
      "text-generation",
      "image-classification",
      "automatic-speech-recognition",
      "text-to-image",
      "token-classification",
    ];
    const models = tasks.map((task) => model({ repo_id: `org/${task}`, pipeline_tag: task }));

    const hues = taskHues(models);

    expect([...hues.keys()].sort()).toEqual([...tasks].sort());
    expect(new Set(hues.values()).size).toBe(tasks.length);
    for (const hue of hues.values()) {
      expect(Number.isInteger(hue)).toBe(true);
      expect(hue).toBeGreaterThanOrEqual(0);
      expect(hue).toBeLessThan(360);
    }
  });

  it("keeps a task's hue when More appends further results, and never reuses one", () => {
    const first = [
      model({ repo_id: "org/chat", pipeline_tag: "text-generation" }),
      model({ repo_id: "org/vision", pipeline_tag: "image-classification" }),
    ];
    const appended = [
      ...first,
      model({ repo_id: "org/speech", pipeline_tag: "automatic-speech-recognition" }),
    ];

    const before = taskHues(first);
    const after = taskHues(appended);

    expect(after.get("text-generation")).toBe(before.get("text-generation"));
    expect(after.get("image-classification")).toBe(before.get("image-classification"));
    expect(new Set(after.values()).size).toBe(3);
  });

  it("derives a lone task's hue from its name's FNV-1a hash, so every load agrees", () => {
    // Computed here, apart from the code under test.
    const fnv1a = (name: string): number => {
      let hash = 0x811c9dc5;
      for (let index = 0; index < name.length; index += 1) {
        hash ^= name.charCodeAt(index);
        hash = Math.imul(hash, 0x01000193);
      }
      return hash >>> 0;
    };
    const lone = [model({ repo_id: "org/chat", pipeline_tag: "text-generation" })];

    const hue = taskHues(lone).get("text-generation");

    expect(hue).toBe(fnv1a("text-generation") % 360);
    // A different task name starts from its own hash, not this one's.
    const other = taskHues([
      model({ repo_id: "org/vision", pipeline_tag: "image-classification" }),
    ]);
    expect(other.get("image-classification")).toBe(fnv1a("image-classification") % 360);
    expect(other.get("image-classification")).not.toBe(hue);
  });

  it("has a hue for each of 360 tasks, and repeats one only beyond that", () => {
    const many = Array.from({ length: 360 }, (_, index) =>
      model({ repo_id: `org/task-${index}`, pipeline_tag: `task-${index}` }),
    );

    expect(new Set(taskHues(many).values()).size).toBe(360);
    expect(new Set(taskHues([...many.slice(0, 3), ...many]).values()).size).toBe(360);
  });

  it("skips a result without a task, and styles only a known hue", () => {
    const models = [
      model({ repo_id: "org/none" }),
      model({ repo_id: "org/blank", pipeline_tag: "" }),
      model({ repo_id: "org/chat", pipeline_tag: "text-generation" }),
    ];

    expect([...taskHues(models).keys()]).toEqual(["text-generation"]);
    expect(taskHueStyle(undefined)).toEqual({});
    expect(taskHueStyle(210)).toEqual({ "--task-hue": 210 });
  });
});
