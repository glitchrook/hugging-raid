import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { t } from "../../i18n";
import { OverflowText } from "./OverflowText";

type Observer = {
  callback: () => void;
  observe: ReturnType<typeof vi.fn>;
  disconnect: ReturnType<typeof vi.fn>;
};

/** A ResizeObserver that reports at once, with the sizes the test gives. */
function fakeLayout(taller: boolean): Observer[] {
  const observers: Observer[] = [];
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe = vi.fn(() => {
        this.callback();
      });
      disconnect = vi.fn();
      callback: () => void = () => {};
      constructor(callback: () => void) {
        this.callback = callback;
        observers.push(this);
      }
    },
  );
  let height = 0;
  Object.defineProperty(HTMLElement.prototype, "clientHeight", {
    configurable: true,
    get: () => (taller ? 80 : height),
  });
  Object.defineProperty(HTMLElement.prototype, "scrollHeight", {
    configurable: true,
    get: () => (taller ? 200 : ((height = 120), height)),
  });
  return observers;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("OverflowText", () => {
  it("writes a sentence that fits in full, with nothing to open", () => {
    fakeLayout(false);
    render(<OverflowText text="downloading 'model.gguf' failed (status 401)" />);

    expect(screen.getByText("downloading 'model.gguf' failed (status 401)")).toBeVisible();
    expect(screen.queryByText(t.errors.showMore)).not.toBeInTheDocument();
    expect(document.querySelector(".is-folded")).toBeNull();
  });

  it("folds a sentence that does not fit, and opens it in full", async () => {
    fakeLayout(true);
    render(<OverflowText text="a very long server sentence" lines={5} />);

    const folded = screen.getByText("a very long server sentence");
    expect(folded).toHaveClass("is-folded");
    expect(folded).toHaveStyle({ WebkitLineClamp: "5" });
    expect(screen.getByText(t.errors.showMore)).toBeInTheDocument();

    fireEvent.click(screen.getByText(t.errors.showMore));

    // Open (the browser says so on its next tick): the same sentence, no
    // longer folded, and nothing left to open.
    await waitFor(() => {
      expect(screen.getByText("a very long server sentence")).not.toHaveClass("is-folded");
    });
    expect(screen.getAllByText("a very long server sentence")).toHaveLength(1);
    expect(screen.queryByText(t.errors.showMore)).not.toBeInTheDocument();
  });
});
