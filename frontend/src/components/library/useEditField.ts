import { useCallback, useState } from "react";
import {
  deleteEdits,
  getDetail,
  putEdits,
  type EditsPut,
  type UserEdits,
} from "../../api/endpoints";

export const editableFields = [
  "format",
  "quantization",
  "runtime",
  "license",
  "parameter_count",
  "tags",
] as const;

export type EditableField = (typeof editableFields)[number];
export type EditableValue = string | number | string[] | null;

export type EditFieldController = {
  activeField: EditableField | null;
  saving: boolean;
  error: unknown;
  open: (field: EditableField) => void;
  cancel: () => void;
  save: (field: EditableField, value: EditableValue) => void;
  reset: (field: EditableField) => void;
};

type UseEditFieldProps = {
  dirName: string;
  edits: UserEdits | null | undefined;
  onSaved: (detail: Awaited<ReturnType<typeof getDetail>>) => void;
};

/** Own the one open edit form and its PUT-or-DELETE decision. */
export function useEditField({ dirName, edits, onSaved }: UseEditFieldProps): EditFieldController {
  const [activeField, setActiveField] = useState<EditableField | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const open = useCallback((field: EditableField) => {
    setActiveField(field);
    setError(null);
  }, []);

  const cancel = useCallback(() => {
    setActiveField(null);
    setError(null);
  }, []);

  const save = useCallback(
    (field: EditableField, value: EditableValue) => {
      const next: EditsPut = { ...(edits ?? {}), [field]: value };
      const hasEdit = editableFields.some(
        (candidate) => next[candidate] !== null && next[candidate] !== undefined,
      );

      setSaving(true);
      setError(null);
      void (async () => {
        try {
          if (hasEdit) {
            await putEdits(dirName, next);
          } else {
            await deleteEdits(dirName);
          }
          const detail = await getDetail(dirName);
          setActiveField(null);
          onSaved(detail);
        } catch (saveError) {
          setError(saveError);
        } finally {
          setSaving(false);
        }
      })();
    },
    [dirName, edits, onSaved],
  );

  const reset = useCallback(
    (field: EditableField) => {
      save(field, null);
    },
    [save],
  );

  return { activeField, saving, error, open, cancel, save, reset };
}
