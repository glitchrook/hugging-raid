import type { CSSProperties } from "react";
import type { HubSearchModel } from "./api/endpoints";

export type SearchSort = "relevance" | "downloads" | "likes" | "updated" | "created";
export type SearchFilters = {
  library: string;
  task: string;
};

export const DEFAULT_SEARCH_SORT: SearchSort = "relevance";
export const DEFAULT_SEARCH_FILTERS: SearchFilters = { library: "", task: "" };
export const NO_VALUE: string = "none";

/** Coprime with 360, so stepping by it visits every hue before repeating. */
const HUE_STEP = 137;

/** Filter the Hub's answer in the browser; the request itself never changes. */
export function filterResults(models: HubSearchModel[], filters: SearchFilters): HubSearchModel[] {
  return models.filter(
    (model) =>
      (filters.library === "" || matchesOption(filters.library, model.library_name)) &&
      (filters.task === "" || matchesOption(filters.task, model.pipeline_tag)),
  );
}

/** Sort the Hub's answer; relevance keeps the order the Hub chose. */
export function sortResults(models: HubSearchModel[], sort: SearchSort): HubSearchModel[] {
  if (sort === "relevance") {
    return [...models];
  }
  const sorted = [...models];
  sorted.sort((left, right) => {
    const primary = primaryCompare(left, right, sort);
    return primary !== 0 ? primary : compareIds(left, right);
  });
  return sorted;
}

/** The libraries in this answer, with `none` only when a result has no value. */
export function libraryOptions(models: HubSearchModel[]): string[] {
  return optionValues(models, (model) => model.library_name);
}

/** The tasks in this answer, with `none` only when a result has no value. */
export function taskOptions(models: HubSearchModel[]): string[] {
  return optionValues(models, (model) => model.pipeline_tag);
}

/**
 * One hue (0 to 359) per task among *models*, so that on a small screen each
 * task's dot has a colour of its own and two tasks never share one.
 *
 * A task starts at the hue its name hashes to; if that is already taken, it
 * steps on until it finds a free one. Tasks are served in the order they were
 * loaded, so a task keeps its colour when "More" appends further results, and
 * two tasks only ever meet the same hue when more than 360 are on screen.
 */
export function taskHues(models: HubSearchModel[]): ReadonlyMap<string, number> {
  const hues = new Map<string, number>();
  const taken = new Set<number>();
  for (const model of models) {
    const task = model.pipeline_tag;
    if (task === null || task === undefined || task === "" || hues.has(task)) {
      continue;
    }
    let hue = nameHash(task) % 360;
    while (taken.has(hue)) {
      hue = (hue + HUE_STEP) % 360;
    }
    taken.add(hue);
    hues.set(task, hue);
  }
  return hues;
}

/** The custom property that colours one task's dot and dropdown entry. */
export function taskHueStyle(hue: number | undefined): CSSProperties {
  // A custom property is not in React's typed style map.
  return hue === undefined ? {} : ({ "--task-hue": hue } as CSSProperties);
}

/** FNV-1a, 32 bits: the same name always hashes to the same hue. */
function nameHash(name: string): number {
  let hash = 0x811c9dc5;
  for (let index = 0; index < name.length; index += 1) {
    hash ^= name.charCodeAt(index);
    hash = Math.imul(hash, 0x01000193);
  }
  return hash >>> 0;
}

function primaryCompare(
  left: HubSearchModel,
  right: HubSearchModel,
  sort: Exclude<SearchSort, "relevance">,
): number {
  if (sort === "downloads") {
    return descendingNumber(left.downloads, right.downloads);
  }
  if (sort === "likes") {
    return descendingNumber(left.likes, right.likes);
  }
  return descendingTimestamp(
    sort === "updated" ? left.last_modified : left.created_at,
    sort === "updated" ? right.last_modified : right.created_at,
  );
}

function descendingNumber(left: number | null | undefined, right: number | null | undefined) {
  if (isMissing(left)) {
    return isMissing(right) ? 0 : 1;
  }
  if (isMissing(right)) {
    return -1;
  }
  return right - left;
}

function descendingTimestamp(left: string | null | undefined, right: string | null | undefined) {
  const leftTime = timestamp(left);
  const rightTime = timestamp(right);
  if (leftTime === null) {
    return rightTime === null ? 0 : 1;
  }
  if (rightTime === null) {
    return -1;
  }
  return rightTime - leftTime;
}

function timestamp(value: string | null | undefined): number | null {
  if (value === null || value === undefined || value === "") {
    return null;
  }
  const time = Date.parse(value);
  return Number.isNaN(time) ? null : time;
}

function isMissing(value: number | null | undefined): value is null | undefined {
  return value === null || value === undefined;
}

function compareIds(left: HubSearchModel, right: HubSearchModel): number {
  return left.repo_id.localeCompare(right.repo_id);
}

function matchesOption(value: string, modelValue: string | null | undefined): boolean {
  if (value === NO_VALUE) {
    return modelValue === null || modelValue === undefined || modelValue === "";
  }
  return modelValue === value;
}

function optionValues(
  models: HubSearchModel[],
  value: (model: HubSearchModel) => string | null | undefined,
): string[] {
  const options = new Set<string>();
  let hasNone = false;
  for (const model of models) {
    const option = value(model);
    if (option === null || option === undefined || option === "") {
      hasNone = true;
    } else {
      options.add(option);
    }
  }
  const sorted = [...options].sort((left, right) => left.localeCompare(right));
  return hasNone ? [NO_VALUE, ...sorted] : sorted;
}
