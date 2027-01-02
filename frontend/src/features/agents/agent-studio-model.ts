import type {
  Agent,
  AgentDraft,
  DesiredChannel,
  TemplateId,
} from "./agent-api";

export const templateNames: Record<TemplateId, string> = {
  receptionist: "Receptionist",
  sales: "Outbound Sales",
  customer_support: "Customer Support",
  appointment: "Appointment Assistant",
  website_chatbot: "Website Assistant",
  instant_callback: "Instant Lead Callback",
  followup: "Follow-up Assistant",
  custom: "Custom Assistant",
};

export const templateDescriptions: Record<TemplateId, string> = {
  receptionist: "Answer incoming business calls, greet callers, and route enquiries.",
  sales: "Contact approved customer lists, explain products, and find interested buyers.",
  customer_support: "Answer customer questions using verified knowledge and escalate issues.",
  appointment: "Check availability, offer slots, and coordinate customer bookings.",
  website_chatbot: "Answer website visitors' questions and collect business enquiries.",
  instant_callback: "Automatically contact new business enquiries and qualify leads.",
  followup: "Follow up with customers who have already shown interest.",
  custom: "Define a tailored AI employee for your business.",
};

export const desiredChannelLabels: Record<DesiredChannel, string> = {
  phone: "Phone calls",
  whatsapp: "WhatsApp",
  sms: "SMS",
  email: "Email",
  website_chat: "Website chat",
};

export const commonLanguages: { code: string; label: string }[] = [
  { code: "en-IN", label: "English (India)" },
  { code: "hi-IN", label: "Hindi" },
  { code: "te-IN", label: "Telugu" },
  { code: "ta-IN", label: "Tamil" },
  { code: "kn-IN", label: "Kannada" },
  { code: "en-US", label: "English (US)" },
];

export type AgentFilter = "all" | "draft" | "published" | "archived";

export function agentStatus(agent: Agent): Exclude<AgentFilter, "all"> {
  if (agent.status === "archived") return "archived";
  return agent.published_version_id ? "published" : "draft";
}

export function agentStatusLabel(agent: Agent): string {
  const status = agentStatus(agent);
  if (status === "archived") return "Archived";
  if (status === "published") return "Published v" + agent.version_number;
  return "Draft";
}

export function filterAgents(
  agents: Agent[],
  query: string,
  filter: AgentFilter,
): Agent[] {
  const search = query.trim().toLowerCase();
  return agents.filter(
    (agent) =>
      (filter === "all" || agentStatus(agent) === filter) &&
      (!search ||
        [
          agent.draft.name,
          agent.draft.description,
          templateNames[agent.draft.template],
          agent.id,
        ].some((value) => value.toLowerCase().includes(search))),
  );
}

export function composeTeachingInstructions(input: {
  responsibilities: string;
  questionsToAnswer: string;
  infoToCollect: string;
  tasksToAvoid: string;
}): string {
  const sections: string[] = [];
  if (input.responsibilities.trim()) {
    sections.push(`Responsibilities:\n${input.responsibilities.trim()}`);
  }
  if (input.questionsToAnswer.trim()) {
    sections.push(`Questions to answer:\n${input.questionsToAnswer.trim()}`);
  }
  if (input.infoToCollect.trim()) {
    sections.push(`Information to collect:\n${input.infoToCollect.trim()}`);
  }
  if (input.tasksToAvoid.trim()) {
    sections.push(`Tasks not to perform:\n${input.tasksToAvoid.trim()}`);
  }
  return sections.join("\n\n");
}

export type DraftValidation =
  | { ok: true; draft: AgentDraft }
  | {
      ok: false;
      message: string;
      section: "overview" | "intelligence" | "voice";
    };

export function validateStudioDraft(
  draft: AgentDraft,
  languageText: string,
): DraftValidation {
  const name = draft.name.trim();
  const greeting = draft.greeting.trim();
  const instructions = draft.instructions.trim();
  const languages = languageText.split(",").map((value) => value.trim());
  if (!name || name.length > 120 || draft.description.length > 1000) {
    return {
      ok: false,
      message:
        "Enter an employee name (1–120 characters) and a description of up to 1,000 characters.",
      section: "overview",
    };
  }
  if (
    !greeting ||
    greeting.length > 500 ||
    !instructions ||
    instructions.length > 12000 ||
    draft.personality.length > 1000
  ) {
    return {
      ok: false,
      message:
        "Enter a greeting and responsibilities within their character limits.",
      section: "intelligence",
    };
  }
  if (
    languages.length === 0 ||
    languages.length > 10 ||
    new Set(languages).size !== languages.length ||
    languages.some((code) => !/^[a-z]{2,3}(?:-[A-Z]{2})?$/.test(code))
  ) {
    return {
      ok: false,
      message:
        "Enter 1–10 unique language codes, such as en-IN, te-IN, hi-IN.",
      section: "voice",
    };
  }
  return {
    ok: true,
    draft: {
      ...draft,
      name,
      greeting,
      instructions,
      description: draft.description.trim(),
      personality: draft.personality.trim(),
      languages,
      desired_channels: draft.desired_channels ?? [],
      knowledge_source_ids: draft.knowledge_source_ids ?? [],
      callback_config: draft.callback_config ?? null,
      workflow_config: draft.workflow_config ?? null,
    },
  };
}
