import { afterEach, describe, expect, it, vi } from "vitest";
import { agentApi } from "@/features/agents/agent-api";

describe("AI conversation API URL contracts", () => {
  const originalFetch = globalThis.fetch;

  afterEach(() => {
    globalThis.fetch = originalFetch;
    vi.unstubAllEnvs();
  });

  it("appends /api/v1 exactly once across all AI conversation endpoints", async () => {
    vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", "http://127.0.0.1:8000/api/v1");
    const calls: { url: string; method: string }[] = [];

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      calls.push({
        url: String(input),
        method: init?.method ?? "GET",
      });
      return new Response(JSON.stringify({ items: [], id: "conv-1" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }) as typeof fetch;

    await agentApi.listConversations("tok", "org-1", "agent-1", "playground");
    await agentApi.startConversation("tok", "org-1", "agent-1", {
      mode: "playground",
      config_target: "draft",
    });
    await agentApi.getConversation("tok", "org-1", "conv-1");
    await agentApi.sendConversationMessage("tok", "org-1", "conv-1", "Hi");

    expect(calls).toEqual([
      {
        url: "http://127.0.0.1:8000/api/v1/organizations/org-1/agents/agent-1/conversations?mode=playground",
        method: "GET",
      },
      {
        url: "http://127.0.0.1:8000/api/v1/organizations/org-1/agents/agent-1/conversations",
        method: "POST",
      },
      {
        url: "http://127.0.0.1:8000/api/v1/organizations/org-1/conversations/conv-1",
        method: "GET",
      },
      {
        url: "http://127.0.0.1:8000/api/v1/organizations/org-1/conversations/conv-1/messages",
        method: "POST",
      },
    ]);
  });
});
