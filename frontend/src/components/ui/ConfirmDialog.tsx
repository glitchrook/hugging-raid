import { useEffect, useId, useRef } from "react";
import type { ReactNode } from "react";
import { t } from "../../i18n";
import { Button } from "./Button";

type ConfirmDialogProps = {
  open: boolean;
  title: string;
  message: ReactNode;
  confirmLabel: string;
  confirmVariant?: "danger" | "primary";
  cancelLabel?: string;
  onConfirm: () => void;
  onCancel: () => void;
};

/**
 * The one confirmation for a destructive action: a modal dialog with the
 * words of the action on it (owner, 2026-12-09). Until then a delete was two
 * icons in the same place, so a double click removed a model.
 *
 * It is the browser's own modal `dialog`: focus moves into it, nothing behind
 * it can be clicked, Escape and a click on the backdrop keep the model.
 */
export function ConfirmDialog({
  open,
  title,
  message,
  confirmLabel,
  confirmVariant = "danger",
  cancelLabel = t.states.keepIt,
  onConfirm,
  onCancel,
}: ConfirmDialogProps) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  useEffect(() => {
    const dialog = ref.current;
    if (dialog === null) {
      return;
    }
    if (open && !dialog.open) {
      if (typeof dialog.showModal === "function") {
        dialog.showModal();
      } else {
        dialog.setAttribute("open", ""); // a DOM without modal dialogs (tests)
      }
    } else if (!open && dialog.open) {
      if (typeof dialog.close === "function") {
        dialog.close();
      } else {
        dialog.removeAttribute("open");
      }
    }
  }, [open]);

  return (
    <dialog
      ref={ref}
      className="confirm-dialog"
      aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault();
        onCancel();
      }}
      onClick={(event) => {
        // The dialog can sit inside a row whose whole surface is a click
        // target: none of this reaches it.
        event.stopPropagation();
        if (event.target === event.currentTarget) {
          onCancel(); // the backdrop, around the dialog's own box
        }
      }}
    >
      <h2 id={titleId}>{title}</h2>
      <p>{message}</p>
      <div className="actions confirm-dialog-actions">
        <Button variant={confirmVariant} onClick={onConfirm}>
          {confirmLabel}
        </Button>
        <Button onClick={onCancel}>{cancelLabel}</Button>
      </div>
    </dialog>
  );
}
