import { describe, expect, it } from "vitest";
import type { Agent, AgentDraft } from "@/features/agents/agent-api";
import {
  agentStatus,
  filterAgents,
  validateStudioDraft,
} from "@/features/agents/agent-studio-model";

const draft: AgentDraft = {
  name: "Sales",
  template: "sales",
  description: "Real estate",
  greeting: "Hello",
  instructions: "Answer questions",
  personality: "",
  languages: ["en-IN"],
  desired_channels: [],
};
const item: Agent = {
  id: "agent-1",
  organization_id: "org-1",
  status: "active",
  draft,
  revision: 1,
  published_version_id: null,
  version_number: 0,
  created_at: "2027-01-02T00:00:00Z",
  updated_at: "2027-01-02T00:00:00Z",
};

describe("agent studio model", () => {
  it("filters loaded records by real status, name and template", () => {
    const published: Agent = {
      ...item, id: "agent-2", version_number: 1, published_version_id: "v1",
      draft: { ...draft, name: "Reception", template: "receptionist" },
    };
    const archived: Agent = { ...published, id: "agent-3", status: "archived" };
    expect(agentStatus(archived)).toBe("archived");
    expect(filterAgents([item, published, archived], "receptionist", "published")).toEqual([published]);
    expect(filterAgents([item, published, archived], "real estate", "draft")).toEqual([item]);
    expect(filterAgents([item, published, archived], "", "archived")).toEqual([archived]);
  });

  it("validates hidden sections rather than relying on visible form inputs", () => {
    expect(validateStudioDraft({ ...draft, name: "" }, "en-IN")).toMatchObject({ ok: false, section: "overview" });
    expect(validateStudioDraft({ ...draft, greeting: " " }, "en-IN")).toMatchObject({ ok: false, section: "intelligence" });
    expect(validateStudioDraft(draft, "en-IN,en-IN")).toMatchObject({ ok: false, section: "voice" });
    expect(validateStudioDraft(draft, "en-IN,")).toMatchObject({ ok: false, section: "voice" });
    expect(validateStudioDraft(draft, "")).toMatchObject({ ok: false, section: "voice" });
    expect(validateStudioDraft({ ...draft, name: " Sales " }, "en-IN, te-IN")).toEqual({
      ok: true,
      draft: {
        ...draft,
        languages: ["en-IN", "te-IN"],
        knowledge_source_ids: [],
        callback_config: null,
        workflow_config: null,
      },
    });
  });
});
