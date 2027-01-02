import { apiRequest } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";

export type TemplateId =
  | "receptionist"
  | "sales"
  | "customer_support"
  | "appointment"
  | "instant_callback"
  | "followup"
  | "website_chatbot"
  | "custom";

export type DesiredChannel =
  | "phone"
  | "whatsapp"
  | "sms"
  | "email"
  | "website_chat";

export type LeadSourceType =
  | "website_form"
  | "website_chatbot"
  | "crm"
  | "whatsapp"
  | "meta_lead_forms"
  | "api";

export type CallbackConfig = {
  objectives: string[];
  custom_objective: string;
  lead_sources: LeadSourceType[];
  callback_delay_seconds: number;
  calling_hours_start: string;
  calling_hours_end: string;
  timezone: string;
  max_retries: number;
  retry_interval_minutes: number;
  human_callback_rules: string;
  appointment_rules: string;
  qualification_criteria: string;
};

export type WorkflowConfig = {
  business_objective: string;
  trigger: string;
  input_sources: string[];
  permitted_actions: string[];
  escalation_rules: string;
  operating_hours_start: string;
  operating_hours_end: string;
  timezone: string;
  output_requirements: string;
  success_criteria: string;
  paused: boolean;
  outbound_sales?: {
    target_segment: string;
    product_to_promote: string;
    qualification_questions: string[];
    max_retries: number;
    retry_interval_minutes: number;
    handover_rules: string;
  } | null;
  receptionist?: {
    phone_number_label: string;
    departments: string[];
    transfer_rules: string;
    after_hours_behavior: string;
  } | null;
  customer_support?: {
    common_issues: string[];
    allowed_support_actions: string[];
    escalation_conditions: string;
    responsible_team: string;
  } | null;
  appointment?: {
    services: string[];
    business_location: string;
    duration_minutes: number;
    working_days: string[];
    calendar_integration: string;
    booking_rules: string;
    reminder_preferences: string;
  } | null;
  followup?: {
    lead_stages: string[];
    followup_channels: DesiredChannel[];
    interval_hours: number;
    max_attempts: number;
    stop_conditions: string;
  } | null;
  website_chatbot?: {
    authorized_domain: string;
    appearance_title: string;
    info_to_collect: string[];
    qualification_questions: string[];
    callback_behavior: string;
  } | null;
};

export type AgentReadiness = {
  agent_id: string;
  template: TemplateId;
  configuration_saved: boolean;
  configuration_published: boolean;
  published_version_number: number;
  knowledge_assigned_count: number;
  knowledge_ready_count: number;
  channels_connected_count: number;
  runtime_ready: false;
  lifecycle_state: "draft" | "published_waiting_runtime" | "paused" | "archived";
  missing_requirements: string[];
};

export type AgentOperations = {
  agent_id: string;
  template: TemplateId;
  runtime_connected: false;
  telephony_connected: false;
  metrics: { label: string; value: number }[];
};

export type AgentDraft = {
  name: string;
  template: TemplateId;
  description: string;
  greeting: string;
  instructions: string;
  personality: string;
  languages: string[];
  desired_channels?: DesiredChannel[];
  knowledge_source_ids?: string[];
  callback_config?: CallbackConfig | null;
  workflow_config?: WorkflowConfig | null;
};
export type Agent = {
  id: string;
  organization_id: string;
  status: "active" | "archived";
  draft: AgentDraft;
  revision: number;
  published_version_id: string | null;
  version_number: number;
  created_at: string;
  updated_at: string;
};
export type AgentVersion = {
  id: string;
  organization_id: string;
  agent_id: string;
  number: number;
  configuration: AgentDraft;
  published_at: string;
};
export type Template = {
  id: TemplateId;
  name: string;
  description: string;
  draft: AgentDraft;
};

export type CitationRef = {
  source_id: string;
  source_title: string;
  source_type: string;
  page_number?: number | null;
  source_url?: string | null;
};

export type ProposedAction = {
  action: string;
  summary: string;
  arguments: Record<string, unknown>;
  requires_confirmation: true;
  executed: false;
};

export type StructuredOutcome = {
  customer_requirements: string;
  budget?: string | null;
  preferred_location?: string | null;
  product_preference?: string | null;
  interest_classification: "unknown" | "interested" | "not_interested" | "needs_follow_up";
  evidence: string;
  qualification_reason: string;
  conversation_summary: string;
  human_callback_requested: boolean;
  appointment_requested: boolean;
  followup_requested: boolean;
  proposed_next_action: string;
  customer_issue?: string | null;
  resolution_status: "unknown" | "resolved" | "unresolved" | "escalated";
  unresolved_questions: string[];
  requested_service?: string | null;
  preferred_datetime?: string | null;
  booking_request_status: "none" | "pending_availability";
};

export type ConversationMessage = {
  role: "user" | "assistant";
  content: string;
  created_at: string;
  citations: CitationRef[];
  proposed_actions: ProposedAction[];
};

export type AIConversation = {
  id: string;
  organization_id: string;
  agent_id: string;
  agent_name: string;
  template: TemplateId;
  mode: "playground" | "live";
  config_target: "draft" | "published";
  published_version_id?: string | null;
  revision: number;
  status: "active" | "closed";
  messages: ConversationMessage[];
  citations: CitationRef[];
  proposed_actions: ProposedAction[];
  outcome: StructuredOutcome;
  usage: { input_tokens: number; output_tokens: number; total_tokens: number };
  provider: string;
  model: string;
  latency_ms?: number | null;
  created_at: string;
  updated_at: string;
};
type Page<T> = { items: T[]; next_offset: number | null };

function record(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
function invalid(): never {
  throw new ApiError("The AI employee service returned an invalid response.", {
    kind: "invalid_response",
  });
}
function integer(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0;
}
function templateId(value: unknown): value is TemplateId {
  return (
    typeof value === "string" &&
    [
      "receptionist",
      "sales",
      "customer_support",
      "appointment",
      "instant_callback",
      "followup",
      "website_chatbot",
      "custom",
    ].includes(value)
  );
}
function desiredChannel(value: unknown): value is DesiredChannel {
  return (
    typeof value === "string" &&
    ["phone", "whatsapp", "sms", "email", "website_chat"].includes(value)
  );
}
function draft(value: unknown): value is AgentDraft {
  return (
    record(value) &&
    typeof value.name === "string" &&
    templateId(value.template) &&
    typeof value.description === "string" &&
    typeof value.greeting === "string" &&
    typeof value.instructions === "string" &&
    typeof value.personality === "string" &&
    Array.isArray(value.languages) &&
    value.languages.every((v: unknown) => typeof v === "string") &&
    (value.desired_channels === undefined ||
      (Array.isArray(value.desired_channels) &&
        value.desired_channels.every(desiredChannel)))
  );
}
function normalizeDraft(value: AgentDraft): AgentDraft {
  return {
    ...value,
    desired_channels: value.desired_channels ?? [],
    knowledge_source_ids: value.knowledge_source_ids ?? [],
    callback_config: value.callback_config ?? null,
    workflow_config: value.workflow_config ?? null,
  };
}
function agent(value: unknown, org: string): Agent {
  if (
    !record(value) ||
    typeof value.id !== "string" ||
    value.organization_id !== org ||
    (value.status !== "active" && value.status !== "archived") ||
    !draft(value.draft) ||
    !integer(value.revision) ||
    value.revision < 1 ||
    !integer(value.version_number) ||
    (value.published_version_id !== null &&
      typeof value.published_version_id !== "string") ||
    typeof value.created_at !== "string" ||
    typeof value.updated_at !== "string"
  )
    invalid();
  return {
    id: value.id,
    organization_id: org,
    status: value.status,
    draft: normalizeDraft(value.draft),
    revision: value.revision,
    version_number: value.version_number,
    published_version_id: value.published_version_id,
    created_at: value.created_at,
    updated_at: value.updated_at,
  };
}
function version(value: unknown, org: string, id: string): AgentVersion {
  if (
    !record(value) ||
    typeof value.id !== "string" ||
    value.organization_id !== org ||
    value.agent_id !== id ||
    !integer(value.number) ||
    !draft(value.configuration) ||
    typeof value.published_at !== "string"
  )
    invalid();
  return {
    id: value.id,
    organization_id: org,
    agent_id: id,
    number: value.number,
    configuration: normalizeDraft(value.configuration),
    published_at: value.published_at,
  };
}
function template(value: unknown): Template {
  if (
    !record(value) ||
    !templateId(value.id) ||
    typeof value.name !== "string" ||
    typeof value.description !== "string" ||
    !draft(value.draft) ||
    value.draft.template !== value.id
  )
    invalid();
  return {
    id: value.id,
    name: value.name,
    description: value.description,
    draft: normalizeDraft(value.draft),
  };
}
function page<T>(value: unknown, parse: (item: unknown) => T): Page<T> {
  if (
    !record(value) ||
    !Array.isArray(value.items) ||
    (value.next_offset !== null && !integer(value.next_offset))
  )
    invalid();
  return { items: value.items.map(parse), next_offset: value.next_offset };
}
function path(org: string, id?: string) {
  const base = "organizations/" + encodeURIComponent(org) + "/agents";
  return id ? base + "/" + encodeURIComponent(id) : base;
}
function request(
  token: string,
  url: string,
  method = "GET",
  body?: unknown,
  key?: string,
) {
  return apiRequest<unknown>(url, {
    method,
    headers: {
      Authorization: "Bearer " + token,
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      ...(key ? { "Idempotency-Key": key } : {}),
    },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });
}
export const agentApi = {
  async templates(token: string, org: string) {
    const value = await request(token, path(org) + "/templates");
    if (!Array.isArray(value)) invalid();
    return value.map(template);
  },
  async agents(token: string, org: string, offset = 0) {
    return page(
      await request(
        token,
        path(org) + "?offset=" + offset + "&limit=25&include_archived=true",
      ),
      (v) => agent(v, org),
    );
  },
  async create(
    token: string,
    org: string,
    name: string,
    template: TemplateId,
    key: string,
  ) {
    return agent(
      await request(token, path(org), "POST", { name, template }, key),
      org,
    );
  },
  async get(token: string, org: string, id: string) {
    const result = agent(await request(token, path(org, id)), org);
    if (result.id !== id) invalid();
    return result;
  },
  async update(token: string, org: string, item: Agent, draft: AgentDraft) {
    const result = agent(
      await request(token, path(org, item.id), "PUT", {
        revision: item.revision,
        draft,
      }),
      org,
    );
    if (result.id !== item.id) invalid();
    return result;
  },
  async action(
    token: string,
    org: string,
    item: Agent,
    action: "publish" | "archive" | "restore",
    versionId?: string,
  ) {
    const result = agent(
      await request(token, path(org, item.id) + "/" + action, "POST", {
        revision: item.revision,
        ...(action === "restore" ? { version_id: versionId } : {}),
      }),
      org,
    );
    if (result.id !== item.id) invalid();
    return result;
  },
  async versions(token: string, org: string, id: string, offset = 0) {
    return page(
      await request(
        token,
        path(org, id) + "/versions?offset=" + offset + "&limit=25",
      ),
      (v) => version(v, org, id),
    );
  },
  readiness(token: string, org: string, id: string) {
    return request(
      token,
      path(org, id) + "/readiness",
    ) as Promise<AgentReadiness>;
  },
  operations(token: string, org: string, id: string) {
    return request(
      token,
      path(org, id) + "/operations",
    ) as Promise<AgentOperations>;
  },
  listConversations(
    token: string,
    org: string,
    agentId: string,
    mode: "playground" | "live" = "playground",
  ) {
    return request(
      token,
      path(org, agentId) + `/conversations?mode=${mode}`,
    ) as Promise<{ items: AIConversation[] }>;
  },
  startConversation(
    token: string,
    org: string,
    agentId: string,
    payload: {
      mode?: "playground" | "live";
      config_target?: "draft" | "published";
      customer_name?: string;
      language_hint?: string;
    },
  ) {
    return request(
      token,
      path(org, agentId) + "/conversations",
      "POST",
      payload,
    ) as Promise<AIConversation>;
  },
  getConversation(token: string, org: string, conversationId: string) {
    return request(
      token,
      `organizations/${org}/conversations/${conversationId}`,
    ) as Promise<AIConversation>;
  },
  sendConversationMessage(
    token: string,
    org: string,
    conversationId: string,
    message: string,
  ) {
    return request(
      token,
      `organizations/${org}/conversations/${conversationId}/messages`,
      "POST",
      { message },
    ) as Promise<AIConversation>;
  },
};
export function agentError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 401)
      return "Your session expired. Sign in again and reopen AI Employees.";
    if (error.status === 403)
      return "You do not have permission to perform this action.";
    if (error.status === 409)
      return "The data changed or the request conflicts. Reload the latest data before retrying.";
    if (error.status === 422)
      return "Check the required fields and language codes.";
    if (error.status === 404)
      return "This resource is unavailable. Reload the workspace.";
    return error.message;
  }
  return "Unable to complete the request. Please try again.";
}
