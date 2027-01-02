import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { KnowledgeWorkspace } from "@/features/knowledge/knowledge-workspace";
import { CallbacksWorkspace } from "@/features/callbacks/callbacks-workspace";
import type { Workspace } from "@/features/workspaces/workspace-api";

const kbApi = vi.hoisted(() => ({
  listSources: vi.fn(),
  createText: vi.fn(),
  createWebsite: vi.fn(),
  uploadDocument: vi.fn(),
  listChunks: vi.fn(),
  reprocess: vi.fn(),
  assignAgents: vi.fn(),
  deleteSource: vi.fn(),
}));
const agApi = vi.hoisted(() => ({
  agents: vi.fn(),
}));
const cbApi = vi.hoisted(() => ({
  dashboard: vi.fn(),
  ingestEnquiry: vi.fn(),
}));

vi.mock("@/features/knowledge/knowledge-api", () => ({
  knowledgeApi: kbApi,
  knowledgeError: () => "Knowledge request failed.",
}));
vi.mock("@/features/agents/agent-api", () => ({
  agentApi: agApi,
}));
vi.mock("@/features/callbacks/callbacks-api", () => ({
  callbacksApi: cbApi,
  callbacksError: () => "Callback request failed.",
}));

const workspace: Workspace = {
  id: "org-1",
  name: "Acme",
  role: "owner",
  created_at: "2027-01-02T00:00:00Z",
};

describe("AG-4 Knowledge Base & Callback Operations UI", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    agApi.agents.mockResolvedValue({ items: [], next_offset: null });
    kbApi.listSources.mockResolvedValue({ items: [], next_offset: null });
    kbApi.listChunks.mockResolvedValue([]);
    cbApi.dashboard.mockResolvedValue({
      telephony_connected: false,
      counts: {
        enquiries_received: 1,
        eligible_tasks: 0,
        waiting_for_connection: 1,
        customers_contacted: 0,
        interested_customers: 0,
        follow_ups_required: 0,
        human_callbacks_requested: 0,
        appointment_requests: 0,
        failed_callbacks: 0,
      },
      items: [
        {
          id: "task-1",
          organization_id: "org-1",
          enquiry_id: "enq-1",
          contact_id: "c-1",
          lead_id: "l-1",
          agent_id: null,
          source: "website_form",
          customer_name: "Kiran Patel",
          customer_email: "kiran@example.com",
          customer_phone: "+919876543210",
          lead_title: "Website Form enquiry — Kiran Patel",
          lead_stage: "new",
          outreach_status: "unverified",
          lifecycle_status: "blocked",
          blocked_reason: "Telephony integration is not connected.",
          technical_call_status: "not_initiated",
          customer_interest: "unknown",
          lead_qualification: "pending",
          required_next_action: "await_telephony_connection",
          attempt_count: 0,
          created_at: "2027-01-02T00:00:00Z",
          updated_at: "2027-01-02T00:00:00Z",
        },
      ],
    });
  });

  it("creates a shared manual knowledge source and previews chunks", async () => {
    const created = {
      id: "kb-1",
      organization_id: "org-1",
      title: "Business Hours",
      source_type: "manual",
      status: "ready",
      error_detail: null,
      source_url: null,
      filename: null,
      content_hash: "abc",
      page_count: 1,
      chunk_count: 1,
      assigned_agent_ids: [],
      created_at: "2027-01-02T00:00:00Z",
      updated_at: "2027-01-02T00:00:00Z",
    };
    kbApi.createText.mockResolvedValue(created);
    kbApi.listChunks.mockResolvedValue([
      {
        id: "ch-1",
        source_id: "kb-1",
        chunk_index: 0,
        page_number: null,
        source_url: null,
        text: "Open Monday to Saturday.",
      },
    ]);

    render(<KnowledgeWorkspace workspace={workspace} token="token" />);
    await screen.findByText("Workspace knowledge sources (0)");

    fireEvent.change(screen.getByLabelText("Source title"), {
      target: { value: "Business Hours" },
    });
    fireEvent.change(screen.getByLabelText("Business details"), {
      target: { value: "Open Monday to Saturday." },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Save knowledge source" }),
    );

    await screen.findByText(/Knowledge source "Business Hours" saved/);
    await waitFor(() =>
      expect(screen.getByText("Open Monday to Saturday.")).toBeVisible(),
    );
  });

  it("displays actual callback counts and blocks calls honestly when telephony is disconnected", async () => {
    render(<CallbacksWorkspace workspace={workspace} token="token" />);
    await screen.findByText("Callback tasks (1)");
    expect(
      screen.getByText("Telephony & live AI voice runtime not connected"),
    ).toBeVisible();
    fireEvent.click(screen.getByText("Kiran Patel"));
    expect(
      screen.getByText("Telephony integration is not connected."),
    ).toBeVisible();
  });
});
