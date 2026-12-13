import type { HTMLAttributes } from "react";

export type BadgeVariant =
  | "complete"
  | "in_progress"
  | "incomplete"
  | "partial"
  | "neutral"
  | "unknown"
  | "warning"
  | "update";

export type BadgeProps = Omit<HTMLAttributes<HTMLSpanElement>, "children"> & {
  variant: BadgeVariant;
  children: string;
};

/** One status chip, with the state's colour coming only from a token. */
export function Badge({ variant, className, ...rest }: BadgeProps) {
  return (
    <span
      className={["badge", `badge--${variant.replace("_", "-")}`, className]
        .filter(Boolean)
        .join(" ")}
      {...rest}
    />
  );
}
