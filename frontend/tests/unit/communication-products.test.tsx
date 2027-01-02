import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ChannelProductWorkspace } from "@/features/communication/channel-product-workspace";
import { PrototypeDashboard } from "@/features/dashboard/prototype-dashboard";
import type { Workspace } from "@/features/workspaces/workspace-api";

const commApi = vi.hoisted(() => ({
  readiness: vi.fn(),
  listChannels: vi.fn(),
  createChannel: vi.fn(),
  deleteChannel: vi.fn(),
}));
const wsApi = vi.hoisted(() => ({
  list: vi.fn(),
  create: vi.fn(),
}));

vi.mock("@/features/communication/communication-api", () => ({
  communicationApi: commApi,
  communicationError: () => "Communication request failed.",
}));
vi.mock("@/features/workspaces/workspace-api", () => ({
  workspaceApi: wsApi,
  workspaceError: () => "Workspace request failed.",
}));
vi.mock("@/lib/redux/hooks", () => ({
  useAppSelector: (selector: (state: unknown) => unknown) =>
    selector({
      auth: {
        accessToken: "token",
        error: null,
        user: {
          id: "user-1",
          displayName: "Demo Owner",
          email: "owner@example.com",
          onboardingStatus: "completed",
        },
      },
    }),
  useAppDispatch: () => vi.fn(),
}));

const workspace: Workspace = {
  id: "org-1",
  name: "Acme",
  role: "owner",
  created_at: "2027-01-02T00:00:00Z",
};

describe("Independent communication products & global navigation", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    wsApi.list.mockResolvedValue({ items: [workspace], next_offset: null });
    commApi.readiness.mockResolvedValue({
      auth_otp_isolated: true,
      products: [
        {
          channel_type: "whatsapp",
          connected_count: 0,
          pending_count: 0,
          live_delivery_available: false,
          status_label: "Setup required (no provider connected)",
        },
        {
          channel_type: "sms",
          connected_count: 0,
          pending_count: 0,
          live_delivery_available: false,
          status_label: "Setup required (no provider connected)",
        },
        {
          channel_type: "email",
          connected_count: 0,
          pending_count: 0,
          live_delivery_available: false,
          status_label: "Setup required (no provider connected)",
        },
        {
          channel_type: "telephony",
          connected_count: 0,
          pending_count: 0,
          live_delivery_available: false,
          status_label: "Setup required (no provider connected)",
        },
      ],
      customers_count: 3,
      leads_count: 2,
      ai_employees_count: 0,
      knowledge_sources_count: 1,
      enquiries_count: 0,
    });
    commApi.listChannels.mockResolvedValue({ items: [] });
  });

  it("renders independent communication products and overview entry points", async () => {
    render(<PrototypeDashboard />);

    await screen.findByText("Communication products & AI employees");
    expect(screen.getByRole("button", { name: "WhatsApp" })).toBeVisible();
    expect(screen.getByRole("button", { name: "SMS" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Email" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Cloud Telephony" })).toBeVisible();
    expect(screen.getByRole("button", { name: "AI Employees" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Customers" })).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Callback Operations" }),
    ).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "SMS" }));
    await screen.findByRole("heading", { name: "SMS Communications" });
    expect(
      screen.getByText(
        "Provider status: Not connected for live customer traffic",
      ),
    ).toBeVisible();
  });

  it("registers a workspace SMS sender ID independently of AI employees", async () => {
    commApi.createChannel.mockResolvedValue({
      id: "ch-1",
      organization_id: "org-1",
      channel_type: "sms",
      display_name: "Alerts",
      identifier: "OPVCON",
      ownership: "customer_owned",
      status: "pending_verification",
      capabilities: ["sms"],
      created_at: "2027-01-02T00:00:00Z",
      updated_at: "2027-01-02T00:00:00Z",
    });

    render(
      <ChannelProductWorkspace
        product="sms"
        workspace={workspace}
        token="token"
      />,
    );
    await screen.findByText("Configured identities (0)");

    fireEvent.change(screen.getByLabelText("Label"), {
      target: { value: "Alerts" },
    });
    fireEvent.change(
      screen.getByLabelText("Sender ID (e.g. OPVCON) or number"),
      { target: { value: "OPVCON" } },
    );
    fireEvent.click(screen.getByRole("button", { name: "Add SMS sender ID" }));

    await waitFor(() => expect(screen.getByText("Alerts")).toBeVisible());
    expect(commApi.createChannel).toHaveBeenCalledWith("token", "org-1", {
      channel_type: "sms",
      display_name: "Alerts",
      identifier: "OPVCON",
      ownership: "customer_owned",
      capabilities: ["sms"],
    });
  });
});
