import { useCallback, useEffect, useState } from "react";
import { ApiError } from "../../api/client";
import { getDetail } from "../../api/endpoints";
import type { ModelDetail } from "../../api/endpoints";
import { useAsync } from "../../hooks/useAsync";
import { isJobRunning, isWaitingKind, missingRowPollMs, useModelJob } from "../../jobs/store";
import type { JobEntryKind } from "../../jobs/store";
import { t } from "../../i18n";
import type { Route } from "../../navigation";
import { DetailJobBlock } from "../jobs/JobBlock";
import { Button } from "../ui/Button";
import { IconButton } from "../ui/IconButton";
import { Notice } from "../ui/Notice";
import { Spinner } from "../ui/Spinner";
import { ChevronLeftIcon } from "../ui/icons";
import { splitModelName } from "./modelView";
import { DetailBody, DetailHeader } from "./DetailBody";
import { useEditField } from "./useEditField";

type ModelDetailsProps = {
  dirName: string;
  reloadKey?: number;
  cachedDetail?: ModelDetail;
  onDetailLoaded?: (detail: ModelDetail) => void;
  onBack: () => void;
  onChanged: () => void;
  onNavigate: (route: Route) => void;
};

/** Full-area detail page for one archived model (and its live/stopped job). */
export function ModelDetails({
  dirName,
  reloadKey: externalReloadKey = 0,
  cachedDetail,
  onDetailLoaded,
  onBack,
  onChanged,
  onNavigate,
}: ModelDetailsProps) {
  const [reloadKey, setReloadKey] = useState(0);
  const [savedDetail, setSavedDetail] = useState<{ loadKey: string; detail: ModelDetail } | null>(
    null,
  );
  // The job of this model, from the live store. Its outcome is part of the
  // load key: when the job ends, what the detail said about the model (its
  // state, its files) was drawn while it ran, so another load follows by itself.
  const modelJob = useModelJob(dirName);
  const jobOutcome = modelJob?.kind ?? null;
  const jobRunning = modelJob !== null && isJobRunning(modelJob);
  const ended = jobOutcome !== null && endedKind(jobOutcome) ? jobOutcome : null;
  const loadAgain = useCallback(() => {
    setSavedDetail(null);
    setReloadKey((current) => current + 1);
  }, []);
  const loadKey = `${externalReloadKey}:${reloadKey}:${ended ?? ""}`;
  const load = useCallback(() => {
    if (
      externalReloadKey === 0 &&
      reloadKey === 0 &&
      ended === null &&
      cachedDetail !== undefined
    ) {
      return Promise.resolve(cachedDetail);
    }
    return getDetail(dirName);
  }, [cachedDetail, dirName, ended, externalReloadKey, reloadKey]);
  const state = useAsync(load, loadKey);
  // The job runs, but its model directory does not exist yet: the detail
  // answers 404 for a moment. Read it again rather than showing a refusal.
  const notYetThere =
    state.error instanceof ApiError && state.error.status === 404 && jobRunning && ended === null;

  useEffect(() => {
    if (!notYetThere) {
      return;
    }
    const timer = setTimeout(loadAgain, missingRowPollMs);
    return () => clearTimeout(timer);
  }, [loadAgain, notYetThere, state.error]);
  const currentDetail =
    savedDetail !== null && savedDetail.loadKey === loadKey ? savedDetail.detail : null;
  const detail = state.error === null ? (currentDetail ?? state.data ?? cachedDetail) : undefined;

  useEffect(() => {
    if (state.data !== null) {
      onDetailLoaded?.(state.data);
    }
  }, [onDetailLoaded, state.data]);

  const onEditsSaved = useCallback(
    (nextDetail: ModelDetail) => {
      setSavedDetail({ loadKey, detail: nextDetail });
      onDetailLoaded?.(nextDetail);
      onChanged();
    },
    [loadKey, onChanged, onDetailLoaded],
  );
  const onActionChanged = useCallback(() => {
    setReloadKey((current) => current + 1);
    onChanged();
  }, [onChanged]);
  const edit = useEditField({
    dirName,
    edits: detail?.edits,
    onSaved: onEditsSaved,
  });

  const pendingIdentity = splitModelName(modelJob?.repoId ?? null, dirName);

  return (
    <section className="screen model-detail-screen">
      <article className="detail" aria-label={detail?.repo_id ?? pendingIdentity.fullName}>
        {detail === undefined ? (
          <div className="model-detail-header">
            <div className="model-detail-nav">
              <IconButton icon={<ChevronLeftIcon />} label={t.detail.back} onClick={onBack} />
              <div className="model-detail-identity">
                <h2>{pendingIdentity.modelName}</h2>
                {pendingIdentity.laboratory !== null && (
                  <p className="muted model-detail-lab">{pendingIdentity.laboratory}</p>
                )}
              </div>
            </div>
          </div>
        ) : (
          <DetailHeader
            detail={detail}
            onBack={onBack}
            onChanged={onActionChanged}
            onNavigate={onNavigate}
          />
        )}
        {/* Always at one stable slot so a newly-started job never remounts when detail lands. */}
        <DetailJobBlock dirName={dirName} detailJob={detail?.job ?? null} onVanished={loadAgain} />
        {detail === undefined ? (
          <>
            {state.loading && modelJob === null && <Spinner label={t.detail.loading} />}
            {state.error !== null && !notYetThere && (
              <Notice
                variant="danger"
                title={t.detail.unavailableTitle}
                error={state.error}
                action={
                  <Button type="button" onClick={state.reload}>
                    {t.states.retry}
                  </Button>
                }
              />
            )}
          </>
        ) : (
          <DetailBody detail={detail} edit={edit} />
        )}
      </article>
    </section>
  );
}

/** Complete, failed, paused, or waiting for the download hours (D31). */
function endedKind(kind: JobEntryKind): boolean {
  return kind === "complete" || kind === "failed" || kind === "paused" || isWaitingKind(kind);
}
