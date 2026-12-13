import type { ModelCard } from "../../api/endpoints";
import { formatBytes, t } from "../../i18n";
import type { Route } from "../../navigation";
import { routeUrl } from "../../navigation";
import { Badge } from "../ui/Badge";
import { Notice } from "../ui/Notice";
import { ModelActionsView } from "./ModelActions";
import { updateMarker } from "./modelView";
import { useModelActions } from "./useModelActions";

type ModelRowProps = {
  model: ModelCard;
  onOpen: (dirName: string) => void;
  onNavigate: (route: Route) => void;
  onChanged: () => void;
};

/** One roomy row; clicking the row or name opens the model's detail page. */
export function ModelRow({ model, onOpen, onNavigate, onChanged }: ModelRowProps) {
  const actions = useModelActions({ model, onNavigate, onChanged });
  const marker = updateMarker(model.update);

  return (
    <>
      <tr
        className="model-row"
        data-dir-name={model.dir_name}
        data-state={actions.rowState}
        onClick={() => onOpen(model.dir_name)}
      >
        <td className="model-name">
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
        </td>
        <td>{actions.laboratory ?? t.states.unknown}</td>
        <td>{model.total_size == null ? t.states.unknown : formatBytes(model.total_size)}</td>
        <td className="state-badge-cell">
          <span className="model-state-badges">
            <Badge variant={actions.rowState}>{actions.stateLabel}</Badge>
            {marker !== null && (
              <Badge variant={marker.variant} title={marker.title}>
                {marker.text}
              </Badge>
            )}
          </span>
        </td>
        <td className="model-actions">
          <ModelActionsView rowState={actions.rowState} actions={actions} />
        </td>
      </tr>
      {actions.actionError !== null && (
        <tr className="notice-row">
          <td colSpan={5}>
            <Notice variant="danger" title={t.job.actionFailedTitle} error={actions.actionError} />
          </td>
        </tr>
      )}
    </>
  );
}
