import type { ComponentProps, ReactNode } from "react";
import { cn } from "@/lib/utils/cn";

export type BadgeVariant =
  "neutral" | "brand" | "success" | "warning" | "error";

export type BadgeProps = ComponentProps<"span"> & {
  variant?: BadgeVariant;
  icon?: ReactNode;
};

export function Badge({
  children,
  className,
  icon,
  variant = "neutral",
  ...props
}: BadgeProps) {
  return (
    <span
      {...props}
      className={cn("ui-badge", `ui-badge--${variant}`, className)}
    >
      {icon ? (
        <span aria-hidden="true" className="ui-button__icon">
          {icon}
        </span>
      ) : null}
      {children}
    </span>
  );
}
