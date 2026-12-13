import { formatBytes, t } from "../../i18n";

type StorageBarProps = {
  /** What the archived models take on disk, summed over the list. */
  archived: number;
  free: number;
  /** The archive root's size; without it, the bar covers the two others only. */
  total: number | null | undefined;
};

/**
 * One bar of the disk the archive lives on (owner, 2026-12-11: one bare
 * number there could be read as either the archive's size or the free space).
 *
 * Three parts, left to right: the archived models, everything else on that
 * disk, and what is free. Next to it the archive's size against the disk's;
 * the hover description names every part.
 */
export function StorageBar({ archived, free, total }: StorageBarProps) {
  const capacity = total !== null && total !== undefined && total > 0 ? total : archived + free;
  const other = Math.max(0, capacity - free - archived);
  const share = (bytes: number) => (capacity > 0 ? `${(bytes / capacity) * 100}%` : "0%");

  const label = t.library.storageLabel(
    formatBytes(archived),
    formatBytes(other),
    formatBytes(free),
    formatBytes(capacity),
  );
  return (
    <span className="storage-bar" role="img" title={label} aria-label={label}>
      <span className="storage-track" aria-hidden="true">
        <span className="storage-fill storage-fill--archived" style={{ width: share(archived) }} />
        <span className="storage-fill storage-fill--other" style={{ width: share(other) }} />
        <span className="storage-fill storage-fill--free" style={{ width: share(free) }} />
      </span>
      <span className="storage-text">
        {t.library.storageShort(formatBytes(archived), formatBytes(capacity))}
      </span>
    </span>
  );
}
