import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../src/lib/api/errors";

const { checkApiHealth, checkApiLiveness, checkDatabaseConnectivity } =
  vi.hoisted(() => ({
    checkApiHealth: vi.fn(),
    checkApiLiveness: vi.fn(),
    checkDatabaseConnectivity: vi.fn(),
  }));

vi.mock("../../src/features/system-status/health-service", () => ({
  checkApiHealth,
  checkApiLiveness,
  checkDatabaseConnectivity,
}));

import { SystemStatusPanel } from "../../src/features/system-status/system-status-panel";

beforeEach(() => {
  checkApiHealth.mockReset();
  checkApiLiveness.mockReset();
  checkDatabaseConnectivity.mockReset();
});

describe("system status panel", () => {
  it("reports each service independently and retries a failed service", async () => {
    checkApiHealth.mockResolvedValue({
      state: "healthy",
      message: "Connected",
    });
    checkApiLiveness
      .mockRejectedValueOnce(
        new ApiError("Sensitive backend detail", {
          kind: "http",
          status: 500,
          body: { detail: "Sensitive backend detail" },
        }),
      )
      .mockResolvedValueOnce({ state: "healthy", message: "Connected" });
    checkDatabaseConnectivity.mockResolvedValue({
      state: "healthy",
      message: "Connected",
    });

    render(<SystemStatusPanel />);

    fireEvent.click(screen.getByRole("button", { name: "Check Connection" }));

    await screen.findByText("The API returned an error (HTTP 500).");
    expect(screen.getByText("Backend API health")).toBeInTheDocument();
    expect(screen.getAllByText("Healthy")).toHaveLength(2);
    expect(
      screen.queryByText("Sensitive backend detail"),
    ).not.toBeInTheDocument();

    fireEvent.click(
      screen.getByRole("button", { name: "Retry Backend liveness" }),
    );

    await waitFor(() => {
      expect(checkApiLiveness).toHaveBeenCalledTimes(2);
    });
    await waitFor(() => {
      expect(
        screen.getByText("Backend liveness").parentElement?.parentElement,
      ).toHaveTextContent("Healthy");
    });
  });
});
