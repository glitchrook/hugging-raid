import type { ModelDetail } from "../../api/endpoints";
import { t } from "../../i18n";
import type { Route } from "../../navigation";
import { Badge } from "../ui/Badge";
import { IconButton } from "../ui/IconButton";
import { Notice } from "../ui/Notice";
import { ChevronLeftIcon } from "../ui/icons";
import { InfoBlock, LocalBlock, TagsBlock } from "./DetailFields";
import { FileTable } from "./FileTable";
import { ModelActionsView } from "./ModelActions";
import { UpstreamSection } from "./UpstreamSection";
import { updateMarker } from "./modelView";
import type { EditFieldController } from "./useEditField";
import { useModelActions } from "./useModelActions";

type DetailHeaderProps = {
  detail: ModelDetail;
  onBack: () => void;
  onChanged: () => void;
  onNavigate: (route: Route) => void;
};

/** Separated navigation (Back) on the left and model actions on the right. */
export function DetailHeader({ detail, onBack, onChanged, onNavigate }: DetailHeaderProps) {
  const actions = useModelActions({
    model: detail,
    detailJob: detail.job ?? null,
    onChanged,
    onDeleted: onBack,
    onNavigate,
  });
  const marker = updateMarker(detail.update);

  return (
    <>
      <div className="model-detail-header">
        <div className="model-detail-nav">
          <IconButton icon={<ChevronLeftIcon />} label={t.detail.back} onClick={onBack} />
          <div className="model-detail-identity">
            <div className="model-detail-title">
              <h2>{actions.modelName}</h2>
              <span className="model-state-badges">
                <Badge variant={actions.rowState}>{actions.stateLabel}</Badge>
                {marker !== null && (
                  <Badge variant={marker.variant} title={marker.title}>
                    {marker.text}
                  </Badge>
                )}
              </span>
            </div>
            {actions.laboratory !== null && (
              <p className="muted model-detail-lab">{actions.laboratory}</p>
            )}
          </div>
        </div>
        <div className="model-detail-actions" role="group" aria-label={t.library.table.actions}>
          <ModelActionsView rowState={actions.rowState} actions={actions} />
        </div>
      </div>
      {actions.actionError !== null && (
        <Notice variant="danger" title={t.job.actionFailedTitle} error={actions.actionError} />
      )}
    </>
  );
}

type DetailBodyProps = {
  detail: ModelDetail;
  edit: EditFieldController;
};

/** The five uniform blocks of the model detail page. */
export function DetailBody({ detail, edit }: DetailBodyProps) {
  return (
    <>
      <LocalBlock detail={detail} />
      <UpstreamSection detail={detail} />
      <InfoBlock detail={detail} edit={edit} />
      <TagsBlock detail={detail} edit={edit} />
      <FileTable detail={detail} />
    </>
  );
}
