import type { ComponentProps, ReactNode } from "react";
import { cn } from "@/lib/utils/cn";

export type ContainerWidth = "content" | "wide" | "narrow";

export type ContainerProps = ComponentProps<"div"> & {
  width?: ContainerWidth;
};

export function Container({
  children,
  className,
  width = "content",
  ...props
}: ContainerProps) {
  return (
    <div
      {...props}
      className={cn(
        "layout-container",
        `layout-container--${width}`,
        className,
      )}
    >
      {children}
    </div>
  );
}

export type SectionProps = ComponentProps<"section"> & {
  spacing?: "default" | "compact" | "none";
};

export function Section({
  children,
  className,
  spacing = "default",
  ...props
}: SectionProps) {
  return (
    <section
      {...props}
      className={cn("section", `section--${spacing}`, className)}
    >
      {children}
    </section>
  );
}

export type SectionHeadingProps = {
  eyebrow?: ReactNode;
  title: ReactNode;
  description?: ReactNode;
  align?: "start" | "center";
  level?: 1 | 2 | 3 | 4 | 5 | 6;
  className?: string;
  id?: string;
};

const headingTags = {
  1: "h1",
  2: "h2",
  3: "h3",
  4: "h4",
  5: "h5",
  6: "h6",
} as const;

export function SectionHeading({
  align = "start",
  className,
  description,
  eyebrow,
  id,
  level = 2,
  title,
}: SectionHeadingProps) {
  const Heading = headingTags[level];

  return (
    <div
      className={cn("section-heading", `section-heading--${align}`, className)}
    >
      {eyebrow ? <p className="section-heading__eyebrow">{eyebrow}</p> : null}
      <Heading className="section-heading__title" id={id}>
        {title}
      </Heading>
      {description ? (
        <p className="section-heading__description">{description}</p>
      ) : null}
    </div>
  );
}
