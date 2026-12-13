import type { AnchorHTMLAttributes, ButtonHTMLAttributes } from "react";
import type { ReactNode } from "react";

export type ButtonVariant = "primary" | "secondary" | "danger" | "ghost";
export type ButtonSize = "sm" | "md" | "lg";

type ButtonCommon = {
  variant?: ButtonVariant;
  size?: ButtonSize;
  className?: string;
  icon?: ReactNode;
};

export type ButtonProps =
  | (ButtonCommon &
      Omit<ButtonHTMLAttributes<HTMLButtonElement>, "className"> & {
        href?: undefined;
      })
  | (ButtonCommon &
      Omit<AnchorHTMLAttributes<HTMLAnchorElement>, "className"> & {
        href: string;
      });

const defaultVariant: ButtonVariant = "secondary";
const defaultSize: ButtonSize = "lg";

function buttonClass(variant: ButtonVariant, size: ButtonSize, className?: string): string {
  return ["button", `button--${variant}`, `button--${size}`, className]
    .filter((value) => value !== undefined && value !== "")
    .join(" ");
}

/** The one action control: a button, or a link when it navigates. */
export function Button(props: ButtonProps) {
  const {
    variant = defaultVariant,
    size = defaultSize,
    className,
    icon,
    children,
    ...rest
  } = props;
  const classes = buttonClass(variant, size, className);
  const iconSlot =
    icon === undefined ? null : (
      <span className="button-icon" aria-hidden="true">
        {icon}
      </span>
    );

  if (props.href !== undefined) {
    const anchorRest = rest as Omit<AnchorHTMLAttributes<HTMLAnchorElement>, "className">;
    return (
      <a className={classes} {...anchorRest}>
        {iconSlot}
        {children}
      </a>
    );
  }

  const buttonRest = rest as Omit<ButtonHTMLAttributes<HTMLButtonElement>, "className">;
  return (
    <button type={buttonRest.type ?? "button"} className={classes} {...buttonRest}>
      {iconSlot}
      {children}
    </button>
  );
}
