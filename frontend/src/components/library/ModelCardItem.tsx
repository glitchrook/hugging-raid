import type { ModelCard } from "../../api/endpoints";
import { formatBytes, t } from "../../i18n";
import type { Route } from "../../navigation";
import { routeUrl } from "../../navigation";
import { Badge } from "../ui/Badge";
import { Notice } from "../ui/Notice";
import { ModelActionsView } from "./ModelActions";
import { updateMarker } from "./modelView";
import { useModelActions } from "./useModelActions";

type ModelCardItemProps = {
  model: ModelCard;
  onOpen: (dirName: string) => void;
  onNavigate: (route: Route) => void;
  onChanged: () => void;
};

/** One stacked card below 800px; clicking the name or card opens the detail page. */
export function ModelCardItem({ model, onOpen, onNavigate, onChanged }: ModelCardItemProps) {
  const actions = useModelActions({ model, onNavigate, onChanged });
  const marker = updateMarker(model.update);

  return (
    <li className="model-card">
      <article
        className="stacked-model"
        data-dir-name={model.dir_name}
        data-state={actions.rowState}
        onClick={() => onOpen(model.dir_name)}
      >
        <header>
          <h3>
            <a
              href={routeUrl({ name: "detail", dirName: model.dir_name })}
              onClick={(event) => {
                event.stopPropagation();
                event.preventDefault();
                onOpen(model.dir_name);
              }}
            >
              {actions.modelName}
            </a>
          </h3>
        </header>
        <dl className="stacked-model-fields">
          <div>
            <dt>{t.library.table.laboratory}</dt>
            <dd>{actions.laboratory ?? t.states.unknown}</dd>
          </div>
          <div>
            <dt>{t.library.table.size}</dt>
            <dd>{model.total_size == null ? t.states.unknown : formatBytes(model.total_size)}</dd>
          </div>
          <div>
            <dt>{t.library.table.status}</dt>
            <dd>
              <Badge variant={actions.rowState}>{actions.stateLabel}</Badge>
              {marker !== null && (
                <Badge variant={marker.variant} title={marker.title}>
                  {marker.text}
                </Badge>
              )}
            </dd>
          </div>
        </dl>
        <div className="model-actions">
          <ModelActionsView rowState={actions.rowState} actions={actions} />
        </div>
        {actions.actionError !== null && (
          <div className="card-notices" onClick={(event) => event.stopPropagation()}>
            <Notice variant="danger" title={t.job.actionFailedTitle} error={actions.actionError} />
          </div>
        )}
      </article>
    </li>
  );
}
