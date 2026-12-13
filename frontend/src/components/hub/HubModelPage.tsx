import { dirNameFromRepoId, hubTreeUrl } from "../../format";
import { formatBytes, t } from "../../i18n";
import type { Route } from "../../navigation";
import { routeUrl } from "../../navigation";
import { FilePicker } from "../add/FilePicker";
import { CopyButton } from "../ui/CopyButton";
import { IconButton } from "../ui/IconButton";
import { ChevronLeftIcon, ChevronRightIcon, RefreshIcon } from "../ui/icons";
import { Notice } from "../ui/Notice";
import { Spinner } from "../ui/Spinner";
import { HubModelCard } from "./HubModelCard";
import { HubModelFacts } from "./HubModelFacts";
import { HubModelHeader } from "./HubModelHeader";
import { useHubModel } from "./useHubModel";

type HubModelPageProps = {
  repoId: string;
  revision?: string;
  onBack: () => void;
  onNavigate: (route: Route) => void;
};

/** The Hub model as one full-area page, where the archive is started. */
export function HubModelPage({ repoId, revision, onBack, onNavigate }: HubModelPageProps) {
  const flow = useHubModel(repoId, revision, onNavigate);
  const model = flow.model;

  if (flow.prepare.loading && model === null) {
    return (
      <div className="hub-model hub-model--loading">
        <div className="hub-model-header model-detail-header">
          <div className="model-detail-nav">
            <IconButton icon={<ChevronLeftIcon />} label={t.hub.back} onClick={onBack} />
          </div>
        </div>
        <Spinner label={t.hub.loading} />
      </div>
    );
  }

  if (flow.prepare.error !== null) {
    return (
      <div className="hub-model">
        <div className="hub-model-header model-detail-header">
          <div className="model-detail-nav">
            <IconButton icon={<ChevronLeftIcon />} label={t.hub.back} onClick={onBack} />
          </div>
        </div>
        <Notice
          variant="danger"
          title={t.hub.prepareFailedTitle}
          error={flow.prepare.error}
          action={<IconButton icon={<RefreshIcon />} label={t.states.retry} onClick={flow.retry} />}
        />
      </div>
    );
  }

  if (model === null) {
    return null;
  }

  return (
    <article className="hub-model">
      <HubModelHeader
        model={model}
        onBack={onBack}
        onStart={flow.start}
        starting={flow.starting}
        selectedCount={flow.selected.length}
        doesNotFit={flow.doesNotFit}
      />
      <HubModelFacts model={model} />
      <HubModelCard model={model} />
      <section className="hub-revision">
        <h3>{t.hub.revisionTitle}</h3>
        <p className="hub-revision-row">
          <span className="hub-revision-text">
            <strong>{t.hub.resolvedRevision}</strong>{" "}
            <span className="mono">{t.states.shortRevision(model.revision)}</span>
            <CopyButton value={model.revision} label={t.hub.copyRevision} />
          </span>
          {model.requested_revision !== "" && model.requested_revision !== model.revision && (
            <span className="muted">
              {t.hub.requestedRevision(t.states.shortRevision(model.requested_revision))}
            </span>
          )}
        </p>
      </section>
      {model.gated && (
        <Notice
          variant="warning"
          message={
            <>
              {t.hub.gatedNoticeBefore}
              <a
                href={hubTreeUrl(model.repo_id, model.revision)}
                target="_blank"
                rel="noreferrer noopener"
              >
                {t.hub.gatedNoticeLink}
              </a>
              {t.hub.gatedNoticeAfter}
            </>
          }
        />
      )}
      {model.already_archived && (
        <Notice
          message={t.hub.alreadyArchived(
            model.archived_revision == null || model.archived_revision === ""
              ? t.states.unknown
              : t.states.shortRevision(model.archived_revision),
          )}
          action={
            <IconButton
              icon={<ChevronRightIcon />}
              label={t.hub.details}
              href={routeUrl({
                name: "detail",
                dirName: dirNameFromRepoId(model.repo_id),
              })}
            />
          }
        />
      )}
      <p>{t.hub.neededSpace(formatBytes(flow.needed), formatBytes(model.free_space))}</p>
      {flow.doesNotFit && <Notice variant="danger" message={t.hub.doesNotFit} />}
      <FilePicker files={model.files} selected={flow.selected} onSelected={flow.setSelected} />
      {flow.startError !== null && (
        <Notice variant="danger" title={t.hub.startFailedTitle} error={flow.startError} />
      )}
    </article>
  );
}
