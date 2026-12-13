import { useState, type KeyboardEvent } from "react";
import { ApiError } from "../../api/client";
import { errorMessage, t } from "../../i18n";
import { Button } from "../ui/Button";
import { Field } from "../ui/Field";
import { IconButton } from "../ui/IconButton";
import { Notice } from "../ui/Notice";
import { TextInput } from "../ui/TextInput";
import { CloseIcon } from "../ui/icons";
import type { EditableField, EditableValue } from "./useEditField";

type EditFieldFormProps = {
  field: EditableField;
  label: string;
  initialText: string;
  saving: boolean;
  error: unknown;
  onSave: (value: EditableValue) => void;
  onCancel: () => void;
};

/** The one-field edit form shown in place of a detail value. */
export function EditFieldForm({
  field,
  label,
  initialText,
  saving,
  error,
  onSave,
  onCancel,
}: EditFieldFormProps) {
  const [text, setText] = useState(initialText);
  const [invalidNumber, setInvalidNumber] = useState(false);
  const notArchived = error instanceof ApiError && error.status === 404;

  const submit = () => {
    if (field === "parameter_count") {
      const count = Number(text.trim());
      if (!Number.isFinite(count) || count <= 0) {
        setInvalidNumber(true);
        return;
      }
      // Rounded: 4.1 × 10⁹ in floating point is 4099999999.9999995, which the
      // backend would rightly refuse as not an integer.
      onSave(Math.round(count * 1_000_000_000));
      return;
    }
    if (field === "license") {
      onSave(text.trim() === "" ? null : text.trim());
      return;
    }
    // Deliberately simple: comma-separated text, trimmed, without blanks or duplicates.
    const values = [
      ...new Set(
        text
          .split(",")
          .map((value) => value.trim())
          .filter(Boolean),
      ),
    ];
    onSave(values);
  };

  const keyDown = (event: KeyboardEvent<HTMLFormElement>) => {
    if (event.key === "Escape" && !saving) {
      event.preventDefault();
      onCancel();
    }
  };

  return (
    <form
      className="edit-field-form"
      onKeyDown={keyDown}
      onSubmit={(event) => {
        event.preventDefault();
        setInvalidNumber(false);
        submit();
      }}
    >
      <Field
        label={label}
        hint={
          field === "parameter_count"
            ? t.detail.edit.parametersHint
            : field === "license"
              ? undefined
              : t.detail.edit.listHint
        }
        error={invalidNumber ? t.detail.edit.invalidNumber : undefined}
        control={(controlProps) => (
          <TextInput
            {...controlProps}
            value={text}
            placeholder={label}
            inputMode={field === "parameter_count" ? "decimal" : undefined}
            autoFocus
            disabled={saving}
            onChange={(event) => {
              setText(event.target.value);
              setInvalidNumber(false);
            }}
          />
        )}
      />
      {(invalidNumber || error !== null) && (
        <Notice
          variant="danger"
          title={error === null ? undefined : t.detail.edit.saveFailedTitle}
          message={
            error === null
              ? undefined
              : notArchived
                ? `${errorMessage(error)} ${t.detail.edit.notArchived}`
                : undefined
          }
          error={error === null ? undefined : error}
        />
      )}
      <div className="edit-field-actions">
        <Button type="submit" size="sm" disabled={saving}>
          {saving ? t.detail.edit.saving : t.detail.edit.save}
        </Button>
        <IconButton
          icon={<CloseIcon />}
          label={t.detail.edit.cancel}
          variant="ghost"
          size="sm"
          disabled={saving}
          onClick={onCancel}
        />
      </div>
    </form>
  );
}
