import type { InputHTMLAttributes, Ref } from "react";

export type TextInputProps = Omit<InputHTMLAttributes<HTMLInputElement>, "className" | "ref"> & {
  className?: string;
  ref?: Ref<HTMLInputElement>;
};

/** The one text control; its label and messages are wired by Field. */
export function TextInput({ className, ref, ...rest }: TextInputProps) {
  return (
    <input ref={ref} className={["text-input", className].filter(Boolean).join(" ")} {...rest} />
  );
}
