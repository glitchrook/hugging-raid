import { useCallback, useId, useState } from "react";
import type { FormEvent } from "react";
import { getDownloadHours, putDownloadHours } from "../api/endpoints";
import type { DownloadHours } from "../api/endpoints";
import { useAsync } from "../hooks/useAsync";
import { formatTime, t } from "../i18n";
import { Button } from "./ui/Button";
import { Checkbox } from "./ui/Checkbox";
import { Field } from "./ui/Field";
import { Modal } from "./ui/Modal";
import { Notice } from "./ui/Notice";
import { TextInput } from "./ui/TextInput";

/** What the owner is editing: an enabled window, or no schedule at all. */
type Draft = { enabled: boolean; start: string; end: string };

/** The window a checkbox turned on offers first (owner, 2026-12-19). */
const FIRST_WINDOW = { start: "00:00", end: "06:00" };
const NO_SCHEDULE: Draft = { enabled: false, start: "00:00", end: "00:00" };

type DownloadHoursDialogProps = {
  open: boolean;
  onClose: () => void;
};

/**
 * The download hours (D30): one window a day, in a modal opened by the clock
 * in the header. The owner edits a draft; only Apply saves it, and Close,
 * Escape and the backdrop drop what was not applied. Two equal times are no
 * schedule, and the checkbox says so once they are applied.
 *
 * App mounts it at each opening, so its first read is what an opening costs:
 * the hours change only here, but the container's clock and time zone do.
 */
export function DownloadHoursDialog({ open, onClose }: DownloadHoursDialogProps) {
  const titleId = useId();
  const [answer, setAnswer] = useState<DownloadHours | null>(null);
  const [saved, setSaved] = useState<Draft>({ ...NO_SCHEDULE });
  const [draft, setDraft] = useState<Draft>({ ...NO_SCHEDULE });
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<unknown>(null);

  const adopt = useCallback((hours: DownloadHours) => {
    const next: Draft = { enabled: hours.enabled, start: hours.start, end: hours.end };
    setAnswer(hours);
    setSaved(next);
    setDraft(next);
  }, []);

  const reading = useAsync(async () => {
    const hours = await getDownloadHours();
    adopt(hours);
    return hours;
  });
  const loadError = reading.error;
  const busy = reading.loading || saving;

  const dirty =
    draft.enabled !== saved.enabled || draft.start !== saved.start || draft.end !== saved.end;

  const setEnabled = (enabled: boolean) => {
    setSaveError(null);
    setDraft(enabled ? { enabled: true, ...FIRST_WINDOW } : { ...NO_SCHEDULE });
  };

  const apply = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!dirty || busy || answer === null) {
      return;
    }
    setSaving(true);
    setSaveError(null);
    try {
      // Two equal times mean no schedule (D30): they are saved as midnight.
      const scheduled = draft.enabled && draft.start !== draft.end;
      const start = scheduled ? draft.start : "00:00";
      const end = scheduled ? draft.end : "00:00";
      adopt(await putDownloadHours(start, end));
    } catch (error) {
      setSaveError(error);
    } finally {
      setSaving(false);
    }
  };

  const status = (hours: DownloadHours): string => {
    const now = formatTime(hours.zone.now, hours.zone.utc_offset_minutes);
    if (!hours.enabled) {
      return t.hours.nowAlways(now);
    }
    return hours.open ? t.hours.nowOpen(now) : t.hours.nowClosed(now);
  };

  return (
    <Modal
      open={open}
      labelledBy={titleId}
      className="confirm-dialog hours-dialog"
      onClose={onClose}
    >
      <h2 id={titleId}>{t.hours.title}</h2>
      <p>{t.hours.intro}</p>
      {loadError !== null && (
        <Notice
          variant="danger"
          title={t.hours.loadError}
          error={loadError}
          action={
            <Button onClick={() => void reading.reload()} disabled={busy}>
              {t.states.retry}
            </Button>
          }
        />
      )}
      {answer !== null && (
        <p className="hours-status">
          <span>
            {t.hours.zone(answer.zone.name, utcOffset(answer.zone.utc_offset_minutes))}
            {answer.zone.known ? "" : ` ${t.hours.unknownZone(answer.zone.name)}`}
          </span>
          <br />
          <span>{status(answer)}</span>
        </p>
      )}
      <form className="hours-form" onSubmit={(event) => void apply(event)}>
        <div className="hours-enable">
          <Checkbox
            id={`${titleId}-enable`}
            checked={draft.enabled}
            disabled={busy || answer === null}
            onChange={(event) => setEnabled(event.currentTarget.checked)}
          />
          <label htmlFor={`${titleId}-enable`}>{t.hours.enable}</label>
        </div>
        <div className="hours-fields">
          <Field
            label={t.hours.from}
            control={(props) => (
              <TextInput
                {...props}
                type="time"
                value={draft.start}
                disabled={busy || !draft.enabled}
                onChange={(event) => {
                  const value = event.currentTarget.value;
                  setDraft((current) => ({ ...current, start: value }));
                }}
              />
            )}
          />
          <Field
            label={t.hours.to}
            control={(props) => (
              <TextInput
                {...props}
                type="time"
                value={draft.end}
                disabled={busy || !draft.enabled}
                onChange={(event) => {
                  const value = event.currentTarget.value;
                  setDraft((current) => ({ ...current, end: value }));
                }}
              />
            )}
          />
        </div>
        {saveError !== null && (
          <Notice variant="danger" title={t.hours.saveError} error={saveError} />
        )}
        <div className="actions confirm-dialog-actions">
          <Button type="submit" variant="primary" disabled={busy || !dirty || answer === null}>
            {t.hours.apply}
          </Button>
          <Button onClick={onClose}>{t.hours.close}</Button>
        </div>
      </form>
    </Modal>
  );
}

/** `120` becomes `+2`, `-330` becomes `-5:30`. */
function utcOffset(minutes: number): string {
  const sign = minutes < 0 ? "-" : "+";
  const absolute = Math.abs(minutes);
  const hours = Math.floor(absolute / 60);
  const rest = absolute % 60;
  return `${sign}${hours}${rest === 0 ? "" : `:${String(rest).padStart(2, "0")}`}`;
}
