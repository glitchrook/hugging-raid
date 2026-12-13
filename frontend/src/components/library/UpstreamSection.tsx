import { useId } from "react";
import type { ModelDetail } from "../../api/endpoints";
import { formatDateTime, formatInteger, t } from "../../i18n";
import { Notice } from "../ui/Notice";
import { DownloadIcon, HeartIcon } from "../ui/icons";

type UpstreamSectionProps = {
  detail: ModelDetail;
};

/** Block 2: the last upstream answer (Revision, Uploaded, Modified, Clout). */
export function UpstreamSection({ detail }: UpstreamSectionProps) {
  const headingId = useId();
  const update = detail.update ?? null;
  const upstreamRevision = update?.upstream_revision ?? null;

  return (
    <section className="detail-block upstream" aria-labelledby={headingId}>
      <div className="detail-block-heading">
        <h3 id={headingId}>{t.detail.upstream.title}</h3>
      </div>
      {update === null ? (
        <p className="muted">{t.detail.upstream.neverChecked}</p>
      ) : (
        <dl className="detail-grid">
          <div className="field">
            <dt>{t.detail.upstream.revision}</dt>
            <dd className="mono" title={upstreamRevision ?? undefined}>
              {upstreamRevision === null
                ? t.states.unknown
                : t.states.shortRevision(upstreamRevision)}
            </dd>
          </div>
          <div className="field">
            <dt>{t.detail.upstream.uploaded}</dt>
            <dd>{formatDateTime(update.created_at)}</dd>
          </div>
          <div className="field">
            <dt>{t.detail.upstream.modified}</dt>
            <dd>{formatDateTime(update.last_modified)}</dd>
          </div>
          <div className="field">
            <dt>{t.detail.upstream.clout}</dt>
            <dd className="upstream-clout">
              <span
                className="clout-stat"
                aria-label={
                  update.likes == null ? t.hub.likesUnavailable : t.hub.likesLabel(update.likes)
                }
                title={
                  update.likes == null ? t.hub.likesUnavailable : t.hub.likesLabel(update.likes)
                }
              >
                <HeartIcon size={16} />
                <span aria-hidden="true">
                  {update.likes == null ? t.states.unknown : formatInteger(update.likes, "compact")}
                </span>
              </span>
              <span
                className="clout-stat"
                aria-label={
                  update.downloads == null
                    ? t.hub.downloadsUnavailable
                    : t.hub.downloadsLabel(update.downloads)
                }
                title={
                  update.downloads == null
                    ? t.hub.downloadsUnavailable
                    : t.hub.downloadsLabel(update.downloads)
                }
              >
                <DownloadIcon size={16} />
                <span aria-hidden="true">
                  {update.downloads == null
                    ? t.states.unknown
                    : formatInteger(update.downloads, "compact")}
                </span>
              </span>
            </dd>
          </div>
        </dl>
      )}
      {update?.status === "gone" && (
        <Notice
          className="upstream-notice"
          variant="warning"
          message={t.detail.upstream.gone(update.requested_revision)}
        />
      )}
      {update?.status === "rate_limited" && (
        <Notice
          className="upstream-notice"
          message={t.detail.upstream.rateLimited(formatDateTime(update.checked_at))}
        />
      )}
      {update?.status === "unreachable" && (
        <Notice
          className="upstream-notice"
          message={t.detail.upstream.unreachable(formatDateTime(update.checked_at))}
        />
      )}
    </section>
  );
}
