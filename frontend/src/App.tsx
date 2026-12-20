import { useCallback, useEffect, useRef, useState } from "react";
import type { ChangeEvent, MouseEvent } from "react";
import { useBackendHealth } from "./backendHealth";
import { useFinishedJobs } from "./hooks/useFinishedJobs";
import { AddScreen } from "./components/AddScreen";
import { DownloadHoursDialog } from "./components/DownloadHoursDialog";
import { JobAnnouncements } from "./components/JobAnnouncements";
import { Library } from "./components/Library";
import { HubModelPage } from "./components/hub/HubModelPage";
import { ModelDetails } from "./components/library/ModelDetails";
import { ThemeToggle } from "./components/ThemeToggle";
import { IconButton } from "./components/ui/IconButton";
import { ClockIcon, PlusIcon, RefreshIcon, SearchIcon } from "./components/ui/icons";
import { Toast } from "./components/ui/Toast";
import { TextInput } from "./components/ui/TextInput";
import { t } from "./i18n";
import { focusJob, startFollowingJobs } from "./jobs/store";
import { dirNameFromRepoId } from "./format";
import { DEFAULT_SORT, DEFAULT_VIEW } from "./libraryView";
import { parseRoute, routeUrl, useNavigate, useRoute } from "./navigation";
import type { CurrentRoute } from "./navigation";
import type { Route } from "./navigation";

const libraryRouteStorageKey = "hugging-raid:library-route";
const addRouteStorageKey = "hugging-raid:add-route";

type LibraryRoute = Extract<CurrentRoute, { name: "library" }>;
type AddRoute = Extract<CurrentRoute, { name: "add" }>;

function storedLibraryRoute(): LibraryRoute {
  const hash = sessionStorage.getItem(libraryRouteStorageKey);
  const route = hash === null ? undefined : parseRoute(hash);
  return route?.name === "library"
    ? route
    : { name: "library", ...DEFAULT_VIEW, sort: DEFAULT_SORT };
}

function storedAddRoute(): AddRoute {
  const hash = sessionStorage.getItem(addRouteStorageKey);
  const route = hash === null ? undefined : parseRoute(hash);
  return route?.name === "add" ? route : { name: "add" };
}

/**
 * The workbench (MILESTONES.md, D23): a header and the current full-area screen.
 * A running job shows in its model's expanded row; there is no dock (amended
 * 2026-12-09 by the owner).
 */
export function App() {
  const route = useRoute();
  const navigate = useNavigate();
  const [libraryReloadKey, setLibraryReloadKey] = useState(0);
  // A job that ends has written (or failed to write) its manifest: the scan
  // behind the Library must run again for its row to show what was archived.
  const reloadLibrary = useCallback(() => setLibraryReloadKey((current) => current + 1), []);
  useFinishedJobs(reloadLibrary);
  const [dismissedToastRevision, setDismissedToastRevision] = useState<number | null>(null);
  const [focusAddSearch, setFocusAddSearch] = useState(false);
  const [hoursOpen, setHoursOpen] = useState(false);
  const previousRoute = useRef<CurrentRoute | null>(null);
  const backendHealth = useBackendHealth();
  const backendToastVisible =
    backendHealth.unreachable && backendHealth.revision !== dismissedToastRevision;
  const backingLibraryRoute =
    route.name === "add" ||
    route.name === "detail" ||
    route.name === "progress" ||
    route.name === "hub"
      ? storedLibraryRoute()
      : undefined;
  const activeLibraryRoute = route.name === "library" ? route : backingLibraryRoute;
  const libraryView =
    activeLibraryRoute === undefined
      ? DEFAULT_VIEW
      : {
          q: activeLibraryRoute.q,
          format: activeLibraryRoute.format,
          state: activeLibraryRoute.state,
        };
  const librarySort = activeLibraryRoute?.sort ?? DEFAULT_SORT;
  const searchValue = activeLibraryRoute?.q ?? "";
  const addQuery = route.name === "add" ? (route.q ?? "") : searchValue;
  const addRoute: Route = route.name === "add" ? route : { name: "add", q: addQuery };

  // Retry is wired through the reload key Library already accepts: one bump
  // reruns listModels, and another network failure publishes a new toast.
  const retryLibraryLoad = useCallback(() => {
    setLibraryReloadKey((current) => current + 1);
  }, []);

  const hideBackendToast = useCallback(() => {
    setDismissedToastRevision(backendHealth.revision);
  }, [backendHealth.revision]);

  const clearAddSearchFocus = useCallback(() => {
    setFocusAddSearch(false);
  }, []);

  const navigateFromAdd = useCallback(
    (destination: Route) => {
      if (destination.name === "library") {
        navigate(storedLibraryRoute());
        return;
      }
      navigate(destination);
    },
    [navigate],
  );

  useEffect(() => {
    if (route.name === "library") {
      sessionStorage.setItem(libraryRouteStorageKey, routeUrl(route));
    }
  }, [route]);

  useEffect(() => {
    if (route.name === "add") {
      sessionStorage.setItem(addRouteStorageKey, routeUrl(route));
    }
  }, [route]);

  useEffect(() => {
    if (
      (previousRoute.current?.name === "add" && route.name === "library") ||
      (previousRoute.current?.name === "hub" && route.name === "library") ||
      (previousRoute.current?.name === "detail" && route.name === "library") ||
      (previousRoute.current?.name === "progress" && route.name === "library")
    ) {
      setLibraryReloadKey((current) => current + 1);
    }
    previousRoute.current = route;
  }, [route]);

  useEffect(() => {
    void startFollowingJobs();
  }, []);

  useEffect(() => {
    if (route.name === "progress") {
      void focusJob(route.repoId);
    }
  }, [route]);

  const onSearchChange = (event: ChangeEvent<HTMLInputElement>) => {
    const base = route.name === "library" ? route : { ...DEFAULT_VIEW, sort: DEFAULT_SORT };
    navigate({
      name: "library",
      q: event.currentTarget.value,
      format: base.format,
      state: base.state,
      sort: base.sort,
    });
  };

  return (
    <div className="app">
      <header className="app-header">
        <div className="brand">
          <span className="logo-slot">
            <img
              src="/logo.png"
              alt={t.shell.productName}
              width={96}
              height={99}
              decoding="async"
            />
          </span>
          <div>
            <a
              className="app-name"
              href={routeUrl({ name: "library" })}
              aria-current={route.name === "library" ? "page" : undefined}
            >
              {t.shell.productName}
            </a>
          </div>
        </div>
        <div className="header-tools">
          <div className="search-field">
            <SearchIcon />
            <TextInput
              type="search"
              className="library-search"
              placeholder={t.shell.searchPlaceholder}
              aria-label={t.shell.searchLabel}
              value={searchValue}
              onChange={onSearchChange}
            />
          </div>
          <IconButton
            icon={<PlusIcon />}
            label={t.shell.add}
            variant="primary"
            href={routeUrl(addRoute)}
            aria-current={route.name === "add" ? "page" : undefined}
            onClick={(event: MouseEvent<HTMLAnchorElement>) => {
              event.preventDefault();
              setFocusAddSearch(addQuery !== "");
              navigate(addRoute);
            }}
          />
          {/* The download hours (D30): one modal, opened from the header. */}
          <IconButton
            icon={<ClockIcon />}
            label={t.shell.downloadHours}
            aria-haspopup="dialog"
            aria-expanded={hoursOpen}
            onClick={() => setHoursOpen(true)}
          />
          <ThemeToggle />
        </div>
      </header>
      <main className="workbench">
        {route.name === "add" ? (
          <div className="pane pane-full">
            <AddScreen
              query={route.q}
              sort={route.sort}
              library={route.library}
              task={route.task}
              autoFocusSearch={focusAddSearch}
              onFocused={clearAddSearchFocus}
              onNavigate={navigateFromAdd}
            />
          </div>
        ) : route.name === "hub" ? (
          <div className="pane pane-full">
            <HubModelPage
              key={`${route.repoId}\0${route.revision ?? ""}`}
              repoId={route.repoId}
              revision={route.revision}
              onBack={() => navigate(storedAddRoute())}
              onNavigate={navigateFromAdd}
            />
          </div>
        ) : route.name === "detail" || route.name === "progress" ? (
          <div className="pane pane-full">
            <ModelDetails
              key={route.name === "detail" ? route.dirName : dirNameFromRepoId(route.repoId)}
              dirName={route.name === "detail" ? route.dirName : dirNameFromRepoId(route.repoId)}
              reloadKey={libraryReloadKey}
              onBack={() => navigate(storedLibraryRoute())}
              onChanged={retryLibraryLoad}
              onNavigate={navigate}
            />
          </div>
        ) : (
          <div className="pane pane-library">
            <Library
              view={libraryView}
              sort={librarySort}
              reloadKey={libraryReloadKey}
              onNavigate={navigate}
            />
          </div>
        )}
      </main>
      {/* Mounted by each opening, so each opening reads the hours again. */}
      {hoursOpen && <DownloadHoursDialog open onClose={() => setHoursOpen(false)} />}
      <JobAnnouncements />
      {backendToastVisible && (
        <Toast
          key={backendHealth.revision}
          variant="danger"
          title={t.backend.unreachableTitle}
          message={t.backend.unreachableMessage}
          action={
            <IconButton icon={<RefreshIcon />} label={t.states.retry} onClick={retryLibraryLoad} />
          }
          onDismiss={hideBackendToast}
        />
      )}
    </div>
  );
}
