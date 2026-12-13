import { useId } from "react";
import type { HTMLAttributes, ReactNode } from "react";

export type FieldControlProps = {
  id: string;
  "aria-describedby"?: string;
  "aria-invalid"?: boolean;
};

export type FieldProps = Omit<HTMLAttributes<HTMLDivElement>, "children"> & {
  label: ReactNode;
  control: (props: FieldControlProps) => ReactNode;
  hint?: ReactNode;
  error?: ReactNode;
  inline?: boolean;
  wide?: boolean;
};

/** Label, control, hint and error, wired together with generated ids. */
export function Field({
  label,
  control,
  hint,
  error,
  inline = false,
  wide = false,
  className,
  ...rest
}: FieldProps) {
  const controlId = useId();
  const hintId = useId();
  const errorId = useId();
  const describedIds = [hint === undefined ? null : hintId, error === undefined ? null : errorId]
    .filter((id) => id !== null)
    .join(" ");
  const describedBy = describedIds === "" ? undefined : describedIds;

  return (
    <div
      className={["field", inline ? "field--inline" : null, wide ? "field--wide" : null, className]
        .filter(Boolean)
        .join(" ")}
      {...rest}
    >
      <label htmlFor={controlId}>{label}</label>
      {control({
        id: controlId,
        "aria-describedby": describedBy,
        "aria-invalid": error === undefined ? undefined : true,
      })}
      {hint !== undefined && (
        <p className="field-hint" id={hintId}>
          {hint}
        </p>
      )}
      {error !== undefined && (
        <p className="field-error" id={errorId}>
          {error}
        </p>
      )}
    </div>
  );
}
