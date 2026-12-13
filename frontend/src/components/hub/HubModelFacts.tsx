import type { PreparedModel } from "./useHubModel";
import type { ReactNode } from "react";
import { formatDate, formatInteger, formatRelativeTime, t } from "../../i18n";
import { CalendarIcon, DownloadIcon, HeartIcon, WeightIcon } from "../ui/icons";

type HubModelFactsProps = {
  model: PreparedModel;
};

/** The counts and dates from the Hub, plus the model's content tags. */
export function HubModelFacts({ model }: HubModelFactsProps) {
  const task = model.pipeline_tag == null || model.pipeline_tag === "" ? null : model.pipeline_tag;
  const library =
    model.library_name == null || model.library_name === "" ? null : model.library_name;
  const neutralTags = (model.tags ?? []).filter(
    (tag) => tag !== task && tag !== library && tag !== "",
  );

  return (
    <div className="hub-model-meta">
      <ul className="hub-facts">
        <Fact
          icon={<DownloadIcon />}
          label={
            model.downloads == null
              ? t.hub.downloadsUnavailable
              : t.hub.downloadsLabel(model.downloads)
          }
        >
          {model.downloads != null && (
            <span aria-hidden="true">{formatInteger(model.downloads, "compact")}</span>
          )}
        </Fact>
        <Fact
          icon={<HeartIcon />}
          label={model.likes == null ? t.hub.likesUnavailable : t.hub.likesLabel(model.likes)}
        >
          {model.likes != null && (
            <span aria-hidden="true">{formatInteger(model.likes, "compact")}</span>
          )}
        </Fact>
        {model.safetensors?.total != null && (
          <Fact
            icon={<WeightIcon />}
            label={t.hub.parameters(formatInteger(model.safetensors.total, "compact"))}
          >
            <span aria-hidden="true">{formatInteger(model.safetensors.total, "compact")}</span>
          </Fact>
        )}
        {model.created_at != null && model.created_at !== "" && (
          <Fact icon={<CalendarIcon />} label={t.hub.created(formatDate(model.created_at))}>
            <span aria-hidden="true">{formatDate(model.created_at)}</span>
          </Fact>
        )}
        {model.last_modified != null && model.last_modified !== "" && (
          <Fact
            icon={<CalendarIcon />}
            label={t.hub.updated(formatDate(model.last_modified))}
            title={formatDate(model.last_modified)}
          >
            <span aria-hidden="true">{formatRelativeTime(model.last_modified)}</span>
          </Fact>
        )}
      </ul>
      <div className="hub-tags">
        {task !== null && <span className="hub-tag hub-tag--task">{task}</span>}
        {library !== null && <span className="hub-tag hub-tag--library">{library}</span>}
        {neutralTags.map((tag) => (
          <span key={tag} className="hub-tag hub-tag--neutral">
            {tag}
          </span>
        ))}
      </div>
    </div>
  );
}

type FactProps = {
  icon: ReactNode;
  label: string;
  title?: string;
  children?: ReactNode;
};

function Fact({ icon, label, title, children }: FactProps) {
  return (
    <li className="hub-fact" aria-label={label} title={title}>
      {icon}
      {children}
    </li>
  );
}
