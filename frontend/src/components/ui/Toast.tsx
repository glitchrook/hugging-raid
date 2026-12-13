import { useCallback, useState } from "react";
import type { FocusEvent, ReactNode } from "react";
import { t } from "../../i18n";
import { useToastTimer } from "../../hooks/useToastTimer";
import { IconButton } from "./IconButton";
import { CloseIcon } from "./icons";

export type ToastVariant = "danger" | "warning" | "success" | "info";

export type ToastProps = {
  variant: ToastVariant;
  title: ReactNode;
  message?: ReactNode;
  action?: ReactNode;
  /** Supplying this adds the dismiss control; the timeout always applies. */
  onDismiss?: () => void;
};

/** One polite, transient announcement. It never takes focus when it appears. */
export function Toast({ variant, title, message, action, onDismiss }: ToastProps) {
  const [visible, setVisible] = useState(true);
  const [pointerInside, setPointerInside] = useState(false);
  const [focusInside, setFocusInside] = useState(false);
  const hide = useCallback(() => setVisible(false), []);

  useToastTimer(hide, pointerInside || focusInside);

  const onFocus = useCallback((event: FocusEvent<HTMLDivElement>) => {
    if (event.currentTarget.contains(event.target)) {
      setFocusInside(true);
    }
  }, []);

  const onBlur = useCallback((event: FocusEvent<HTMLDivElement>) => {
    const next = event.relatedTarget;
    if (next === null || !event.currentTarget.contains(next)) {
      setFocusInside(false);
    }
  }, []);

  if (!visible) {
    return null;
  }

  return (
    <div
      className={["toast", `toast--${variant}`].join(" ")}
      role="status"
      aria-live="polite"
      onMouseEnter={() => setPointerInside(true)}
      onMouseLeave={() => setPointerInside(false)}
      onFocus={onFocus}
      onBlur={onBlur}
    >
      <div className="toast-content">
        <strong className="toast-title">{title}</strong>
        {message !== undefined && <p className="toast-message">{message}</p>}
      </div>
      {(action !== undefined || onDismiss !== undefined) && (
        <div className="toast-actions">
          {action}
          {onDismiss !== undefined && (
            <IconButton
              icon={<CloseIcon />}
              label={t.toast.dismiss}
              size="sm"
              onClick={() => {
                onDismiss();
                hide();
              }}
            />
          )}
        </div>
      )}
    </div>
  );
}
