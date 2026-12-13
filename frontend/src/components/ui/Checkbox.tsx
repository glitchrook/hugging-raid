import type { InputHTMLAttributes } from "react";

export type CheckboxProps = Omit<InputHTMLAttributes<HTMLInputElement>, "type" | "className"> & {
  className?: string;
};

/** The one file-selection control; its label is supplied by the file picker. */
export function Checkbox({ className, ...rest }: CheckboxProps) {
  return (
    <input
      type="checkbox"
      className={["checkbox", className].filter(Boolean).join(" ")}
      {...rest}
    />
  );
}
