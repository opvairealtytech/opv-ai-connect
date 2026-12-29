import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Badge } from "../../src/components/ui/badge";
import { Button, IconButton, LinkButton } from "../../src/components/ui/button";
import {
  Container,
  Section,
  SectionHeading,
} from "../../src/components/ui/layout";

describe("design system controls", () => {
  it("renders a button variant and keeps the native disabled state", () => {
    render(
      <Button disabled variant="secondary">
        Continue
      </Button>,
    );

    expect(screen.getByRole("button", { name: "Continue" })).toBeDisabled();
  });

  it("marks a loading button busy and disables repeat activation", () => {
    render(<Button loading>Saving</Button>);
    const button = screen.getByRole("button", { name: "Saving" });

    expect(button).toHaveAttribute("aria-busy", "true");
    expect(button).toBeDisabled();
  });

  it("prevents activation and keyboard focus when a link button is disabled", () => {
    const onClick = vi.fn();
    render(
      <LinkButton disabled href="/next" onClick={onClick}>
        Continue
      </LinkButton>,
    );
    const link = screen.getByRole("link", { name: "Continue" });

    expect(link).toHaveAttribute("aria-disabled", "true");
    expect(link).toHaveAttribute("tabindex", "-1");
    fireEvent.click(link);
    expect(onClick).not.toHaveBeenCalled();
  });

  it("requires an accessible name for icon-only controls", () => {
    render(<IconButton aria-label="Open alerts" icon={<span>!</span>} />);

    expect(screen.getByRole("button", { name: "Open alerts" })).toBeVisible();
  });

  it("provides semantic layout components and status badges", () => {
    render(
      <Section aria-labelledby="channel-title" spacing="compact">
        <Container width="narrow">
          <SectionHeading id="channel-title" title="Channels" />
          <Badge variant="success">Connected</Badge>
        </Container>
      </Section>,
    );

    expect(
      screen.getByRole("region", { name: "Channels" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Connected")).toHaveClass("ui-badge--success");
    expect(
      screen.getByRole("heading", { name: "Channels", level: 2 }),
    ).toBeVisible();
  });
});
