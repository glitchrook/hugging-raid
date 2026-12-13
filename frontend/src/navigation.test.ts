import { describe, expect, it } from "vitest";
import { parseRoute, routeUrl } from "./navigation";

const libraryDefaults = {
  name: "library",
  q: "",
  format: "all",
  state: "all",
  sort: "name",
} as const;

describe("hand-written navigation", () => {
  it("parses the library and add routes", () => {
    expect(parseRoute("")).toEqual(libraryDefaults);
    expect(parseRoute("#/library")).toEqual(libraryDefaults);
    expect(parseRoute("#/add")).toEqual({ name: "add" });
  });

  it("parses the library view from the hash query", () => {
    expect(parseRoute("#/library?q=org%20model&format=gguf&state=in_progress&sort=size")).toEqual({
      name: "library",
      q: "org model",
      format: "gguf",
      state: "in_progress",
      sort: "size",
    });
    expect(parseRoute("#/library?sort=laboratory")).toEqual({
      ...libraryDefaults,
      sort: "laboratory",
    });
  });

  it("falls back to the defaults for missing, empty and unknown values", () => {
    expect(parseRoute("#/library?format=&state=nonsense&sort=newest")).toEqual(libraryDefaults);
    expect(parseRoute("#/library?q=&format=all&state=all&sort=name")).toEqual(libraryDefaults);
  });

  it("writes a canonical library route and omits default view values", () => {
    expect(routeUrl({ ...libraryDefaults })).toBe("#/library");
    expect(
      routeUrl({
        name: "library",
        q: "org model",
        format: "gguf",
        state: "in_progress",
        sort: "size",
      }),
    ).toBe("#/library?q=org+model&format=gguf&state=in_progress&sort=size");
  });

  it("round-trips the partial state filter", () => {
    const route = {
      name: "library",
      q: "",
      format: "all",
      state: "partial",
      sort: "name",
    } as const;

    const url = routeUrl(route);
    expect(url).toBe("#/library?state=partial");
    expect(parseRoute(url)).toEqual(route);
  });

  it("round-trips every library view value and a canonical hash", () => {
    const route = {
      name: "library",
      q: "org model & tags",
      format: "gguf",
      state: "incomplete",
      sort: "date",
    } as const;
    const url = routeUrl(route);

    expect(url).toBe("#/library?q=org+model+%26+tags&format=gguf&state=incomplete&sort=date");
    expect(parseRoute(url)).toEqual(route);
    expect(routeUrl(parseRoute("#/library"))).toBe("#/library");
  });

  it("parses and writes an optional Add query", () => {
    expect(parseRoute("#/add?q=org%20model")).toEqual({ name: "add", q: "org model" });
    expect(routeUrl({ name: "add", q: "org model" })).toBe("#/add?q=org+model");
    expect(routeUrl({ name: "add" })).toBe("#/add");
    expect(routeUrl({ name: "add", q: "" })).toBe("#/add");
  });

  it("parses the Add view from the hash query", () => {
    expect(parseRoute("#/add?q=tiny&sort=downloads&library=gguf&task=text-generation")).toEqual({
      name: "add",
      q: "tiny",
      sort: "downloads",
      library: "gguf",
      task: "text-generation",
    });
  });

  it("falls back to the Add defaults for missing, empty and unknown values", () => {
    expect(parseRoute("#/add?q=tiny&sort=nonsense&library=&task=")).toEqual({
      name: "add",
      q: "tiny",
    });
    expect(parseRoute("#/add?q=tiny&sort=relevance&library=gguf&task=text-generation")).toEqual({
      name: "add",
      q: "tiny",
      library: "gguf",
      task: "text-generation",
    });
  });

  it("writes a canonical Add route and omits default view values", () => {
    expect(routeUrl({ name: "add", q: "tiny", sort: "relevance", library: "", task: "" })).toBe(
      "#/add?q=tiny",
    );
    expect(
      routeUrl({
        name: "add",
        q: "tiny",
        sort: "created",
        library: "gguf",
        task: "text-generation",
      }),
    ).toBe("#/add?q=tiny&sort=created&library=gguf&task=text-generation");
  });

  it("round-trips an Add route with a slash in its repository-id-like query", () => {
    const route = { name: "add", q: "org/model", sort: "likes" } as const;
    const url = routeUrl(route);

    expect(url).toBe("#/add?q=org%2Fmodel&sort=likes");
    expect(parseRoute(url)).toEqual(route);
    expect(parseRoute("#/add?q=org%2Fmodel&sort=likes")).toEqual(route);
  });

  it("encodes and decodes detail and progress identifiers", () => {
    const url = routeUrl({ name: "progress", repoId: "org/model" });
    expect(url).toBe("#/jobs/org%2Fmodel");
    expect(parseRoute(url)).toEqual({ name: "progress", repoId: "org/model" });

    const detail = routeUrl({ name: "detail", dirName: "org--model" });
    expect(parseRoute(detail)).toEqual({ name: "detail", dirName: "org--model" });
  });

  it("writes a readable Hub route and round-trips its repository id", () => {
    const route = { name: "hub", repoId: "meta-llama/Llama-3.1-8B-Instruct" } as const;
    const url = routeUrl(route);

    expect(url).toBe("#/hub/meta-llama/Llama-3.1-8B-Instruct");
    expect(parseRoute(url)).toEqual(route);
    expect(parseRoute("#/hub/meta-llama/Llama-3.1-8B-Instruct")).toEqual(route);
    expect(routeUrl({ ...route, revision: "main" })).toBe(
      "#/hub/meta-llama/Llama-3.1-8B-Instruct?rev=main",
    );
    expect(parseRoute("#/hub/meta-llama%2FLlama-3.1-8B-Instruct?rev=main")).toEqual({
      ...route,
      revision: "main",
    });
    expect(parseRoute("#/hub/meta-llama/Llama-3.1-8B-Instruct?rev=main")).toEqual({
      ...route,
      revision: "main",
    });
    expect(routeUrl({ name: "hub", repoId: "model" })).toBe("#/hub/model");
    expect(routeUrl({ name: "hub", repoId: "org/a b+c" })).toBe("#/hub/org/a%20b%2Bc");
    expect(parseRoute("#/hub/org/a%20b%2Bc")).toEqual({ name: "hub", repoId: "org/a b+c" });
    expect(parseRoute("#/hub/")).toEqual(libraryDefaults);
  });

  it("falls back to the library for an unknown route, including the old settings route", () => {
    expect(parseRoute("#/nonsense")).toEqual(libraryDefaults);
    expect(parseRoute("#/settings")).toEqual(libraryDefaults);
  });
});
