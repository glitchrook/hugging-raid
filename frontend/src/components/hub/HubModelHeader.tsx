import type { PreparedModel } from "./useHubModel";
import { t } from "../../i18n";
import { Badge } from "../ui/Badge";
import { IconButton } from "../ui/IconButton";
import { ChevronLeftIcon, DownloadIcon, ExternalIcon, SpinnerIcon } from "../ui/icons";

type HubModelHeaderProps = {
  model: PreparedModel;
  onBack: () => void;
  onStart: () => void;
  starting: boolean;
  selectedCount: number;
  doesNotFit: boolean;
};

/** The repository identity and the ways out of and into the archive. */
export function HubModelHeader({
  model,
  onBack,
  onStart,
  starting,
  selectedCount,
  doesNotFit,
}: HubModelHeaderProps) {
  const startDisabled = starting || selectedCount === 0 || doesNotFit;
  const startTitle = starting
    ? t.hub.startingArchive
    : selectedCount === 0
      ? t.hub.noFilesSelected
      : doesNotFit
        ? t.hub.doesNotFit
        : t.hub.startArchive;

  return (
    <div className="hub-model-header model-detail-header">
      <div className="model-detail-nav">
        <IconButton icon={<ChevronLeftIcon />} label={t.hub.back} onClick={onBack} />
        <div className="model-detail-identity">
          <div className="model-detail-title">
            <h2>{model.repo_id}</h2>
            {model.gated && <Badge variant="warning">{t.hub.gatedBadge}</Badge>}
          </div>
          {model.author != null && model.author !== "" && (
            <p className="muted model-detail-lab">{t.hub.byAuthor(model.author)}</p>
          )}
        </div>
      </div>
      <div className="hub-model-actions">
        <IconButton
          icon={<ExternalIcon />}
          label={t.hub.openOnHub}
          href={hubTreeUrl(model.repo_id, model.revision)}
          target="_blank"
          rel="noreferrer noopener"
        />
        <IconButton
          icon={starting ? <SpinnerIcon /> : <DownloadIcon />}
          label={t.hub.startArchive}
          variant="primary"
          title={startTitle}
          aria-busy={starting}
          disabled={startDisabled}
          onClick={onStart}
        />
      </div>
    </div>
  );
}

function hubTreeUrl(repoId: string, revision: string): string {
  const encodedRepoId = repoId.split("/").map(encodeURIComponent).join("/");
  return `https://huggingface.co/${encodedRepoId}/tree/${encodeURIComponent(revision)}`;
}
