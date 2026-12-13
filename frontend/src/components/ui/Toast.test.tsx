import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { toastDurationMs } from "../../hooks/useToastTimer";
import { t } from "../../i18n";
import { IconButton } from "./IconButton";
import { RefreshIcon } from "./icons";
import { Toast } from "./Toast";

afterEach(() => {
  vi.useRealTimers();
});

describe("Toast", () => {
  it("renders one polite status and does not take focus", () => {
    const before = document.activeElement;

    render(
      <Toast
        variant="danger"
        title="Backend unreachable"
        message="The archive is not affected."
        action={
          <IconButton icon={<RefreshIcon />} label={t.states.retry} onClick={() => undefined} />
        }
        onDismiss={() => undefined}
      />,
    );

    const toast = screen.getByRole("status");
    expect(toast).toHaveAttribute("aria-live", "polite");
    expect(toast).toHaveTextContent("Backend unreachable");
    expect(toast).toHaveTextContent("The archive is not affected.");
    expect(screen.getByRole("button", { name: t.states.retry })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: t.toast.dismiss })).toBeInTheDocument();
    expect(document.activeElement).toBe(before);
  });

  it("dismisses on request", () => {
    render(<Toast variant="info" title="Finished" onDismiss={() => undefined} />);

    fireEvent.click(screen.getByRole("button", { name: t.toast.dismiss }));

    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("hides itself after the timer", async () => {
    vi.useFakeTimers();
    render(<Toast variant="success" title="Finished" />);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(toastDurationMs - 1);
    });
    expect(screen.getByRole("status")).toBeInTheDocument();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("pauses while the pointer is over it and restarts when it leaves", async () => {
    vi.useFakeTimers();
    render(<Toast variant="warning" title="Checking" />);
    const toast = screen.getByRole("status");

    fireEvent.mouseEnter(toast);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(toastDurationMs * 2);
    });
    expect(screen.getByRole("status")).toBeInTheDocument();

    fireEvent.mouseLeave(toast);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(toastDurationMs - 1);
    });
    expect(screen.getByRole("status")).toBeInTheDocument();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("pauses while it contains focus and restarts when focus leaves", async () => {
    vi.useFakeTimers();
    render(
      <Toast
        variant="danger"
        title="Backend unreachable"
        action={
          <IconButton icon={<RefreshIcon />} label={t.states.retry} onClick={() => undefined} />
        }
      />,
    );
    const retry = screen.getByRole("button", { name: t.states.retry });
    retry.focus();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(toastDurationMs * 2);
    });
    expect(screen.getByRole("status")).toBeInTheDocument();

    fireEvent.blur(retry, { relatedTarget: document.body });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(toastDurationMs - 1);
    });
    expect(screen.getByRole("status")).toBeInTheDocument();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });
});
