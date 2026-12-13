import { useMemo } from "react";
import {
  DEFAULT_SEARCH_FILTERS,
  DEFAULT_SEARCH_SORT,
  filterResults,
  libraryOptions,
  sortResults,
  taskHues,
  taskOptions,
} from "../addView";
import type { SearchSort } from "../addView";
import type { Route } from "../navigation";
import { t } from "../i18n";
import { AddToolbar } from "./add/AddToolbar";
import { AddEntry } from "./add/AddEntry";
import { useAddFlow } from "./add/useAddFlow";
import { IconButton } from "./ui/IconButton";
import { ChevronLeftIcon } from "./ui/icons";

type AddScreenProps = {
  query?: string;
  sort?: SearchSort;
  library?: string;
  task?: string;
  autoFocusSearch?: boolean;
  onFocused?: () => void;
  onNavigate: (route: Route) => void;
};

/** The Add screen: search the Hub on demand from its route query. */
export function AddScreen({
  query,
  sort = DEFAULT_SEARCH_SORT,
  library = DEFAULT_SEARCH_FILTERS.library,
  task = DEFAULT_SEARCH_FILTERS.task,
  autoFocusSearch = false,
  onFocused,
  onNavigate,
}: AddScreenProps) {
  const flow = useAddFlow(query, onNavigate);
  const filters = useMemo(() => ({ library, task }), [library, task]);
  const filteredModels = useMemo(
    () => filterResults(flow.searchModels, filters),
    [filters, flow.searchModels],
  );
  const visibleModels = useMemo(() => sortResults(filteredModels, sort), [filteredModels, sort]);
  const libraries = useMemo(() => libraryOptions(flow.searchModels), [flow.searchModels]);
  const tasks = useMemo(() => taskOptions(flow.searchModels), [flow.searchModels]);
  const hues = useMemo(() => taskHues(flow.searchModels), [flow.searchModels]);

  return (
    <section className="screen add-screen" aria-labelledby="add-heading">
      <div className="model-detail-header">
        <div className="model-detail-nav model-detail-nav--center">
          <IconButton
            icon={<ChevronLeftIcon />}
            label={t.detail.back}
            onClick={() => onNavigate({ name: "library" })}
          />
          <div className="model-detail-identity">
            <h2 id="add-heading">{t.add.title}</h2>
          </div>
        </div>
      </div>
      <AddEntry
        input={flow.input}
        query={flow.query}
        autoFocusSearch={autoFocusSearch}
        onFocused={onFocused}
        searching={flow.searching}
        resultCount={flow.resultCount}
        searchModels={flow.searchModels}
        visibleModels={visibleModels}
        searchError={flow.searchError}
        hasMore={flow.hasMore}
        loadingMore={flow.loadingMore}
        loadMoreError={flow.loadMoreError}
        onLoadMore={flow.loadMore}
        onClearFilters={() => onNavigate({ name: "add", q: query })}
        onInput={flow.setInput}
        onSubmit={flow.submit}
        onClear={flow.clear}
        onRetry={flow.retrySearch}
        onPick={(repoId) => onNavigate({ name: "hub", repoId })}
      >
        {flow.searchModels.length > 0 && (
          <AddToolbar
            query={query ?? ""}
            sort={sort}
            library={library}
            task={task}
            libraryOptions={libraries}
            taskOptions={tasks}
            hues={hues}
            onNavigate={onNavigate}
          />
        )}
      </AddEntry>
    </section>
  );
}
