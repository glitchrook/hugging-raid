import type { AnchorHTMLAttributes, ButtonHTMLAttributes } from "react";
import type { ReactNode } from "react";
import { Button } from "./Button";
import type { ButtonSize, ButtonVariant } from "./Button";

type IconButtonCommon = {
  icon: ReactNode;
  label: string;
  variant?: ButtonVariant;
  size?: ButtonSize;
  className?: string;
};

export type IconButtonProps =
  | (IconButtonCommon &
      Omit<ButtonHTMLAttributes<HTMLButtonElement>, "children"> & {
        href?: undefined;
      })
  | (IconButtonCommon &
      Omit<AnchorHTMLAttributes<HTMLAnchorElement>, "children"> & {
        href: string;
      });

/**
 * An action shown as an icon. Its name is the label, never the tooltip alone;
 * and the label is also the pointer tooltip.
 */
export function IconButton({
  icon,
  label,
  variant = "secondary",
  size = "lg",
  className,
  ...rest
}: IconButtonProps) {
  if ("href" in rest && rest.href !== undefined) {
    const { href, ...anchorRest } = rest;
    return (
      <Button
        {...anchorRest}
        href={href}
        variant={variant}
        size={size}
        icon={icon}
        className={["icon-button", className].filter(Boolean).join(" ")}
        aria-label={label}
        title={anchorRest.title ?? label}
      />
    );
  }
  return (
    <Button
      {...rest}
      variant={variant}
      size={size}
      icon={icon}
      className={["icon-button", className].filter(Boolean).join(" ")}
      aria-label={label}
      title={rest.title ?? label}
    />
  );
}
