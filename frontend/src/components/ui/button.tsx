import { LoaderCircle } from "lucide-react";
import type { ComponentProps, ReactNode } from "react";
import Link from "next/link";
import { cn } from "@/lib/utils/cn";

export type ButtonVariant =
  "primary" | "secondary" | "outline" | "ghost" | "dark";
export type ButtonSize = "sm" | "md" | "lg";

type ButtonOptions = {
  variant?: ButtonVariant;
  size?: ButtonSize;
  loading?: boolean;
  leadingIcon?: ReactNode;
  trailingIcon?: ReactNode;
};

export type ButtonProps = ComponentProps<"button"> & ButtonOptions;

export function Button({
  children,
  className,
  disabled,
  leadingIcon,
  loading = false,
  size = "md",
  trailingIcon,
  type = "button",
  variant = "primary",
  ...props
}: ButtonProps) {
  return (
    <button
      {...props}
      aria-busy={loading || undefined}
      className={cn(
        "ui-button",
        `ui-button--${variant}`,
        `ui-button--${size}`,
        className,
      )}
      disabled={disabled || loading}
      type={type}
    >
      {loading ? (
        <LoaderCircle
          aria-hidden="true"
          className="ui-button__spinner"
          size={18}
        />
      ) : leadingIcon ? (
        <span aria-hidden="true" className="ui-button__icon">
          {leadingIcon}
        </span>
      ) : null}
      {children}
      {trailingIcon && !loading ? (
        <span aria-hidden="true" className="ui-button__icon">
          {trailingIcon}
        </span>
      ) : null}
    </button>
  );
}

export type LinkButtonProps = Omit<
  ComponentProps<typeof Link>,
  "children" | "className"
> &
  Omit<ButtonOptions, "loading"> & {
    children: ReactNode;
    className?: string;
    disabled?: boolean;
  };

export function LinkButton({
  children,
  className,
  disabled = false,
  leadingIcon,
  onClick,
  size = "md",
  trailingIcon,
  variant = "primary",
  ...props
}: LinkButtonProps) {
  return (
    <Link
      {...props}
      aria-disabled={disabled || undefined}
      className={cn(
        "ui-button",
        `ui-button--${variant}`,
        `ui-button--${size}`,
        className,
      )}
      onClick={(event) => {
        if (disabled) {
          event.preventDefault();
          return;
        }

        onClick?.(event);
      }}
      tabIndex={disabled ? -1 : props.tabIndex}
    >
      {leadingIcon ? (
        <span aria-hidden="true" className="ui-button__icon">
          {leadingIcon}
        </span>
      ) : null}
      {children}
      {trailingIcon ? (
        <span aria-hidden="true" className="ui-button__icon">
          {trailingIcon}
        </span>
      ) : null}
    </Link>
  );
}

export type IconButtonProps = Omit<
  ButtonProps,
  "children" | "leadingIcon" | "trailingIcon"
> & {
  "aria-label": string;
  icon: ReactNode;
};

export function IconButton({
  className,
  icon,
  loading = false,
  size = "md",
  ...props
}: IconButtonProps) {
  return (
    <Button
      {...props}
      className={cn("ui-button--icon", className)}
      loading={loading}
      size={size}
    >
      {loading ? null : (
        <span aria-hidden="true" className="ui-button__icon">
          {icon}
        </span>
      )}
    </Button>
  );
}
