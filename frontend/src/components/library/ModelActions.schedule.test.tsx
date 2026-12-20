import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { t } from "../../i18n";
import { ModelActionsView } from "./ModelActions";
import type { ModelActions } from "./useModelActions";

/** The actions of a settled, complete archive; each test changes what it needs. */
function actions(overrides: Partial<ModelActions> = {}): ModelActions {
  return {
    busy: false,
    checking: false,
    pendingAction: null,
    actionError: null,
    entry: null,
    job: null,
    name: "org/model",
    modelName: "model",
    laboratory: "org",
    repoId: "org/model",
    hubHref: "https://huggingface.co/org/model",
    rowState: "incomplete",
    stateLabel: t.states.scheduled,
    pausing: false,
    canUpdate: false,
    showResume: false,
    waiting: null,
    continueUnavailable: false,
    checkForUpdates: vi.fn(),
    update: vi.fn(),
    pause: vi.fn(),
    continueArchive: vi.fn(),
    startNow: vi.fn(),
    remove: vi.fn(),
    requestAction: vi.fn(),
    cancelAction: vi.fn(),
    ...overrides,
  };
}

describe("a job that waits for the download hours", () => {
  it("offers Start now and Pause while it is scheduled, and no Resume", () => {
    render(<ModelActionsView rowState="incomplete" actions={actions({ waiting: "scheduled" })} />);

    expect(screen.queryByRole("button", { name: t.job.continueAction })).not.toBeInTheDocument();
    const startNow = screen.getByRole("button", { name: t.job.startNow });
    expect(startNow).toHaveAttribute("title", t.job.startNowTooltip);
    expect(screen.getAllByRole("button", { name: t.library.actions.pause })).toHaveLength(1);
    // Update, the check and Delete follow the usual rule for a settled job.
    expect(screen.getByRole("button", { name: t.states.update })).toBeDisabled();
    expect(screen.getByRole("button", { name: t.states.delete })).toBeEnabled();
  });

  it("offers only Pause while it is suspended: it begins by itself", () => {
    render(<ModelActionsView rowState="incomplete" actions={actions({ waiting: "suspended" })} />);

    expect(screen.queryByRole("button", { name: t.job.startNow })).not.toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: t.library.actions.pause })).toHaveLength(1);
  });

  it("starts now at once, with no confirmation", () => {
    const startNow = vi.fn();
    render(
      <ModelActionsView
        rowState="incomplete"
        actions={actions({ waiting: "scheduled", startNow })}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: t.job.startNow }));

    expect(startNow).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});
