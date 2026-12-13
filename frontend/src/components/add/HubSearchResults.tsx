import type { HubSearchModel } from "../../api/endpoints";
import { formatDate, formatInteger, formatRelativeTime, t } from "../../i18n";
import { Button } from "../ui/Button";
import { CalendarIcon, DownloadIcon, HeartIcon, LockIcon, WeightIcon } from "../ui/icons";

type HubSearchResultsProps = {
  models: HubSearchModel[];
  onPick: (repoId: string) => void;
};

/**
 * Hub search results; the repository id is the model's own name.
 *
 * The task is shown from 800px up and not below that; the date is relative
 * from 800px up and written out in full below that. The stylesheet picks what
 * is shown, so nothing is re-rendered on a resize.
 */
export function HubSearchResults({ models, onPick }: HubSearchResultsProps) {
  return (
    <ul className="search-results">
      {models.map((model) => {
        return (
          <li key={model.repo_id}>
            <Button type="button" onClick={() => onPick(model.repo_id)}>
              <strong className="search-result-id">{model.repo_id}</strong>
              <span className="search-result-facts">
                {model.pipeline_tag != null && model.pipeline_tag !== "" ? (
                  <span className="hub-tag hub-tag--task">{model.pipeline_tag}</span>
                ) : null}
                <span className="search-result-metrics">
                  {model.gated != null ? (
                    <span
                      className="search-result-metric"
                      title={model.gated === "manual" ? t.add.gatedManual : t.add.gatedAuto}
                      aria-label={model.gated === "manual" ? t.add.gatedManual : t.add.gatedAuto}
                    >
                      <LockIcon />
                    </span>
                  ) : null}
                  {model.last_modified != null && model.last_modified !== "" ? (
                    <span
                      className="search-result-metric"
                      title={t.add.updated(formatDate(model.last_modified))}
                      aria-label={t.add.updated(formatDate(model.last_modified))}
                    >
                      <CalendarIcon />
                      <span className="search-result-since" aria-hidden="true">
                        {formatRelativeTime(model.last_modified)}
                      </span>
                      <span className="search-result-date" aria-hidden="true">
                        {formatDate(model.last_modified)}
                      </span>
                    </span>
                  ) : null}
                  {model.parameter_count != null ? (
                    <span
                      className="search-result-metric"
                      aria-label={t.add.parameters(formatInteger(model.parameter_count, "compact"))}
                    >
                      <WeightIcon />
                      <span aria-hidden="true">
                        {formatInteger(model.parameter_count, "compact")}
                      </span>
                    </span>
                  ) : null}
                  <span
                    className="search-result-metric"
                    aria-label={
                      model.downloads == null
                        ? t.add.downloadsUnavailable
                        : t.add.downloadsLabel(model.downloads)
                    }
                  >
                    <DownloadIcon />
                    {model.downloads != null && (
                      <span aria-hidden="true">{formatInteger(model.downloads, "compact")}</span>
                    )}
                  </span>
                  <span
                    className="search-result-metric"
                    aria-label={
                      model.likes == null ? t.add.likesUnavailable : t.add.likesLabel(model.likes)
                    }
                  >
                    <HeartIcon />
                    {model.likes != null && (
                      <span aria-hidden="true">{formatInteger(model.likes, "compact")}</span>
                    )}
                  </span>
                </span>
              </span>
            </Button>
          </li>
        );
      })}
    </ul>
  );
}
