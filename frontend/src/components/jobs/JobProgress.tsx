import type { JobView } from "../../api/endpoints";
import { fileName } from "../../format";
import { formatBytes, t } from "../../i18n";

/** Per-file and overall progress, announced politely when it changes. */
export function JobProgress({ job }: { job: JobView }) {
  const downloading = (job.files ?? []).filter((file) => file.in_flight).length;
  const progress = t.job.progress(
    job.files_done,
    job.files_total,
    formatBytes(job.bytes_done),
    formatBytes(job.bytes_total),
  );

  return (
    <div className="job-progress">
      <p className="muted" aria-live="polite" aria-atomic="true">
        {progress}
      </p>
      <progress
        value={job.bytes_total === 0 ? 1 : job.bytes_done}
        max={job.bytes_total === 0 ? 1 : job.bytes_total}
        aria-label={t.job.overallProgress}
      />
      {/* Up to four files arrive at once, so one "current file" would name one
          of them and hide the rest: the list below says which, and this counts. */}
      {job.running && downloading > 0 && <p>{t.job.downloadingFiles(downloading)}</p>}
      <ol className="file-statuses">
        {(job.files ?? []).map((file) => (
          <li
            key={file.path}
            data-status={file.status}
            data-in-flight={file.in_flight ? "true" : undefined}
          >
            <span className="mono">{fileName(file.path)}</span>
            <span>
              {file.in_flight
                ? t.job.fileReceived(formatBytes(file.received), formatBytes(file.expected_size))
                : formatBytes(file.expected_size)}
            </span>
            <span>{file.in_flight ? t.job.fileDownloading : t.job.fileStatus(file.status)}</span>
            {file.in_flight && (
              <progress
                className="file-progress"
                value={file.received}
                max={file.expected_size === 0 ? 1 : file.expected_size}
                aria-label={t.job.fileProgressLabel(fileName(file.path))}
              />
            )}
          </li>
        ))}
      </ol>
    </div>
  );
}
