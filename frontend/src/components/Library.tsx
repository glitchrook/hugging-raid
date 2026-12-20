import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError } from "../api/client";
import { listModels } from "../api/endpoints";
import type { ModelCard } from "../api/endpoints";
import { useAsync } from "../hooks/useAsync";
import { useMediaQuery } from "../hooks/useMediaQuery";
import { t } from "../i18n";
import {
  isJobRunning,
  libraryIdlePollMs,
  libraryPollMs,
  missingRowPollMs,
  syncWaitingJobs,
  useJobs,
} from "../jobs/store";
import { defaultSortDirection, filterModels, sortModels } from "../libraryView";
import type { LibraryView, Sort, SortDirection } from "../libraryView";
import type { Route } from "../navigation";
import { LibraryCards } from "./library/LibraryCards";
import { LibraryTable } from "./library/LibraryTable";
import type { SortableColumn } from "./library/LibraryTable";
import { StorageBar } from "./library/StorageBar";
import { useUpdateCheck } from "./library/useUpdateCheck";
import { EmptyState } from "./ui/EmptyState";
import { IconButton } from "./ui/IconButton";
import { Notice } from "./ui/Notice";
import { Spinner } from "./ui/Spinner";
import { DiskIcon, RefreshIcon } from "./ui/icons";

type LibraryProps = {
  view: LibraryView;
  sort: Sort;
  reloadKey?: number;
  onNavigate: (route: Route) => void;
};

/** What the archived models take on disk, summed over the list. */
function stored(models: ModelCard[]): number {
  return models.reduce((total, model) => total + (model.total_size ?? 0), 0);
}

/** The Library screen: a scan of the archive, not a Hub query. */
export function Library({ view, sort, reloadKey, onNavigate }: LibraryProps) {
  // The next read is a real scan of the archive disks when the owner asked for
  // one; every other read, the first included, comes from the copies (D29).
  const scanNext = useRef(false);
  const [scanning, setScanning] = useState(false);
  const load = useCallback(() => {
    const scan = scanNext.current;
    scanNext.current = false;
    const request = listModels({ scan });
    // The button says it is scanning until that read has answered.
    return scan ? request.finally(() => setScanning(false)) : request;
  }, []);
  // A poll must not empty the screen: what is there stays until the next
  // answer, and stays if that answer fails (the unreachable-backend toast
  // says so) (owner, 2026-12-09).
  const state = useAsync(load, reloadKey, { keepPrevious: true });
  const updateCheck = useUpdateCheck(state.reload);
  const result = state.data;
  // A job that waited for the download hours begins by itself (D31): the
  // polled list is what tells the job store, so the row follows it again.
  useEffect(() => {
    if (result !== null) {
      void syncWaitingJobs(result.models).catch(() => undefined);
    }
  }, [result]);
  // A job starts before its model directory exists, so the scan that drew this
  // list can lack the model. Without the dock nothing else would bring its row
  // (owner, 2026-12-09): read the list again until every running job has one.
  const { jobs } = useJobs();
  const reload = state.reload;
  const rescan = useCallback(() => {
    scanNext.current = true;
    setScanning(true);
    void reload();
  }, [reload]);
  const rowMissing =
    state.ready &&
    result !== null &&
    jobs.some(
      (entry) =>
        isJobRunning(entry) && !result.models.some((model) => model.dir_name === entry.dirName),
    );

  useEffect(() => {
    if (!rowMissing) {
      return;
    }
    const timer = setTimeout(reload, missingRowPollMs);
    return () => clearTimeout(timer);
  }, [reload, rowMissing, result]);

  // The page keeps up by itself (owner, 2026-12-09): the list is read again
  // every few seconds, so a job started elsewhere, a row that appears, or a
  // size that changed, shows without a click. Every few seconds while a job
  // runs, more slowly once every entry is settled (complete, paused,
  // incomplete). Either read costs a few small files under /config and never
  // an archive disk (D29): a poll cannot keep one awake.
  const working = jobs.some((entry) => isJobRunning(entry));
  const pollMs = working ? libraryPollMs : libraryIdlePollMs;
  useEffect(() => {
    const timer = setInterval(() => void reload(), pollMs);
    return () => clearInterval(timer);
  }, [pollMs, reload]);

  // Coming back to the tab is the other moment the page may be behind.
  useEffect(() => {
    const onVisible = () => {
      if (document.visibilityState === "visible") {
        void reload();
      }
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => document.removeEventListener("visibilitychange", onVisible);
  }, [reload]);
  const stacked = useMediaQuery("(max-width: 799px)");
  const [sortDirState, setSortDirState] = useState<{ forSort: Sort; dir: SortDirection }>(() => ({
    forSort: sort,
    dir: defaultSortDirection(sort),
  }));
  const sortDirection =
    sortDirState.forSort === sort ? sortDirState.dir : defaultSortDirection(sort);
  const visibleModels = useMemo(
    () =>
      state.ready && result !== null
        ? sortModels(filterModels(result.models, view), sort, sortDirection)
        : [],
    [state.ready, result, sort, sortDirection, view],
  );
  const canCheck = result?.models.some((model) => model.state === "complete") === true;

  const onOpen = useCallback(
    (dirName: string) => {
      onNavigate({ name: "detail", dirName });
    },
    [onNavigate],
  );

  const onSort = useCallback(
    (column: SortableColumn) => {
      if (column === sort) {
        setSortDirState({
          forSort: column,
          dir: sortDirection === "asc" ? "desc" : "asc",
        });
        return;
      }
      const nextDir = defaultSortDirection(column);
      setSortDirState({ forSort: column, dir: nextDir });
      onNavigate({
        name: "library",
        q: view.q,
        format: view.format,
        state: view.state,
        sort: column,
      });
    },
    [onNavigate, sort, sortDirection, view.format, view.q, view.state],
  );

  return (
    <section className="screen" aria-labelledby="library-heading">
      {/* Title left; storage bar with Rescan and Check all right (owner, 2026-12-12). */}
      <div className="screen-heading">
        <h2 id="library-heading">{t.library.title}</h2>
        {result !== null && (
          <div className="library-heading-tools">
            <StorageBar
              archived={stored(result.models)}
              free={result.free_space}
              total={result.total_space}
            />
            <div className="library-heading-actions">
              <IconButton
                className="library-rescan-button"
                icon={<DiskIcon />}
                label={scanning ? t.library.rescanning : t.library.rescan}
                variant="secondary"
                size="md"
                disabled={scanning}
                onClick={rescan}
              />
              <IconButton
                className="library-update-button"
                icon={<RefreshIcon />}
                label={t.library.update.checkAll}
                variant="secondary"
                size="md"
                disabled={!canCheck || updateCheck.running}
                title={canCheck ? t.library.update.checkAll : t.library.update.checkAllUnavailable}
                onClick={() => void updateCheck.start(null)}
              />
            </div>
          </div>
        )}
      </div>
      {/* Not while a poll runs: a spinner above the list would move the page. */}
      {state.loading && !state.ready && <Spinner label={t.library.loading} />}
      {state.error !== null && !state.ready && (
        <Notice
          variant="danger"
          title={t.library.unavailableTitle}
          error={state.error}
          action={
            <IconButton icon={<RefreshIcon />} label={t.states.retry} onClick={state.reload} />
          }
        />
      )}
      {state.ready && result !== null && (
        <>
          {result.skipped.length > 0 && (
            <Notice message={t.library.skipped} details={result.skipped.join(", ")} />
          )}
          {updateCheck.progress !== null && (
            <p className="library-update-status" role="status">
              {updateCheck.progress.running
                ? t.library.update.checking(updateCheck.progress.done, updateCheck.progress.total)
                : t.library.update.checked(
                    updateCheck.progress.total,
                    updateCheck.progress.failures,
                  )}
            </p>
          )}
          {updateCheck.error !== null && !isNetworkError(updateCheck.error) && (
            <Notice
              variant="danger"
              title={t.library.update.checkFailedTitle}
              error={updateCheck.error}
            />
          )}
          {result.models.length === 0 ? (
            <EmptyState title={t.library.empty.title} body={t.library.empty.body} />
          ) : (
            <>
              {visibleModels.length === 0 ? (
                <EmptyState
                  className="no-match"
                  title={t.library.noMatch.title}
                  body={t.library.noMatch.body(view.q)}
                />
              ) : stacked ? (
                <LibraryCards
                  models={visibleModels}
                  onOpen={onOpen}
                  onNavigate={onNavigate}
                  onChanged={state.reload}
                />
              ) : (
                <LibraryTable
                  models={visibleModels}
                  sort={sort}
                  sortDirection={sortDirection}
                  onSort={onSort}
                  onOpen={onOpen}
                  onNavigate={onNavigate}
                  onChanged={state.reload}
                />
              )}
            </>
          )}
        </>
      )}
    </section>
  );
}

function isNetworkError(error: unknown): boolean {
  return error instanceof ApiError && error.status === 0;
}
