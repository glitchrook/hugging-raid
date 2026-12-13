import { useCallback, useMemo, useState } from "react";
import { prepareModel, startModel } from "../../api/endpoints";
import type { PrepareResponse } from "../../api/endpoints";
import { useAsync } from "../../hooks/useAsync";
import { resumeJob } from "../../jobs/store";
import type { Route } from "../../navigation";

export type HubModelFlow = ReturnType<typeof useHubModel>;

/** One Hub model's preparation, file selection and start request. */
export function useHubModel(
  repoId: string,
  revision: string | undefined,
  onNavigate: (route: Route) => void,
) {
  const [deselected, setDeselected] = useState<string[]>([]);
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<unknown>(null);
  const [retryKey, setRetryKey] = useState(0);
  const reloadKey = `${repoId}\0${revision ?? ""}\0${retryKey}`;

  const loader = useCallback(
    () => prepareModel(repoId, revision === undefined || revision === "" ? null : revision),
    [repoId, revision],
  );
  const prepared = useAsync(loader, reloadKey);

  const model = prepared.data;
  const selected = useMemo(
    () =>
      model?.files.filter((file) => !deselected.includes(file.path)).map((file) => file.path) ?? [],
    [deselected, model],
  );
  const setSelected = useCallback(
    (paths: string[]) => {
      if (model === null) {
        return;
      }
      const chosen = new Set(paths);
      setDeselected(model.files.filter((file) => !chosen.has(file.path)).map((file) => file.path));
    },
    [model],
  );

  const start = useCallback(async () => {
    if (model === null || selected.length === 0) {
      return;
    }
    setStarting(true);
    setStartError(null);
    try {
      const started = await startModel(model.repo_id, model.revision, selected);
      resumeJob(started.repo_id);
      // The job shows in its model's expanded row, so open that row.
      onNavigate({ name: "progress", repoId: started.repo_id });
    } catch (error) {
      setStartError(error);
    } finally {
      setStarting(false);
    }
  }, [model, onNavigate, selected]);

  const needed =
    model?.files
      .filter((file) => selected.includes(file.path))
      .reduce((total, file) => total + file.size, 0) ?? 0;

  return {
    prepare: prepared,
    model,
    selected,
    setSelected,
    starting,
    startError,
    needed,
    doesNotFit: model !== null && needed > model.free_space,
    start: () => void start(),
    retry: () => {
      setStartError(null);
      setDeselected([]);
      setRetryKey((current) => current + 1);
    },
  };
}

export type PreparedModel = PrepareResponse;
