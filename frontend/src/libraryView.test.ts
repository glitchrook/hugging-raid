import { describe, expect, it } from "vitest";
import type { ModelCard } from "./api/endpoints";
import { DEFAULT_SORT, DEFAULT_VIEW, filterModels, sortModels } from "./libraryView";
import type { LibraryView, Sort } from "./libraryView";

function model(overrides: Partial<Omit<ModelCard, "repo_id">> & { repo_id: string }): ModelCard {
  const { repo_id, ...rest } = overrides;
  return {
    archived_at: "2026-11-25T10:00:00Z",
    dir_name: repo_id.replace("/", "--"),
    format: ["gguf"],
    license: "apache-2.0",
    parameter_count: 1_000_000_000,
    partial: false,
    quantization: ["q4_k_m"],
    repo_id,
    requested_revision: "main",
    revision: "1234567890abcdef1234567890abcdef12345678",
    runtime: ["llama.cpp"],
    state: "complete",
    tags: ["text-generation"],
    total_size: 1_000,
    ...rest,
  };
}

function names(models: ModelCard[]): string[] {
  return models.map((entry) => entry.repo_id ?? entry.dir_name);
}

function view(overrides: Partial<LibraryView> = {}): LibraryView {
  return { ...DEFAULT_VIEW, ...overrides };
}

describe("filtering the library", () => {
  it("requires every space-separated term, case-insensitively", () => {
    const models = [
      model({ repo_id: "org/matched", tags: ["Text Generation"], quantization: ["Q4_K_M"] }),
      model({ repo_id: "org/only-one", tags: ["text-generation"] }),
      model({ repo_id: "org/only-other", quantization: ["q4_k_m"] }),
    ];

    const result = filterModels(models, view({ q: "matched TEXT q4" }));

    expect(names(result)).toEqual(["org/matched"]);
  });

  it("matches a term in the repository id, format, quantization, runtime or tags", () => {
    const axes = [
      model({ repo_id: "axis/repo-id" }),
      model({ repo_id: "axis/format", format: ["safetensors"] }),
      model({ repo_id: "axis/quantization", quantization: ["nvfp4"] }),
      model({ repo_id: "axis/runtime", runtime: ["mlx"] }),
      model({ repo_id: "axis/tags", tags: ["tagged"] }),
    ];

    for (const axis of axes) {
      expect(names(filterModels([axis], view({ q: "axis" })))).toEqual([axis.repo_id]);
    }
  });

  it("filters by format, including unknown and an exact non-all value", () => {
    const models = [
      model({ repo_id: "org/gguf", format: ["gguf"] }),
      model({ repo_id: "org/safetensors", format: ["safetensors"] }),
      model({ repo_id: "org/both", format: ["gguf", "safetensors"] }),
      model({ repo_id: "org/unknown", format: [] }),
    ];

    expect(names(filterModels(models, view()))).toEqual(names(models));
    expect(names(filterModels(models, view({ format: "safetensors" })))).toEqual([
      "org/safetensors",
      "org/both",
    ]);
    expect(names(filterModels(models, view({ format: "unknown" })))).toEqual(["org/unknown"]);
    expect(names(filterModels(models, view({ format: "gguf-quantised" })))).toEqual([]);
  });

  it("filters by state", () => {
    const models = [
      model({ repo_id: "org/complete", state: "complete" }),
      model({ repo_id: "org/partial", state: "complete", partial: true }),
      model({ repo_id: "org/in-progress", state: "in_progress" }),
      model({ repo_id: "org/incomplete", state: "incomplete" }),
    ];

    expect(names(filterModels(models, view({ state: "in_progress" })))).toEqual([
      "org/in-progress",
    ]);
    expect(names(filterModels(models, view({ state: "incomplete" })))).toEqual(["org/incomplete"]);
    expect(names(filterModels(models, view({ state: "complete" })))).toEqual(["org/complete"]);
    expect(names(filterModels(models, view({ state: "partial" })))).toEqual(["org/partial"]);
    expect(names(filterModels(models, view()))).toEqual(names(models));
  });
});

describe("sorting the library", () => {
  it("sorts by name with locale comparison and a name tie-break", () => {
    const models = [
      model({ repo_id: "org/zebra", total_size: 2, archived_at: "2026-11-25T10:00:00Z" }),
      model({ repo_id: "org/alpha", total_size: 1, archived_at: "2026-11-24T10:00:00Z" }),
      model({ repo_id: "org/beta", total_size: 1, state: "incomplete" }),
      model({ repo_id: "org/Ärlest", total_size: 1 }),
    ];

    expect(names(sortModels(models, "name"))).toEqual([
      "org/alpha",
      "org/Ärlest",
      "org/beta",
      "org/zebra",
    ]);
  });

  it("sorts by displayed model name first and laboratory second", () => {
    const models = [
      model({ repo_id: "alpha/zebra" }),
      model({ repo_id: "zeta/alpha" }),
      model({ repo_id: "beta/alpha" }),
    ];

    expect(names(sortModels(models, "name"))).toEqual(["beta/alpha", "zeta/alpha", "alpha/zebra"]);
    expect(names(sortModels(models, "name", "desc"))).toEqual([
      "alpha/zebra",
      "zeta/alpha",
      "beta/alpha",
    ]);
  });

  it("sorts by laboratory with unknown laboratories last", () => {
    const orphan: ModelCard = {
      ...model({ repo_id: "org/orphan" }),
      repo_id: null,
      dir_name: "aaa--orphan",
    };
    const models = [model({ repo_id: "zeta/one" }), orphan, model({ repo_id: "alpha/two" })];

    expect(names(sortModels(models, "laboratory", "asc"))).toEqual([
      "alpha/two",
      "zeta/one",
      "aaa--orphan",
    ]);
    expect(names(sortModels(models, "laboratory", "desc"))).toEqual([
      "zeta/one",
      "alpha/two",
      "aaa--orphan",
    ]);
  });

  it("sorts by size, largest first, with a name tie-break", () => {
    const models = [
      model({ repo_id: "org/small", total_size: 1 }),
      model({ repo_id: "org/large", total_size: 3 }),
      model({ repo_id: "org/a-tie", total_size: 2 }),
      model({ repo_id: "org/b-tie", total_size: 2 }),
    ];

    expect(names(sortModels(models, "size"))).toEqual([
      "org/large",
      "org/a-tie",
      "org/b-tie",
      "org/small",
    ]);
  });

  it("sorts by state in the workbench's order, with a name tie-break", () => {
    const models = [
      model({ repo_id: "org/complete-b", state: "complete" }),
      model({ repo_id: "org/incomplete-b", state: "incomplete" }),
      model({ repo_id: "org/in-progress-b", state: "in_progress" }),
      model({ repo_id: "org/complete-a", state: "complete" }),
      model({ repo_id: "org/incomplete-a", state: "incomplete" }),
      model({ repo_id: "org/in-progress-a", state: "in_progress" }),
      model({ repo_id: "org/partial", state: "complete", partial: true }),
    ];

    expect(names(sortModels(models, "state"))).toEqual([
      "org/in-progress-a",
      "org/in-progress-b",
      "org/incomplete-a",
      "org/incomplete-b",
      "org/complete-a",
      "org/complete-b",
      "org/partial",
    ]);
  });

  it("sorts by archived date, newest first, with a name tie-break", () => {
    const models = [
      model({ repo_id: "org/old", archived_at: "2026-11-24T10:00:00Z" }),
      model({ repo_id: "org/new", archived_at: "2026-11-26T10:00:00Z" }),
      model({ repo_id: "org/a-tie", archived_at: "2026-11-25T10:00:00Z" }),
      model({ repo_id: "org/b-tie", archived_at: "2026-11-25T10:00:00Z" }),
    ];

    expect(names(sortModels(models, "date"))).toEqual([
      "org/new",
      "org/a-tie",
      "org/b-tie",
      "org/old",
    ]);
  });

  it("never mutates the input array or a model in it", () => {
    const models = [
      model({ repo_id: "org/one", total_size: 2, state: "in_progress" }),
      model({ repo_id: "org/two", total_size: 1, state: "complete" }),
    ];
    const before = JSON.parse(JSON.stringify(models)) as ModelCard[];
    const inputArray = [...models];

    filterModels(inputArray, view({ q: "org", format: "gguf", state: "complete" }));
    sortModels(inputArray, "size");

    expect(inputArray.map((entry) => entry.repo_id)).toEqual(["org/one", "org/two"]);
    expect(inputArray).toEqual(before);
  });

  it("exports the defaults used by the route", () => {
    expect(DEFAULT_VIEW).toEqual({ q: "", format: "all", state: "all" });
    expect(DEFAULT_SORT satisfies Sort).toBe("name");
  });
});
