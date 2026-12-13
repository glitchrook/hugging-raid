import { useCallback, useMemo, useRef, useState } from "react";
import { searchHub } from "../../api/endpoints";
import type { HubSearchModel } from "../../api/endpoints";
import { useAsync } from "../../hooks/useAsync";
import type { Route } from "../../navigation";

type HubSearchResult = {
  query: string;
  models: HubSearchModel[];
  hasMore: boolean;
  error: unknown;
};

type MoreState = {
  forQuery: string;
  extraModels: HubSearchModel[];
  fetchedCount: number;
  hasMore: boolean;
  loading: boolean;
  error: unknown;
};

export type AddFlow = ReturnType<typeof useAddFlow>;

/** The Add flow's route-driven search; the model itself loads on its own route. */
export function useAddFlow(routeQuery: string | undefined, onNavigate: (route: Route) => void) {
  const [draft, setDraft] = useState(() => ({
    forQuery: routeQuery,
    value: routeQuery ?? "",
  }));
  const [moreState, setMoreState] = useState<MoreState | null>(null);
  const moreRequestId = useRef(0);
  const query = routeQuery ?? "";
  const searchedQuery = query.trim();
  const input = draft.forQuery === routeQuery ? draft.value : query;

  const searchLoader = useCallback(async (): Promise<HubSearchResult> => {
    if (searchedQuery === "") {
      return { query: searchedQuery, models: [], hasMore: false, error: null };
    }
    try {
      const result = await searchHub(searchedQuery);
      return {
        query: searchedQuery,
        models: result.models,
        hasMore: result.has_more === true,
        error: null,
      };
    } catch (error) {
      return { query: searchedQuery, models: [], hasMore: false, error };
    }
  }, [searchedQuery]);
  const searchResult = useAsync(searchLoader, searchedQuery);
  const currentResult = searchResult.data?.query === searchedQuery ? searchResult.data : null;
  const searching = searchedQuery !== "" && (currentResult === null || searchResult.loading);
  const searchError = currentResult !== null && !searchResult.loading ? currentResult.error : null;
  const baseModels = useMemo(
    () => (currentResult !== null && !searchResult.loading ? currentResult.models : []),
    [currentResult, searchResult.loading],
  );
  const baseHasMore =
    currentResult !== null && !searchResult.loading ? currentResult.hasMore : false;
  const activeMore = moreState !== null && moreState.forQuery === searchedQuery ? moreState : null;

  const searchModels = useMemo(() => {
    if (activeMore === null || activeMore.extraModels.length === 0) {
      return baseModels;
    }
    return mergeUnique(baseModels, activeMore.extraModels);
  }, [activeMore, baseModels]);

  const hasMore = activeMore !== null ? activeMore.hasMore : baseHasMore;
  const loadingMore = activeMore?.loading === true;
  const loadMoreError = activeMore?.error ?? null;

  const loadMore = useCallback(() => {
    if (searchedQuery === "" || searching || loadingMore || !hasMore) {
      return;
    }
    const offset = baseModels.length + (activeMore?.fetchedCount ?? 0);
    const requestId = moreRequestId.current + 1;
    moreRequestId.current = requestId;
    setMoreState({
      forQuery: searchedQuery,
      extraModels: activeMore?.extraModels ?? [],
      fetchedCount: activeMore?.fetchedCount ?? 0,
      hasMore,
      loading: true,
      error: null,
    });
    void (async () => {
      try {
        const result = await searchHub(searchedQuery, offset);
        if (moreRequestId.current !== requestId) {
          return;
        }
        setMoreState((current) => {
          const existing = current !== null && current.forQuery === searchedQuery ? current : null;
          return {
            forQuery: searchedQuery,
            extraModels: mergeUnique(existing?.extraModels ?? [], result.models),
            fetchedCount: (existing?.fetchedCount ?? 0) + result.models.length,
            hasMore: result.has_more === true && result.models.length > 0,
            loading: false,
            error: null,
          };
        });
      } catch (error) {
        if (moreRequestId.current !== requestId) {
          return;
        }
        setMoreState((current) => {
          const existing = current !== null && current.forQuery === searchedQuery ? current : null;
          return {
            forQuery: searchedQuery,
            extraModels: existing?.extraModels ?? [],
            fetchedCount: existing?.fetchedCount ?? 0,
            hasMore: existing?.hasMore ?? hasMore,
            loading: false,
            error,
          };
        });
      }
    })();
  }, [activeMore, baseModels.length, hasMore, loadingMore, searchedQuery, searching]);

  const setInput = useCallback(
    (value: string) => setDraft({ forQuery: routeQuery, value }),
    [routeQuery],
  );
  const submit = useCallback(() => {
    moreRequestId.current += 1;
    setMoreState(null);
    onNavigate({ name: "add", q: input.trim() });
  }, [input, onNavigate]);

  const clear = useCallback(() => {
    moreRequestId.current += 1;
    setMoreState(null);
    setInput("");
    onNavigate({ name: "add" });
  }, [onNavigate, setInput]);

  return {
    input,
    query,
    searchModels,
    searching,
    searchError,
    hasMore,
    loadingMore,
    loadMoreError,
    loadMore,
    resultCount:
      searchedQuery !== "" && !searching && searchError === null ? searchModels.length : null,
    submit,
    clear,
    retrySearch: searchResult.reload,
    setInput,
  };
}

function mergeUnique(existing: HubSearchModel[], incoming: HubSearchModel[]): HubSearchModel[] {
  if (incoming.length === 0) {
    return existing;
  }
  const seen = new Set(existing.map((model) => model.repo_id));
  const appended = incoming.filter((model) => {
    if (seen.has(model.repo_id)) {
      return false;
    }
    seen.add(model.repo_id);
    return true;
  });
  return appended.length === 0 ? existing : [...existing, ...appended];
}
