import { formatInteger } from "./index";

/**
 * The American English catalogue. It is the product's voice, not the
 * repository's prose: this file is the one place where UI copy is written.
 */
const pluralRules = new Intl.PluralRules("en-US");

const resultSingular = "result";
const resultPlural = "results";
const fileSingular = "file";
const filePlural = "files";
const downloadSingular = "download";
const downloadPlural = "downloads";
const likeSingular = "like";
const likePlural = "likes";

function plural(count: number, one: string, other: string): string {
  return pluralRules.select(count) === "one" ? one : other;
}

export const enUS = {
  shell: {
    productName: "Hugging Raid",
    searchLabel: "Search the library",
    searchPlaceholder: "Search the library",
    add: "Add a model",
    downloadHours: "Download hours",
    switchToDarkTheme: "Switch to the dark theme",
    switchToLightTheme: "Switch to the light theme",
  },
  hours: {
    title: "Download hours",
    intro:
      "Jobs download only between these two times. Outside them a job that is started waits for the next window.",
    enable: "Schedule downloads",
    from: "From",
    to: "To",
    apply: "Apply",
    close: "Close",
    zone: (name: string, offset: string) => `Times are in ${name} (UTC${offset}).`,
    nowOpen: (now: string) => `It is ${now} now: the download hours are open.`,
    nowClosed: (now: string) => `It is ${now} now: the download hours are closed.`,
    nowAlways: (now: string) => `It is ${now} now. Downloads are allowed at any hour.`,
    unknownZone: (name: string) =>
      `TZ "${name}" names no time zone this container knows. The system's time zone is used instead; set TZ in the container template.`,
    loadError: "The download hours could not be read.",
    loadAction: "Read again",
    saveError: "The download hours could not be saved.",
  },
  backend: {
    unreachableTitle: "The backend is unreachable",
    unreachableMessage: "The archive on disk is not affected.",
  },
  toast: {
    dismiss: "Dismiss",
  },
  library: {
    title: "Library",
    // The page is read from what is under /config and polled; the disks are
    // read when this is pressed (owner, 2026-12-09).
    rescan: "Scan the archive disks",
    rescanning: "Scanning the archive disks…",
    loading: "Reading the archive…",
    unavailableTitle: "The library is unavailable",
    // Said by the hover description and to assistive technology; the line
    // itself shows a disk icon and the number (owner, 2026-12-11).
    // The storage bar: the archive's size against the disk's beside it, and
    // every part named in the hover description (owner, 2026-12-11).
    storageShort: (archived: string, capacity: string) => `${archived} of ${capacity}`,
    storageLabel: (archived: string, other: string, free: string, capacity: string) =>
      `Archived models: ${archived}. Other data on the disk: ${other}. Available storage: ${free}. Capacity: ${capacity}.`,
    skipped: "Some archive entries could not be read and were skipped.",
    empty: {
      title: "Nothing is archived yet",
      body: "Use the + in the header to archive your first model.",
    },
    noMatch: {
      title: "No models match",
      body: (query: string) =>
        query === ""
          ? "Use the + in the header to search the Hub. Clear the filters to see the rest."
          : `Use the + in the header to search the Hub for “${query}”. Clear the search or filters to see the rest.`,
    },
    filters: {
      format: "Format",
      sort: "Sort",
      all: "All",
      complete: "Complete",
      partial: "Partial",
      inProgress: "In progress",
      incomplete: "Incomplete",
      name: "Name",
      size: "Size",
      state: "Status",
      archivedDate: "Archived date",
      unknownFormat: "Unknown",
    },
    table: {
      // Not written anywhere: the accessible name of the table and of the cards.
      caption: "Models in this archive",
      name: "Name",
      laboratory: "Laboratory",
      size: "Size",
      status: "Status",
      actions: "Actions",
    },
    update: {
      checkAll: "Check all for updates",
      checkAllUnavailable: "There is no complete archive to check.",
      checkFailedTitle: "The update check did not start",
      checking: (done: number, total: number) =>
        `Checking ${formatInteger(done)} of ${formatInteger(total)} for updates…`,
      checked: (total: number, failures: number) =>
        failures > 0
          ? `Checked ${formatInteger(total)} models · ${formatInteger(
              failures,
            )} could not be checked`
          : `Checked ${formatInteger(total)} models`,
      markerUpdate: "Update available",
      markerGone: "Gone from the Hub",
      markerTitle: (revision: string, checked: string) =>
        `Upstream ${revision} · Checked ${checked}`,
    },
    actions: {
      details: "Details",
      hideDetails: "Hide details",
      pause: "Pause",
    },
  },
  detail: {
    loading: "Reading the model…",
    unavailableTitle: "The model is unavailable",
    actionFailedTitle: "The action failed",
    back: "Back to library",
    localTitle: "Local",
    infoTitle: "Info",
    tagsTitle: "Tags",
    filesTitle: "List of Files",
    metaSeparator: "·",
    fullRevision: "Revision",
    size: "Size",
    archived: "Archived",
    latestUpdate: "Latest update",
    neverUpdated: "Never",
    format: "Format",
    quantization: "Quantization",
    runtime: "Runtime",
    license: "License",
    tags: "Tags",
    parameters: "Parameters",
    filesCaption: "List of Files",
    showFiles: "Show files",
    hideFiles: "Hide files",
    filesName: "Name",
    filesSize: "Size",
    filesHash: "SHA-256",
    noFiles: "No archived files are recorded yet.",
    fileSingular,
    filePlural,
    viewHub: "View on the Hub",
    upstream: {
      title: "Upstream",
      revision: "Revision",
      uploaded: "Uploaded",
      modified: "Modified",
      clout: "Clout",
      downloads: "Downloads",
      likes: "Likes",
      neverChecked: "No update check has run for this model yet.",
      checkOne: "Check for updates",
      gone: (revision: string) =>
        `This repository is no longer on the Hub at ${revision}. The archive is untouched.`,
      rateLimited: (checkedAt: string) =>
        `The Hub limited the requests. The last result is from ${checkedAt}.`,
      unreachable: (checkedAt: string) =>
        `The Hub could not be reached. The last result is from ${checkedAt}.`,
    },
    edit: {
      edit: (field: string) => `Edit ${field}`,
      edited: "Edited",
      reset: (field: string) => `Reset ${field} to the detected value`,
      save: "Save",
      saving: "Saving…",
      cancel: "Cancel",
      listHint: "Separate values with commas.",
      parametersHint: "Enter a positive count in billions, like 7.8.",
      invalidNumber: "Enter a number greater than zero.",
      saveFailedTitle: "The edit was not saved",
      notArchived: "This model is no longer archived.",
    },
  },
  hub: {
    loading: "Reading the Hub model…",
    prepareFailedTitle: "The Hub model could not be loaded",
    byAuthor: (author: string) => `by ${author}`,
    gatedBadge: "Gated",
    back: "Back",
    openOnHub: "Open on the Hub",
    downloadsLabel: (count: number) =>
      `${formatInteger(count)} ${plural(count, downloadSingular, downloadPlural)}`,
    downloadsUnavailable: "Downloads unavailable",
    likesLabel: (count: number) =>
      `${formatInteger(count)} ${plural(count, likeSingular, likePlural)}`,
    likesUnavailable: "Likes unavailable",
    parameters: (count: string) => `${count} parameters`,
    created: (date: string) => `Created ${date}`,
    updated: (date: string) => `Updated ${date}`,
    cardTitle: "Model card",
    cardLicense: "License",
    cardLanguages: "Languages",
    cardDatasets: "Datasets",
    cardBaseModel: "Base model",
    revisionTitle: "Revision",
    resolvedRevision: "Resolved revision:",
    requestedRevision: (revision: string) => `Requested revision: ${revision}`,
    copyRevision: "revision",
    // Three parts, so the middle one can be the link to where access is asked for.
    gatedNoticeBefore: "This repository is gated. Put HF_TOKEN in the container and ",
    gatedNoticeLink: "request access on its Hub page",
    gatedNoticeAfter: " before archiving.",
    alreadyArchived: (revision: string) => `Already archived at ${revision}.`,
    details: "Details",
    copyFile: "file path",
    filesDisclosure: (selected: number, total: number) =>
      `Archived ${plural(total, fileSingular, filePlural)}, ${formatInteger(
        selected,
      )} of ${formatInteger(total)} selected`,
    neededSpace: (needed: string, free: string) => `Needed space: ${needed} of ${free} free`,
    doesNotFit: "The selection does not fit in the space left on the archive.",
    noFilesSelected: "No files are selected.",
    startFailedTitle: "The job could not be started",
    startArchive: "Start archive",
    startingArchive: "Starting archive…",
    selectAll: "Select all",
    selectNone: "Select none",
  },
  add: {
    title: "Add a model",
    search: "Search",
    clearSearch: "Clear search",
    searchLabel: "Search Hugging Face",
    searchPlaceholder: "Search Hugging Face",
    typeToSearch: "Type to search Hugging Face.",
    searching: "Searching Hugging Face…",
    resultSingular,
    resultPlural,
    resultCount: (count: number) =>
      `${formatInteger(count)} ${plural(count, resultSingular, resultPlural)}`,
    loadMore: "More",
    loadingMore: "Loading more…",
    noResultsTitle: (query: string) => `No models on Hugging Face match “${query}”`,
    noResultsBody: "Check the spelling, or open the repository directly if you know its id.",
    filteredEmptyTitle: "No results match these filters",
    clearFilters: "Clear filters",
    openRepository: (repoId: string) => `Open “${repoId}” on Hugging Face`,
    searchFailedTitle: "The Hugging Face search failed",
    downloadSingular,
    downloadPlural,
    downloadsLabel: (count: number) =>
      `${formatInteger(count)} ${plural(count, downloadSingular, downloadPlural)}`,
    downloadsCompact: (count: number) => formatInteger(count, "compact"),
    downloadsUnavailable: "Downloads unavailable",
    likeSingular,
    likePlural,
    likesLabel: (count: number) =>
      `${formatInteger(count)} ${plural(count, likeSingular, likePlural)}`,
    likesCompact: (count: number) => formatInteger(count, "compact"),
    likesUnavailable: "Likes unavailable",
    gatedManual: "Gated: access by request",
    gatedAuto: "Gated: approved automatically",
    updated: (date: string) => `Updated ${date}`,
    parameters: (count: string) => `${count} parameters`,
    filters: {
      sort: "Sort",
      all: "All",
      relevance: "Relevance",
      mostDownloads: "Most downloads",
      mostLikes: "Most likes",
      recentlyUpdated: "Recently updated",
      newest: "Newest",
      library: "Library",
      task: "Task",
      none: "None",
    },
  },
  activity: {
    reconnecting: "Reconnecting…",
    pausing: "Pausing download…",
    announcement: (repository: string, state: string) => `${repository}: ${state}`,
    liveLabel: "Job announcements",
  },
  job: {
    actionFailedTitle: "The action failed",
    connecting: "Connecting to the job…",
    progress: (filesDone: number, filesTotal: number, bytesDone: string, bytesTotal: string) =>
      `${formatInteger(filesDone)} of ${formatInteger(filesTotal)} ${plural(
        filesTotal,
        fileSingular,
        filePlural,
      )}, ${bytesDone} of ${bytesTotal}`,
    overallProgress: "Archive progress",
    // Several files download at once: which ones, and how far each is.
    downloadingFiles: (count: number) =>
      `${formatInteger(count)} ${plural(count, fileSingular, filePlural)} downloading`,
    fileDownloading: "Downloading",
    fileReceived: (received: string, size: string) => `${received} of ${size}`,
    fileProgressLabel: (file: string) => `Download progress of ${file}`,
    copyFile: "file path",
    fileStatus: (status: string) =>
      status === "pending"
        ? "pending"
        : status === "downloaded"
          ? "verifying…"
          : status === "done"
            ? "done"
            : "unknown",
    cancel: "Pause",
    pausing: "Pausing…",
    continueAction: "Resume",
    continueTooltip: "Restarts at the pinned revision; the file in progress starts over",
    continueUnavailable: "Resume is unavailable because the job has no pinned revision.",
    complete: "Archive complete.",
    paused: "Archive paused.",
    scheduled: "Archive scheduled.",
    suspended: "Archive suspended.",
    failed: "Archive failed.",
    startNow: "Start now",
    startNowTooltip: "Run this scheduled job now, outside the download hours, until it ends",
    startNowUnavailable: "Start now is offered only while a job waits for the download hours.",
  },
  errors: {
    details: "Details",
    showMore: "Show more",
    network: "The backend is unreachable.",
    unexpected: "The app could not understand the backend's answer.",
    unknown: "Something went wrong.",
    byCode: {
      network: "The backend is unreachable.",
      bad_request: "That request was not valid.",
      unauthorized: "A token with access is needed.",
      forbidden: "You do not have access to do that.",
      not_found: "That could not be found.",
      method_not_allowed: "That request is not supported.",
      conflict: "The archive changed while that request ran. Try again.",
      unprocessable_entity: "That request was not valid.",
      too_many_requests: "The Hub is busy. Try again in a moment.",
      bad_gateway:
        "The server could not reach Hugging Face. Check the server's internet connection, or try again later.",
      internal_server_error: "The backend could not complete that request.",
      service_unavailable: "The backend is unavailable.",
      unexpected_response: "The app could not understand the backend's answer.",
    },
  },
  states: {
    unknown: "unknown",
    retry: "Retry",
    working: "Working…",
    cancel: "Cancel",
    delete: "Delete",
    deleteTitle: "Delete this model?",
    deleteMessage: (name: string) =>
      `The files of ${name} are removed from the disk. This cannot be undone.`,
    update: "Update",
    updateTitle: "Update this model?",
    updateMessage: (name: string) => `Download the latest files for ${name} from the Hub.`,
    pauseTitle: "Pause this download?",
    pauseMessage: (name: string) => `Stop downloading ${name} for now. You can continue later.`,
    continueTitle: "Resume this archive?",
    continueMessage: (name: string) =>
      `Resume archiving ${name} at its pinned revision. The file in progress starts over.`,
    // What the badge says while a job runs, and after it stopped (owner, 2026-12-09).
    downloading: "Downloading",
    updating: "Updating",
    paused: "Paused",
    scheduled: "Scheduled",
    suspended: "Suspended",
    failed: "Failed",
    updateUnavailable: "Update needs a finished archive.",
    checkUnavailable: "An update check needs a finished archive.",
    deleteUnavailable: "Pause the download before deleting.",
    hubUnavailable: "The repository id is unknown.",
    confirmDelete: "Confirm delete",
    confirmUpdate: "Confirm update",
    confirmPause: "Confirm pause",
    confirmContinue: "Confirm resume",
    keepIt: "Keep it",
    copied: "Copied",
    copy: (label: string) => `Copy ${label}`,
    shortRevision: (revision: string) =>
      revision.length <= 12 ? revision : `${revision.slice(0, 12)}…`,
    modelState: (state: string) =>
      state === "complete"
        ? "complete"
        : state === "in_progress"
          ? "in progress"
          : state === "incomplete"
            ? "incomplete"
            : state,
    partial: "partial",
  },
} as const;
