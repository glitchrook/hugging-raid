import type { ReactNode } from "react";

export type EmptyStateProps = {
  icon?: ReactNode;
  title: ReactNode;
  body?: ReactNode;
  action?: ReactNode;
  className?: string;
};

/** A quiet place for no results, with room for exactly one next action. */
export function EmptyState({ icon, title, body, action, className }: EmptyStateProps) {
  return (
    <div className={["empty", className].filter(Boolean).join(" ")}>
      {icon !== undefined && (
        <span className="empty-icon" aria-hidden="true">
          {icon}
        </span>
      )}
      <h3>{title}</h3>
      {body !== undefined && <p>{body}</p>}
      {action}
    </div>
  );
}
