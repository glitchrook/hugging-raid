import type { ReactNode } from "react";
import { errorDetails, errorMessage, t } from "../../i18n";
import { OverflowText } from "./OverflowText";

export type NoticeVariant = "info" | "success" | "warning" | "danger";

export type NoticeProps = {
  variant?: NoticeVariant;
  title?: ReactNode;
  message?: ReactNode;
  /** An API error: the code chooses the message and the sentence is a detail. */
  error?: unknown;
  /** Any other server sentence that must stay under the disclosure. */
  details?: ReactNode;
  action?: ReactNode;
  className?: string;
  /**
   * Write the details out instead of keeping them behind a disclosure: for a
   * sentence the owner must read to know what went wrong (owner, 2026-12-11).
   * Longer than five lines, the rest waits behind "Show more".
   */
  inlineDetails?: boolean;
};

/** The one message surface, replacing every hand-written error notice. */
export function Notice({
  variant = "info",
  title,
  message,
  error,
  details,
  action,
  className,
  inlineDetails = false,
}: NoticeProps) {
  const shownMessage = message ?? (error !== undefined ? errorMessage(error) : null);
  const shownDetails = details ?? (error !== undefined ? errorDetails(error) : null);

  return (
    <div
      className={["notice", `notice--${variant}`, className].filter(Boolean).join(" ")}
      role="status"
      aria-live="polite"
    >
      {title !== undefined && <strong>{title}</strong>}
      {shownMessage !== null && <p>{shownMessage}</p>}
      {shownDetails !== null &&
        shownDetails !== undefined &&
        (inlineDetails ? (
          <OverflowText text={shownDetails} />
        ) : (
          <details className="notice-details">
            <summary>{t.errors.details}</summary>
            <p>{shownDetails}</p>
          </details>
        ))}
      {action}
    </div>
  );
}
