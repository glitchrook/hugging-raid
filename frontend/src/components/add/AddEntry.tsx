import { useEffect, useRef } from "react";
import type { ChangeEvent, FormEvent, MouseEvent, ReactNode } from "react";
import type { HubSearchModel } from "../../api/endpoints";
import { t } from "../../i18n";
import { Button } from "../ui/Button";
import { IconButton } from "../ui/IconButton";
import { Notice } from "../ui/Notice";
import { EmptyState } from "../ui/EmptyState";
import { routeUrl } from "../../navigation";
import type { Route } from "../../navigation";
import { TextInput } from "../ui/TextInput";
import { CloseIcon, ExternalIcon, RefreshIcon, SearchIcon } from "../ui/icons";
import { HubSearchResults } from "./HubSearchResults";
import { searchedRepositoryId } from "./searchRepositoryId";

type AddEntryProps = {
  input: string;
  query: string;
  autoFocusSearch?: boolean;
  onFocused?: () => void;
  searching: boolean;
  resultCount: number | null;
  searchModels: HubSearchModel[];
  visibleModels: HubSearchModel[];
  searchError: unknown;
  hasMore: boolean;
  loadingMore: boolean;
  loadMoreError: unknown;
  onLoadMore: () => void;
  onClearFilters: () => void;
  onInput: (value: string) => void;
  onSubmit: () => void;
  onClear: () => void;
  onRetry: () => void;
  onPick: (repoId: string) => void;
  children?: ReactNode;
};

/** Search Hugging Face on demand from the route. */
export function AddEntry({
  input,
  query,
  autoFocusSearch = false,
  onFocused,
  searching,
  resultCount,
  searchModels,
  visibleModels,
  searchError,
  hasMore,
  loadingMore,
  loadMoreError,
  onLoadMore,
  onClearFilters,
  onInput,
  onSubmit,
  onClear,
  onRetry,
  onPick,
  children,
}: AddEntryProps) {
  const searchRef = useRef<HTMLInputElement | null>(null);
  const searchedQuery = query.trim();
  const noResultRepositoryId =
    !searching && searchError === null && resultCount === 0
      ? searchedRepositoryId(searchedQuery)
      : null;

  useEffect(() => {
    if (autoFocusSearch) {
      searchRef.current?.focus();
      onFocused?.();
    }
  }, [autoFocusSearch, onFocused]);

  return (
    <div className="add-entry">
      <form
        className="search-form"
        onSubmit={(event: FormEvent<HTMLFormElement>) => {
          event.preventDefault();
          onSubmit();
        }}
      >
        <span className="search-field">
          <TextInput
            ref={searchRef}
            name="q"
            aria-label={t.add.searchLabel}
            autoFocus={autoFocusSearch}
            value={input}
            onChange={(event: ChangeEvent<HTMLInputElement>) => onInput(event.target.value)}
            placeholder={t.add.searchPlaceholder}
            autoComplete="off"
          />
          <span className="add-search-actions">
            <IconButton
              icon={<SearchIcon />}
              label={t.add.search}
              variant="primary"
              type="submit"
              disabled={input.trim() === ""}
              onClick={() => searchRef.current?.focus()}
            />
            <IconButton
              icon={<CloseIcon />}
              label={t.add.clearSearch}
              type="button"
              disabled={input.trim() === "" && query === ""}
              onClick={() => {
                onClear();
                searchRef.current?.focus();
              }}
            />
          </span>
        </span>
        <p className="muted add-search-status" aria-live="polite">
          {searching && t.add.searching}
          {!searching &&
            searchError === null &&
            resultCount !== null &&
            t.add.resultCount(resultCount)}
        </p>
        {searchError !== null && (
          <Notice
            variant="danger"
            title={t.add.searchFailedTitle}
            error={searchError}
            action={
              <IconButton
                icon={<RefreshIcon />}
                label={t.states.retry}
                onClick={() => {
                  onRetry();
                  searchRef.current?.focus();
                }}
              />
            }
          />
        )}
      </form>
      {children}
      {searchModels.length > 0 &&
        (visibleModels.length > 0 ? (
          <HubSearchResults models={visibleModels} onPick={onPick} />
        ) : (
          <EmptyState
            title={t.add.filteredEmptyTitle}
            action={
              <IconButton
                icon={<CloseIcon />}
                label={t.add.clearFilters}
                variant="primary"
                onClick={onClearFilters}
              />
            }
          />
        ))}
      {loadMoreError !== null && (
        <Notice
          variant="danger"
          title={t.add.searchFailedTitle}
          error={loadMoreError}
          action={<IconButton icon={<RefreshIcon />} label={t.states.retry} onClick={onLoadMore} />}
        />
      )}
      {hasMore && searchModels.length > 0 && (
        <div className="add-load-more-row">
          <Button
            type="button"
            variant="secondary"
            className="add-load-more"
            disabled={loadingMore}
            onClick={onLoadMore}
          >
            {loadingMore ? t.add.loadingMore : t.add.loadMore}
          </Button>
        </div>
      )}
      {!searching && searchError === null && resultCount === 0 && (
        <EmptyState
          title={t.add.noResultsTitle(searchedQuery)}
          body={t.add.noResultsBody}
          action={
            noResultRepositoryId !== null ? (
              <IconButton
                icon={<ExternalIcon />}
                label={t.add.openRepository(noResultRepositoryId)}
                href={routeUrl({ name: "hub", repoId: noResultRepositoryId } satisfies Route)}
                variant="primary"
                onClick={(event: MouseEvent<HTMLAnchorElement>) => {
                  if (
                    event.button !== 0 ||
                    event.metaKey ||
                    event.ctrlKey ||
                    event.shiftKey ||
                    event.altKey
                  ) {
                    return;
                  }
                  event.preventDefault();
                  onPick(noResultRepositoryId);
                }}
              />
            ) : undefined
          }
        />
      )}
    </div>
  );
}
