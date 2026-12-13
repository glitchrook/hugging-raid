import type { ModelCard } from "./api/endpoints";
import { displayModelState, splitModelName } from "./components/library/modelView";
import type { DisplayModelState } from "./components/library/modelView";

export type StateFilter = "all" | "complete" | "partial" | "in_progress" | "incomplete";
export type Sort = "name" | "laboratory" | "size" | "state" | "date";
export type SortDirection = "asc" | "desc";

export type LibraryView = {
  q: string;
  format: string;
  state: StateFilter;
};

export const DEFAULT_VIEW: LibraryView = { q: "", format: "all", state: "all" };
export const DEFAULT_SORT: Sort = "name";

export function defaultSortDirection(sort: Sort): SortDirection {
  return sort === "size" || sort === "date" ? "desc" : "asc";
}

export function filterModels(models: ModelCard[], view: LibraryView): ModelCard[] {
  const terms = view.q
    .trim()
    .split(/\s+/)
    .filter((term) => term !== "");
  return models.filter((model) => {
    const matchesTerms =
      terms.length === 0 ||
      terms.every((term) => {
        const needle = term.toLowerCase();
        return searchValues(model).some((value) => value.toLowerCase().includes(needle));
      });
    const matchesFormat =
      view.format === "all" ||
      (view.format === "unknown"
        ? (model.format ?? []).length === 0
        : (model.format ?? []).includes(view.format));
    const matchesState = view.state === "all" || displayModelState(model) === view.state;
    return matchesTerms && matchesFormat && matchesState;
  });
}

function searchValues(model: ModelCard): string[] {
  return [
    ...(model.repo_id !== null && model.repo_id !== undefined ? [model.repo_id] : []),
    ...(model.format ?? []),
    ...(model.quantization ?? []),
    ...(model.runtime ?? []),
    ...(model.tags ?? []),
  ];
}

export function sortModels(
  models: ModelCard[],
  sort: Sort,
  direction: SortDirection = defaultSortDirection(sort),
): ModelCard[] {
  const sorted = [...models];
  const factor = direction === "asc" ? 1 : -1;
  sorted.sort((left, right) => {
    const primary = primaryCompare(left, right, sort, factor);
    return primary !== 0 ? primary : compareNames(left, right);
  });
  return sorted;
}

function primaryCompare(left: ModelCard, right: ModelCard, sort: Sort, factor: 1 | -1): number {
  if (sort === "name") {
    return compareNames(left, right) * factor;
  }
  if (sort === "laboratory") {
    const leftLab = splitModelName(left.repo_id, left.dir_name).laboratory;
    const rightLab = splitModelName(right.repo_id, right.dir_name).laboratory;
    if (leftLab === null && rightLab === null) {
      return 0;
    }
    if (leftLab === null) {
      return 1;
    }
    if (rightLab === null) {
      return -1;
    }
    return leftLab.localeCompare(rightLab) * factor;
  }
  if (sort === "size") {
    return ((left.total_size ?? 0) - (right.total_size ?? 0)) * factor;
  }
  if (sort === "state") {
    return (stateOrder(displayModelState(left)) - stateOrder(displayModelState(right))) * factor;
  }
  return (timestamp(left.archived_at) - timestamp(right.archived_at)) * factor;
}

function compareNames(left: ModelCard, right: ModelCard): number {
  const leftId = splitModelName(left.repo_id, left.dir_name);
  const rightId = splitModelName(right.repo_id, right.dir_name);
  const byModel = leftId.modelName.localeCompare(rightId.modelName);
  if (byModel !== 0) {
    return byModel;
  }
  return (leftId.laboratory ?? "").localeCompare(rightId.laboratory ?? "");
}

function stateOrder(state: DisplayModelState): number {
  if (state === "in_progress") {
    return 0;
  }
  if (state === "incomplete") {
    return 1;
  }
  return state === "complete" ? 2 : 3;
}

function timestamp(value: string | null | undefined): number {
  if (value === null || value === undefined) {
    return 0;
  }
  const time = Date.parse(value);
  return Number.isNaN(time) ? 0 : time;
}
