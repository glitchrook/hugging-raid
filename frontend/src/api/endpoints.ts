import type { components, paths } from "./schema";
import { ApiError, client, unwrap } from "./client";

export type ApiErrorType = ApiError;
export type ArchivedFile = components["schemas"]["ArchivedFile"];
export type Health = components["schemas"]["HealthResponse"];
export type HubSearchModel = components["schemas"]["HubSearchModel"];
export type JobDone = components["schemas"]["JobDone"];
export type JobView = components["schemas"]["JobView"];
export type ModelCard = components["schemas"]["ModelCard"];
export type ModelDetail = components["schemas"]["ModelDetail"];
export type ModelsResponse = components["schemas"]["ModelsResponse"];
export type EditsPut = components["schemas"]["EditsPutRequest"];
export type EditsResponse = components["schemas"]["EditsResponse"];
export type UpdateRecord = components["schemas"]["UpdateRecord"];
export type CheckProgress = components["schemas"]["CheckProgress"];
export type UserEdits = components["schemas"]["UserEdits"];
export type PrepareResponse = components["schemas"]["PrepareResponse"];
export type StartResponse = components["schemas"]["StartResponse"];
export type UpstreamFile = components["schemas"]["UpstreamFile"];
export type DownloadHours = components["schemas"]["DownloadHoursResponse"];

/** Ask the backend whether it is reachable, and which version it runs. */
export async function fetchHealth(): Promise<Health> {
  const data = await unwrap(client.GET("/api/health"));
  if (data.status !== "ok" || typeof data.version !== "string" || data.version === "") {
    throw new Error("/api/health answered something the app does not understand");
  }
  return data;
}

/**
 * The library. By default it answers from the scan's copies under `/config`,
 * so a page load or a poll never wakes an archive disk (D29). `scan: true`
 * reads the archive root first: the UI asks for that only when the owner does.
 */
export function listModels({ scan = false }: { scan?: boolean } = {}): Promise<ModelsResponse> {
  return unwrap(client.GET("/api/models", scan ? { params: { query: { scan: true } } } : {}));
}

export function getDetail(dirName: string): Promise<ModelDetail> {
  return unwrap(client.GET("/api/models/{dir_name}", { params: { path: { dir_name: dirName } } }));
}

export function deleteModel(dirName: string) {
  return unwrap(
    client.DELETE("/api/models/{dir_name}", { params: { path: { dir_name: dirName } } }),
  );
}

export function prepareModel(input: string, revision: string | null) {
  return unwrap(
    client.POST("/api/models/prepare", {
      body: { input, revision },
    }),
  );
}

export function startModel(
  repoId: string,
  revision: string | null,
  selectedFiles: string[] | null,
): Promise<StartResponse> {
  return unwrap(
    client.POST("/api/models", {
      body: { repo_id: repoId, revision, selected_files: selectedFiles },
    }),
  );
}

export function updateModel(
  dirName: string,
  revision: string | null,
  selectedFiles: string[] | null,
): Promise<StartResponse> {
  return unwrap(
    client.POST("/api/models/{dir_name}/update", {
      params: { path: { dir_name: dirName } },
      body: { revision, selected_files: selectedFiles },
    }),
  );
}

export function putEdits(dirName: string, body: EditsPut): Promise<EditsResponse> {
  return unwrap(
    client.PUT("/api/models/{dir_name}/edits", {
      params: { path: { dir_name: dirName } },
      body,
    }),
  );
}

export function deleteEdits(dirName: string): Promise<EditsResponse> {
  return unwrap(
    client.DELETE("/api/models/{dir_name}/edits", { params: { path: { dir_name: dirName } } }),
  );
}

/** Queue one upstream check; `null` means every complete archive. */
export function startUpdateCheck(dirNames: string[] | null): Promise<CheckProgress> {
  return unwrap(
    client.POST("/api/updates/check", {
      body: { dir_names: dirNames },
    }),
  );
}

/** Read the progress of the one background check. */
export function getUpdateCheckProgress(): Promise<CheckProgress> {
  return unwrap(client.GET("/api/updates/check"));
}

export function getJob(repoId: string): Promise<JobView> {
  return unwrap(client.GET("/api/jobs/{repo_id}", { params: { path: { repo_id: repoId } } }));
}

/** Run a job that waits for the download hours now, whatever the clock says (D31). */
export function startJobNow(dirName: string): Promise<StartResponse> {
  return unwrap(
    client.POST("/api/models/{dir_name}/start-now", { params: { path: { dir_name: dirName } } }),
  );
}

export function cancelJob(repoId: string) {
  return unwrap(
    client.POST("/api/jobs/{repo_id}/cancel", { params: { path: { repo_id: repoId } } }),
  );
}

/** The download hours (D30), the zone they are read in, and whether they are open. */
export function getDownloadHours(): Promise<DownloadHours> {
  return unwrap(client.GET("/api/download-hours"));
}

/** Save the download hours. Two equal times mean no schedule. */
export function putDownloadHours(start: string, end: string): Promise<DownloadHours> {
  return unwrap(client.PUT("/api/download-hours", { body: { start, end } }));
}

/** Number of Hub search results fetched per page on the Add screen. */
export const HUB_SEARCH_PAGE_SIZE = 50;

export function searchHub(query: string, offset = 0, limit = HUB_SEARCH_PAGE_SIZE) {
  return unwrap(
    client.GET("/api/hub/search", {
      params: { query: offset > 0 ? { q: query, limit, offset } : { q: query, limit } },
    }),
  );
}

/**
 * Continue a stopped job at the revision it was pinned to.
 *
 * The job view carries the resolved revision and the exact file selection, so
 * no endpoint is asked to resolve anything again. An update restarts through
 * the directory it owns, because the repository id comes from its manifest.
 */
export async function continueJob(job: JobView): Promise<StartResponse> {
  if (job.revision === null || job.revision === undefined) {
    throw new Error("the job has no pinned revision, so it cannot be continued");
  }
  if (job.is_update) {
    return updateModel(job.dir_name, job.revision, job.selected_files ?? null);
  }
  return startModel(job.repo_id, job.revision, job.selected_files ?? null);
}

/** The typed URL of the event stream. `EventSource` does not use the client. */
export function jobEventsUrl(repoId: string): string {
  return `/api/jobs/${encodeURIComponent(repoId)}/events`;
}

/** Type-only re-export keeps the generated path table close to these wrappers. */
export type ApiPaths = paths;
