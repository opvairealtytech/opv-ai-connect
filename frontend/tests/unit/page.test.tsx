import { describe, expect, it } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import HomePage from "../../src/app/page";
import { JourneyDemo } from "../../src/features/landing-page/journey-demo";

describe("landing page", () => {
  it("renders the landing page sections and authentication navigation", () => {
    render(<HomePage />);

    expect(
      screen.getByRole("heading", {
        name: "Connect smarter. Automate everything.",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", {
        name: "Every conversation. One intelligent engine.",
      }),
    ).toBeInTheDocument();
    const navigation = within(screen.getByRole("banner"));
    expect(navigation.getByRole("link", { name: "Login" })).toHaveAttribute(
      "href",
      "/login",
    );
    expect(navigation.getByRole("link", { name: "Register" })).toHaveAttribute(
      "href",
      "/register",
    );
    expect(navigation.queryByText("Explore demo")).not.toBeInTheDocument();
    expect(navigation.queryByText("Request a demo")).not.toBeInTheDocument();
    expect(screen.queryByText(/dashboard/i)).not.toBeInTheDocument();
  });

  it("switches the illustrative journey and runs its local simulation", () => {
    render(<JourneyDemo />);

    fireEvent.click(screen.getByRole("button", { name: "Healthcare" }));
    expect(
      screen.getByRole("heading", {
        name: "Healthcare appointment journey",
      }),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Run simulation" }));
    expect(
      screen.getByRole("button", { name: "Simulation complete" }),
    ).toBeVisible();
    expect(
      screen.getByText("Demo simulation complete · No messages were sent"),
    ).toBeInTheDocument();
  });
});
