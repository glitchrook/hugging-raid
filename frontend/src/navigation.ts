import { useCallback, useEffect, useState } from "react";
import { DEFAULT_SEARCH_SORT } from "./addView";
import type { SearchSort } from "./addView";
import { DEFAULT_SORT, DEFAULT_VIEW } from "./libraryView";
import type { Sort, StateFilter } from "./libraryView";

/**
 * A route as callers name it. A library route may leave its view unsaid: the
 * defaults apply, and `routeUrl` keeps them out of the hash.
 */
export type Route =
  | { name: "library"; q?: string; format?: string; state?: StateFilter; sort?: Sort }
  | { name: "add"; q?: string; sort?: SearchSort; library?: string; task?: string }
  | { name: "detail"; dirName: string }
  | { name: "hub"; repoId: string; revision?: string }
  | { name: "progress"; repoId: string };

/** The route the hash says, with a library route's view always filled in. */
export type CurrentRoute =
  | { name: "library"; q: string; format: string; state: StateFilter; sort: Sort }
  | Exclude<Route, { name: "library" }>;

/** Parse the app's hash routes. Anything unknown is the Library. */
export function parseRoute(hash: string): CurrentRoute {
  const queryStart = hash.indexOf("?");
  const hashPath = queryStart === -1 ? hash : hash.slice(0, queryStart);
  const query = queryStart === -1 ? "" : hash.slice(queryStart + 1);
  const path = hashPath.replace(/^#\/?/, "");
  const [first, ...rest] = path.split("/");
  const value = rest.length === 0 ? "" : decodeURIComponent(rest.join("/"));
  const params = new URLSearchParams(query);
  switch (first) {
    case "":
    case "library":
      return {
        name: "library",
        q: params.get("q") ?? "",
        format: formatValue(params.get("format")),
        state: stateFilter(params.get("state")),
        sort: sortValue(params.get("sort")),
      };
    case "add":
      return addRoute(params);
    case "models":
      return value ? { name: "detail", dirName: value } : defaultLibraryRoute();
    case "hub": {
      const revision = params.get("rev");
      if (value === "" || revision === null || revision === "") {
        return value === "" ? defaultLibraryRoute() : { name: "hub", repoId: value };
      }
      return { name: "hub", repoId: value, revision };
    }
    case "jobs":
      return value ? { name: "progress", repoId: value } : defaultLibraryRoute();
    default:
      return defaultLibraryRoute();
  }
}

function defaultLibraryRoute(): CurrentRoute {
  return { name: "library", ...DEFAULT_VIEW, sort: DEFAULT_SORT };
}

function stateFilter(value: string | null): StateFilter {
  return value === "complete" ||
    value === "partial" ||
    value === "in_progress" ||
    value === "incomplete"
    ? value
    : DEFAULT_VIEW.state;
}

function formatValue(value: string | null): string {
  return value === null || value === "" ? DEFAULT_VIEW.format : value;
}

function sortValue(value: string | null): Sort {
  return value === "laboratory" || value === "size" || value === "state" || value === "date"
    ? value
    : DEFAULT_SORT;
}

function addRoute(params: URLSearchParams): CurrentRoute {
  const route: Extract<Route, { name: "add" }> = { name: "add" };
  const q = params.get("q");
  if (q !== null && q !== "") {
    route.q = q;
  }
  const sort = searchSortValue(params.get("sort"));
  if (sort !== DEFAULT_SEARCH_SORT) {
    route.sort = sort;
  }
  const library = filterValue(params.get("library"));
  if (library !== "") {
    route.library = library;
  }
  const task = filterValue(params.get("task"));
  if (task !== "") {
    route.task = task;
  }
  return route;
}

function searchSortValue(value: string | null): SearchSort {
  return value === "downloads" || value === "likes" || value === "updated" || value === "created"
    ? value
    : DEFAULT_SEARCH_SORT;
}

function filterValue(value: string | null): string {
  return value === null || value === "" ? "" : value;
}

/** The real URL for a route. Dynamic values are encoded once. */
export function routeUrl(route: Route): string {
  switch (route.name) {
    case "library":
      return `#/library${libraryQuery(route)}`;
    case "add": {
      return `#/add${addQuery(route)}`;
    }
    case "detail":
      return `#/models/${encodeURIComponent(route.dirName)}`;
    case "hub": {
      const query =
        route.revision === undefined || route.revision === ""
          ? ""
          : `?${new URLSearchParams({ rev: route.revision }).toString()}`;
      return `#/hub/${encodeRepoId(route.repoId)}${query}`;
    }
    case "progress":
      return `#/jobs/${encodeURIComponent(route.repoId)}`;
  }
}

function encodeRepoId(repoId: string): string {
  return repoId
    .split("/")
    .map((part) => encodeURIComponent(part))
    .join("/");
}

function libraryQuery(route: Extract<Route, { name: "library" }>): string {
  const params = new URLSearchParams();
  const q = route.q ?? DEFAULT_VIEW.q;
  const format = route.format ?? DEFAULT_VIEW.format;
  const state = route.state ?? DEFAULT_VIEW.state;
  const sort = route.sort ?? DEFAULT_SORT;
  if (q !== "") {
    params.set("q", q);
  }
  if (format !== "" && format !== DEFAULT_VIEW.format) {
    params.set("format", format);
  }
  if (state !== DEFAULT_VIEW.state) {
    params.set("state", state);
  }
  if (sort !== DEFAULT_SORT) {
    params.set("sort", sort);
  }
  const query = params.toString();
  return query === "" ? "" : `?${query}`;
}

function addQuery(route: Extract<Route, { name: "add" }>): string {
  const params = new URLSearchParams();
  const q = route.q ?? "";
  const sort = route.sort ?? DEFAULT_SEARCH_SORT;
  const library = route.library ?? "";
  const task = route.task ?? "";
  if (q !== "") {
    params.set("q", q);
  }
  if (sort !== DEFAULT_SEARCH_SORT) {
    params.set("sort", sort);
  }
  if (library !== "") {
    params.set("library", library);
  }
  if (task !== "") {
    params.set("task", task);
  }
  const query = params.toString();
  return query === "" ? "" : `?${query}`;
}

/** The current route, updating on every hash change. */
export function useRoute(): CurrentRoute {
  const [route, setRoute] = useState<CurrentRoute>(() => parseRoute(window.location.hash));

  useEffect(() => {
    const onHashChange = () => {
      setRoute(parseRoute(window.location.hash));
    };
    window.addEventListener("hashchange", onHashChange);
    return () => {
      window.removeEventListener("hashchange", onHashChange);
    };
  }, []);

  return route;
}

/** Navigate by changing the hash, which also creates a browser history entry. */
export function useNavigate(): (route: Route) => void {
  return useCallback((route: Route) => {
    const url = routeUrl(route);
    if (window.location.hash !== url) {
      window.location.hash = url;
    }
  }, []);
}
