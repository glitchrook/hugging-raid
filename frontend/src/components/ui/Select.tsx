import type { SelectHTMLAttributes } from "react";

export type SelectProps = Omit<SelectHTMLAttributes<HTMLSelectElement>, "className"> & {
  className?: string;
};

/** The one choice control; its label and messages are wired by Field. */
export function Select({ className, ...rest }: SelectProps) {
  return <select className={["select", className].filter(Boolean).join(" ")} {...rest} />;
}
