import { useId, useState } from "react";
import { useMediaQuery } from "../../hooks/useMediaQuery";
import { formatBytes, t } from "../../i18n";
import type { ModelDetail } from "../../api/endpoints";
import { IconButton } from "../ui/IconButton";
import { ChevronRightIcon } from "../ui/icons";

/** Block 5: List of Files behind an accordion; table on desktop, stacked lines below 800px. */
export function FileTable({ detail }: { detail: ModelDetail }) {
  const [open, setOpen] = useState(false);
  const stacked = useMediaQuery("(max-width: 799px)");
  const contentId = useId();
  const files = detail.files ?? [];

  return (
    <section className="detail-block files-block">
      <div className="files-block-header" onClick={() => setOpen((current) => !current)}>
        <IconButton
          icon={<ChevronRightIcon />}
          label={open ? t.detail.hideFiles : t.detail.showFiles}
          className="details-toggle"
          aria-expanded={open}
          aria-controls={contentId}
          onClick={(event) => {
            event.stopPropagation();
            setOpen((current) => !current);
          }}
        />
        <h3>{t.detail.filesTitle}</h3>
      </div>
      {open && (
        <div id={contentId} className="files-block-content">
          {stacked ? (
            <ul className="file-list" aria-label={t.detail.filesCaption}>
              {files.map((file) => (
                <li key={file.path} className="file-list-item">
                  <span className="mono file-list-name">{file.path}</span>
                  <span className="file-list-meta">
                    <span>{formatBytes(file.size)}</span>
                    <span aria-hidden="true">{t.detail.metaSeparator}</span>
                    <span className="mono" title={file.sha256}>
                      {t.states.shortRevision(file.sha256)}
                    </span>
                  </span>
                </li>
              ))}
              {files.length === 0 && <li className="file-list-empty muted">{t.detail.noFiles}</li>}
            </ul>
          ) : (
            <table className="file-table" aria-label={t.detail.filesCaption}>
              <thead>
                <tr>
                  <th scope="col">{t.detail.filesName}</th>
                  <th scope="col">{t.detail.filesSize}</th>
                  <th scope="col">{t.detail.filesHash}</th>
                </tr>
              </thead>
              <tbody>
                {files.map((file) => (
                  <tr key={file.path}>
                    <td className="mono">{file.path}</td>
                    <td>{formatBytes(file.size)}</td>
                    <td className="mono" title={file.sha256}>
                      {t.states.shortRevision(file.sha256)}
                    </td>
                  </tr>
                ))}
                {files.length === 0 && (
                  <tr>
                    <td colSpan={3}>{t.detail.noFiles}</td>
                  </tr>
                )}
              </tbody>
            </table>
          )}
        </div>
      )}
    </section>
  );
}
