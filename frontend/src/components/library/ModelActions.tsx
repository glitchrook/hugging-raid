import type { MouseEvent } from "react";
import { t } from "../../i18n";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { IconButton } from "../ui/IconButton";
import {
  ExternalIcon,
  PauseIcon,
  PlayIcon,
  RefreshIcon,
  SpinnerIcon,
  TrashIcon,
  UpdateIcon,
} from "../ui/icons";
import type { ModelActions, PendingAction } from "./useModelActions";
import type { DisplayModelState } from "./modelView";

type ModelActionsViewProps = {
  rowState: DisplayModelState;
  actions: ModelActions;
};

/**
 * The reusable model action bar shared by the Library table row, stacked card
 * and Model Detail page header.
 *
 * Always shows the four basic actions in order: View on the Hub (new tab, no
 * confirm), Check for updates (no confirm), Update (with confirm) and Delete
 * (with confirm). When downloading, Pause precedes them; when paused or
 * incomplete, Resume takes Pause's place. A job that waits for the download
 * hours (D31) offers Start now (scheduled only) and Pause, which stops the
 * waiting, in that same slot.
 */
export function ModelActionsView({ rowState, actions }: ModelActionsViewProps) {
  const stop = (callback: () => void) => (event: MouseEvent<HTMLButtonElement>) => {
    event.stopPropagation();
    callback();
  };

  const dialog = dialogProps(actions.pendingAction, actions);
  const canDelete = rowState !== "in_progress";

  return (
    <>
      {actions.waiting !== null && (
        <>
          {actions.waiting === "scheduled" && (
            <IconButton
              icon={<PlayIcon />}
              label={t.job.startNow}
              title={t.job.startNowTooltip}
              disabled={actions.busy}
              onClick={stop(() => void actions.startNow())}
            />
          )}
          <IconButton
            icon={<PauseIcon />}
            label={t.library.actions.pause}
            disabled={actions.busy || actions.repoId === null}
            onClick={stop(() => actions.requestAction("pause"))}
          />
        </>
      )}
      {rowState === "in_progress" && (
        // While the pause takes effect the action is a spinner that says so.
        <IconButton
          icon={actions.pausing ? <SpinnerIcon /> : <PauseIcon />}
          label={actions.pausing ? t.job.pausing : t.library.actions.pause}
          className={actions.pausing ? "is-waiting" : undefined}
          disabled={actions.busy || actions.pausing || actions.repoId === null}
          onClick={stop(() => actions.requestAction("pause"))}
        />
      )}
      {actions.showResume && (
        <>
          <IconButton
            icon={<PlayIcon />}
            label={t.job.continueAction}
            title={actions.continueUnavailable ? t.job.continueUnavailable : t.job.continueTooltip}
            disabled={actions.busy || actions.continueUnavailable}
            onClick={stop(() => actions.requestAction("continue"))}
          />
          {actions.continueUnavailable && (
            <span className="model-action-reason">{t.job.continueUnavailable}</span>
          )}
        </>
      )}
      {actions.hubHref !== null ? (
        <IconButton
          icon={<ExternalIcon />}
          label={t.detail.viewHub}
          href={actions.hubHref}
          target="_blank"
          rel="noreferrer noopener"
          onClick={(event) => event.stopPropagation()}
        />
      ) : (
        <IconButton
          icon={<ExternalIcon />}
          label={t.detail.viewHub}
          title={t.states.hubUnavailable}
          disabled
          onClick={stop(() => undefined)}
        />
      )}
      <IconButton
        icon={actions.checking ? <SpinnerIcon /> : <RefreshIcon />}
        label={t.detail.upstream.checkOne}
        className={actions.checking ? "is-waiting" : undefined}
        title={actions.canUpdate ? undefined : t.states.checkUnavailable}
        disabled={actions.busy || actions.checking || !actions.canUpdate}
        onClick={stop(() => void actions.checkForUpdates())}
      />
      {!actions.canUpdate && (
        <span className="model-action-reason">{t.states.checkUnavailable}</span>
      )}
      <IconButton
        icon={<UpdateIcon />}
        label={t.states.update}
        title={actions.canUpdate ? undefined : t.states.updateUnavailable}
        disabled={actions.busy || !actions.canUpdate}
        onClick={stop(() => actions.requestAction("update"))}
      />
      {!actions.canUpdate && (
        <span className="model-action-reason">{t.states.updateUnavailable}</span>
      )}
      <IconButton
        icon={<TrashIcon />}
        label={t.states.delete}
        variant="danger"
        title={canDelete ? undefined : t.states.deleteUnavailable}
        disabled={actions.busy || !canDelete}
        onClick={stop(() => actions.requestAction("delete"))}
      />
      {!canDelete && <span className="model-action-reason">{t.states.deleteUnavailable}</span>}
      <ConfirmDialog
        open={dialog !== null}
        title={dialog?.title ?? ""}
        message={dialog?.message ?? ""}
        confirmLabel={dialog?.confirmLabel ?? ""}
        confirmVariant={dialog?.confirmVariant}
        cancelLabel={dialog?.cancelLabel}
        onConfirm={() => {
          const run = dialog?.run;
          actions.cancelAction();
          void run?.();
        }}
        onCancel={actions.cancelAction}
      />
    </>
  );
}

type ActionDialog = {
  title: string;
  message: string;
  confirmLabel: string;
  confirmVariant: "danger" | "primary";
  cancelLabel: string;
  run: () => Promise<void>;
};

function dialogProps(pending: PendingAction, actions: ModelActions): ActionDialog | null {
  if (pending === "delete") {
    return {
      title: t.states.deleteTitle,
      message: t.states.deleteMessage(actions.name),
      confirmLabel: t.states.confirmDelete,
      confirmVariant: "danger",
      cancelLabel: t.states.keepIt,
      run: actions.remove,
    };
  }
  if (pending === "update") {
    return {
      title: t.states.updateTitle,
      message: t.states.updateMessage(actions.name),
      confirmLabel: t.states.confirmUpdate,
      confirmVariant: "primary",
      cancelLabel: t.states.cancel,
      run: actions.update,
    };
  }
  if (pending === "pause") {
    return {
      title: t.states.pauseTitle,
      message: t.states.pauseMessage(actions.name),
      confirmLabel: t.states.confirmPause,
      confirmVariant: "primary",
      cancelLabel: t.states.cancel,
      run: actions.pause,
    };
  }
  if (pending === "continue") {
    return {
      title: t.states.continueTitle,
      message: t.states.continueMessage(actions.name),
      confirmLabel: t.states.confirmContinue,
      confirmVariant: "primary",
      cancelLabel: t.states.cancel,
      run: actions.continueArchive,
    };
  }
  return null;
}
