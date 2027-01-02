import { beforeEach, describe, expect, it, vi } from "vitest";
import { apiRequest } from "@/lib/api/client";
import { agentApi } from "@/features/agents/agent-api";
import { workspaceApi } from "@/features/workspaces/workspace-api";

vi.mock("@/lib/api/client", () => ({ apiRequest: vi.fn() }));
const request = vi.mocked(apiRequest);
const draft = {
  name: "Sales assistant",
  template: "sales" as const,
  description: "",
  greeting: "Hello",
  instructions: "Assist buyers.",
  personality: "",
  languages: ["en-IN"],
};
const agent = {
  id: "agent-1",
  organization_id: "org-1",
  status: "active" as const,
  draft,
  revision: 2,
  published_version_id: null,
  version_number: 0,
  created_at: "2027-01-02T00:00:00Z",
  updated_at: "2027-01-02T00:00:00Z",
};

describe("agent API contracts", () => {
  beforeEach(() => request.mockReset());

  it("creates a workspace with authentication and the caller's idempotency key", async () => {
    const workspace = { id: "org-1", name: "OPV", role: "owner", created_at: agent.created_at };
    request.mockResolvedValue(workspace);
    await expect(workspaceApi.create("token", "OPV", "key")).resolves.toEqual(workspace);
    expect(request).toHaveBeenCalledWith("organizations", {
      method: "POST",
      headers: {
        Authorization: "Bearer token",
        "Content-Type": "application/json",
        "Idempotency-Key": "key",
      },
      body: JSON.stringify({ name: "OPV" }),
    });
  });

  it("rejects invalid workspace responses and non-advancing pagination", async () => {
    request.mockResolvedValue({ items: [], next_offset: 0 });
    await expect(workspaceApi.list("token")).rejects.toMatchObject({ kind: "invalid_response" });
    request.mockResolvedValue({ items: [{ id: "org", name: "OPV", role: "unknown", created_at: agent.created_at }], next_offset: null });
    await expect(workspaceApi.list("token")).rejects.toMatchObject({ kind: "invalid_response" });
  });

  it("scope agent creation to the selected tenant and preserves retry keys", async () => {
    request.mockResolvedValue(agent);
    await agentApi.create("token", "org-1", draft.name, "sales", "same-key");
    await agentApi.create("token", "org-1", draft.name, "sales", "same-key");
    expect(request).toHaveBeenCalledTimes(2);
    expect(request.mock.calls[0]).toEqual(request.mock.calls[1]);
    expect(request.mock.calls[0]?.[0]).toBe("organizations/org-1/agents");
    expect(request.mock.calls[0]?.[1]?.headers).toMatchObject({ "Idempotency-Key": "same-key" });
  });

  it("sends the revision when saving and restoring", async () => {
    request.mockResolvedValue(agent);
    await agentApi.update("token", "org-1", agent, draft);
    expect(request.mock.calls[0]?.[1]?.body).toBe(JSON.stringify({ revision: 2, draft }));
    await agentApi.action("token", "org-1", agent, "restore", "version-1");
    expect(request.mock.calls[1]?.[0]).toBe("organizations/org-1/agents/agent-1/restore");
    expect(request.mock.calls[1]?.[1]?.body).toBe(JSON.stringify({ revision: 2, version_id: "version-1" }));
  });

  it("rejects cross-workspace responses and malformed pagination", async () => {
    request.mockResolvedValue({ items: [{ ...agent, organization_id: "other" }], next_offset: null });
    await expect(agentApi.agents("token", "org-1")).rejects.toMatchObject({ kind: "invalid_response" });
    request.mockResolvedValue({ items: [], next_offset: "25" });
    await expect(agentApi.agents("token", "org-1")).rejects.toMatchObject({ kind: "invalid_response" });
  });

  it("uses relative workspace paths without duplicate /api/v1 for AI conversations", async () => {
    request.mockResolvedValue({ items: [] });
    await agentApi.listConversations("token", "org-1", "agent-1", "playground");
    expect(request.mock.calls[0]?.[0]).toBe(
      "organizations/org-1/agents/agent-1/conversations?mode=playground",
    );

    request.mockResolvedValue({ id: "conv-1" });
    await agentApi.startConversation("token", "org-1", "agent-1", {
      mode: "playground",
      config_target: "draft",
    });
    expect(request.mock.calls[1]?.[0]).toBe(
      "organizations/org-1/agents/agent-1/conversations",
    );

    await agentApi.getConversation("token", "org-1", "conv-1");
    expect(request.mock.calls[2]?.[0]).toBe(
      "organizations/org-1/conversations/conv-1",
    );

    await agentApi.sendConversationMessage("token", "org-1", "conv-1", "Hello");
    expect(request.mock.calls[3]?.[0]).toBe(
      "organizations/org-1/conversations/conv-1/messages",
    );
  });
});
