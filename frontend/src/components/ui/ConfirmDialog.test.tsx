import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { t } from "../../i18n";
import { ConfirmDialog } from "./ConfirmDialog";

function renderDialog(open = true) {
  const onConfirm = vi.fn();
  const onCancel = vi.fn();
  const view = render(
    <div onClick={vi.fn()}>
      <ConfirmDialog
        open={open}
        title={t.states.deleteTitle}
        message={t.states.deleteMessage("org/model")}
        confirmLabel={t.states.confirmDelete}
        onConfirm={onConfirm}
        onCancel={onCancel}
      />
    </div>,
  );
  return { ...view, onConfirm, onCancel };
}

describe("ConfirmDialog", () => {
  it("is not there before the action is asked for, and opens as a named dialog", () => {
    const { rerender } = renderDialog(false);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    rerender(
      <ConfirmDialog
        open
        title={t.states.deleteTitle}
        message="gone"
        confirmLabel={t.states.confirmDelete}
        onConfirm={vi.fn()}
        onCancel={vi.fn()}
      />,
    );
    const dialog = screen.getByRole("dialog", { name: t.states.deleteTitle });
    expect(dialog).toHaveAttribute("open");
    expect(dialog).toHaveTextContent("gone");
  });

  it("confirms only through its own words", () => {
    const { onConfirm, onCancel } = renderDialog();

    fireEvent.click(screen.getByRole("button", { name: t.states.confirmDelete }));

    expect(onConfirm).toHaveBeenCalledTimes(1);
    expect(onCancel).not.toHaveBeenCalled();
  });

  it("keeps the model on Keep it, on Escape and on the backdrop", () => {
    const { onConfirm, onCancel } = renderDialog();

    fireEvent.click(screen.getByRole("button", { name: t.states.keepIt }));
    // Escape: the browser fires `cancel` on an open modal dialog.
    fireEvent(screen.getByRole("dialog"), new Event("cancel", { bubbles: true, cancelable: true }));
    fireEvent.click(screen.getByRole("dialog"));

    expect(onCancel).toHaveBeenCalledTimes(3);
    expect(onConfirm).not.toHaveBeenCalled();
  });

  it("keeps its clicks from what surrounds it, as a row that toggles", () => {
    const around = vi.fn();
    render(
      <div onClick={around}>
        <ConfirmDialog
          open
          title={t.states.deleteTitle}
          message="gone"
          confirmLabel={t.states.confirmDelete}
          onConfirm={vi.fn()}
          onCancel={vi.fn()}
        />
      </div>,
    );

    fireEvent.click(screen.getByRole("button", { name: t.states.keepIt }));

    expect(around).not.toHaveBeenCalled();
  });

  it("supports a primary confirm button and custom cancel words", () => {
    render(
      <ConfirmDialog
        open
        title={t.states.updateTitle}
        message={t.states.updateMessage("org/model")}
        confirmLabel={t.states.confirmUpdate}
        confirmVariant="primary"
        cancelLabel={t.states.cancel}
        onConfirm={vi.fn()}
        onCancel={vi.fn()}
      />,
    );

    expect(screen.getByRole("button", { name: t.states.confirmUpdate })).toHaveClass(
      "button--primary",
    );
    expect(screen.getByRole("button", { name: t.states.cancel })).toBeInTheDocument();
  });
});
