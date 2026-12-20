import { useEffect, useRef } from "react";
import type { ReactNode } from "react";

export type ModalProps = {
  open: boolean;
  /** The id of the element that names the dialog. */
  labelledBy: string;
  className?: string;
  /** Escape and a click on the backdrop. */
  onClose: () => void;
  children: ReactNode;
};

/**
 * The browser's own modal `dialog` (owner, 2026-12-09): focus moves into it,
 * nothing behind it can be clicked, and Escape and the backdrop close it.
 * `ConfirmDialog` and the download hours are built on this shape.
 */
export function Modal({ open, labelledBy, className, onClose, children }: ModalProps) {
  const ref = useRef<HTMLDialogElement>(null);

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
      className={className}
      aria-labelledby={labelledBy}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      onClick={(event) => {
        // It can sit inside a row whose whole surface is a click target: none
        // of this reaches it.
        event.stopPropagation();
        if (event.target === event.currentTarget) {
          onClose(); // the backdrop, around the dialog's own box
        }
      }}
    >
      {children}
    </dialog>
  );
}
