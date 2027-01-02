import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AgentPlayground } from "@/features/agents/agent-playground";
import type { Agent, AIConversation } from "@/features/agents/agent-api";

const agApi = vi.hoisted(() => ({
  listConversations: vi.fn(),
  startConversation: vi.fn(),
  sendConversationMessage: vi.fn(),
}));

vi.mock("@/features/agents/agent-api", () => ({
  agentApi: agApi,
  agentError: (err: unknown) =>
    err instanceof Error ? err.message : "Request failed.",
}));

const sampleAgent: Agent = {
  id: "agent-1",
  organization_id: "org-1",
  status: "active",
  revision: 1,
  published_version_id: null,
  version_number: 0,
  created_at: "2027-01-02T00:00:00Z",
  updated_at: "2027-01-02T00:00:00Z",
  draft: {
    name: "Sales Pro",
    template: "sales",
    description: "Sales helper",
    greeting: "Hello! How can I help you today?",
    instructions: "Help with product questions.",
    personality: "Warm",
    languages: ["en", "te"],
  },
};

const startedConversation: AIConversation = {
  id: "conv-1",
  organization_id: "org-1",
  agent_id: "agent-1",
  agent_name: "Sales Pro",
  template: "sales",
  mode: "playground",
  config_target: "draft",
  published_version_id: null,
  revision: 1,
  status: "active",
  messages: [
    {
      role: "assistant",
      content: "Hello! How can I help you today?",
      created_at: "2027-01-02T00:00:00Z",
      citations: [],
      proposed_actions: [],
    },
  ],
  citations: [],
  proposed_actions: [],
  outcome: {
    customer_requirements: "",
    interest_classification: "unknown",
    evidence: "",
    qualification_reason: "",
    conversation_summary: "",
    human_callback_requested: false,
    appointment_requested: false,
    followup_requested: false,
    proposed_next_action: "none",
    resolution_status: "unknown",
    unresolved_questions: [],
    booking_request_status: "none",
  },
  usage: { input_tokens: 0, output_tokens: 0, total_tokens: 0 },
  provider: "mock",
  model: "mock-gpt-4o",
  latency_ms: null,
  created_at: "2027-01-02T00:00:00Z",
  updated_at: "2027-01-02T00:00:00Z",
};

const updatedConversation: AIConversation = {
  ...startedConversation,
  revision: 2,
  messages: [
    ...startedConversation.messages,
    {
      role: "user",
      content: "What is your Hyderabad pricing?",
      created_at: "2027-01-02T00:01:00Z",
      citations: [],
      proposed_actions: [],
    },
    {
      role: "assistant",
      content: "Plans start at INR 5,000/month.",
      created_at: "2027-01-02T00:01:01Z",
      citations: [
        {
          source_id: "src-1",
          source_title: "Hyderabad Pricing",
          source_type: "text",
          page_number: 2,
        },
      ],
      proposed_actions: [
        {
          action: "request_human_callback",
          summary: "Proposed request human callback",
          arguments: { reason: "Pricing enquiry" },
          requires_confirmation: true,
          executed: false,
        },
      ],
    },
  ],
  outcome: {
    ...startedConversation.outcome,
    interest_classification: "interested",
    conversation_summary: "Shared Hyderabad pricing.",
    human_callback_requested: true,
    proposed_next_action: "request_human_callback",
  },
  usage: { input_tokens: 50, output_tokens: 20, total_tokens: 70 },
  latency_ms: 42,
};

describe("AI-6 AgentPlayground", () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it("starts a test conversation, sends a message, and shows citations, actions, and diagnostics", async () => {
    agApi.listConversations.mockResolvedValue({ items: [] });
    agApi.startConversation.mockResolvedValue(startedConversation);
    agApi.sendConversationMessage.mockResolvedValue(updatedConversation);

    render(
      <AgentPlayground token="tok-1" org="org-1" agent={sampleAgent} />,
    );

    await waitFor(() =>
      expect(agApi.listConversations).toHaveBeenCalledWith(
        "tok-1",
        "org-1",
        "agent-1",
        "playground",
      ),
    );

    fireEvent.click(screen.getByRole("button", { name: "Start New Test" }));
    await waitFor(() =>
      expect(
        screen.getByText("Hello! How can I help you today?"),
      ).toBeTruthy(),
    );

    fireEvent.change(screen.getByLabelText("Test message"), {
      target: { value: "What is your Hyderabad pricing?" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    await waitFor(() =>
      expect(screen.getByText("Plans start at INR 5,000/month.")).toBeTruthy(),
    );
    expect(screen.getByText(/Hyderabad Pricing \(p\.2\)/)).toBeTruthy();
    expect(screen.getByText(/Proposed request human callback/)).toBeTruthy();
    expect(screen.getByText(/Shared Hyderabad pricing\./)).toBeTruthy();

    fireEvent.click(screen.getByLabelText("Show diagnostics"));
    expect(screen.getByText(/Tokens: 70/)).toBeTruthy();
    expect(screen.getByText(/42 ms/)).toBeTruthy();
  });

  it("shows unavailable state when AI runtime returns 503", async () => {
    agApi.listConversations.mockRejectedValue(
      Object.assign(new Error("AI runtime is not enabled."), { status: 503 }),
    );

    render(
      <AgentPlayground token="tok-1" org="org-1" agent={sampleAgent} />,
    );

    await waitFor(() =>
      expect(screen.getByText("AI runtime not connected")).toBeTruthy(),
    );
  });
});
