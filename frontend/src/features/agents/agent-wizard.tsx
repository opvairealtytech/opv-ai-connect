"use client";

import { useState, type FormEvent } from "react";
import { ArrowLeft, ArrowRight, Check } from "lucide-react";
import type { KnowledgeSource } from "@/features/knowledge/knowledge-api";
import type {
  AgentDraft,
  CallbackConfig,
  DesiredChannel,
  LeadSourceType,
  Template,
  TemplateId,
  WorkflowConfig,
} from "./agent-api";
import {
  commonLanguages,
  composeTeachingInstructions,
  desiredChannelLabels,
  templateDescriptions,
  templateNames,
} from "./agent-studio-model";

const wizardSteps = [
  "Choose a role",
  "Personalize & schedule",
  "Sources & channels",
  "Teach & rules",
  "Review & save",
];

const roleOrder: TemplateId[] = [
  "instant_callback",
  "sales",
  "receptionist",
  "customer_support",
  "appointment",
  "followup",
  "website_chatbot",
  "custom",
];

const channelOrder: { id: DesiredChannel; label: string; hint: string }[] = [
  { id: "phone", label: "Phone calls", hint: "Handle inbound or outbound calls." },
  { id: "whatsapp", label: "WhatsApp", hint: "Reply to customer messages on WhatsApp." },
  { id: "sms", label: "SMS", hint: "Send and handle brief text updates." },
  { id: "email", label: "Email", hint: "Respond to customer email enquiries." },
  { id: "website_chat", label: "Website chat", hint: "Assist visitors directly on your website." },
];

const callbackObjectives = [
  "Understand customer requirements",
  "Collect budget information",
  "Collect preferred location",
  "Explain products and services",
  "Identify interested customers",
  "Arrange human callbacks",
  "Request appointments",
  "Schedule follow-ups",
];

const leadSourceOptions: { id: LeadSourceType; label: string; connected: boolean }[] = [
  { id: "website_form", label: "Website enquiry forms", connected: true },
  { id: "website_chatbot", label: "Website chatbots", connected: true },
  { id: "api", label: "API integrations", connected: true },
  { id: "crm", label: "CRM integrations", connected: false },
  { id: "whatsapp", label: "WhatsApp enquiries", connected: false },
  { id: "meta_lead_forms", label: "Meta lead forms", connected: false },
];

type Props = {
  templates: Template[];
  knowledgeSources?: KnowledgeSource[];
  disabled: boolean;
  onCancel: () => void;
  onCreateDraft: (template: TemplateId, draft: AgentDraft) => Promise<void>;
};

export function AgentCreationWizard({
  templates,
  knowledgeSources = [],
  disabled,
  onCancel,
  onCreateDraft,
}: Props) {
  const [step, setStep] = useState(0);
  const [selectedRole, setSelectedRole] = useState<TemplateId | "">("");
  const [name, setName] = useState("");
  const [greeting, setGreeting] = useState("Hello! How can I help you today?");
  const [personality, setPersonality] = useState("Professional, helpful and concise.");
  const [languages, setLanguages] = useState<string[]>(["en-IN"]);
  const [desiredChannels, setDesiredChannels] = useState<DesiredChannel[]>([]);
  const [selectedKnowledgeIds, setSelectedKnowledgeIds] = useState<string[]>([]);
  const [businessDescription, setBusinessDescription] = useState("");
  const [responsibilities, setResponsibilities] = useState("");
  const [questionsToAnswer, setQuestionsToAnswer] = useState("");
  const [infoToCollect, setInfoToCollect] = useState("");
  const [tasksToAvoid, setTasksToAvoid] = useState("");

  // Shared workflow & schedule fields
  const [hoursStart, setHoursStart] = useState("09:00");
  const [hoursEnd, setHoursEnd] = useState("18:00");
  const [timezone, setTimezone] = useState("Asia/Kolkata");
  const [escalationRules, setEscalationRules] = useState(
    "Hand over to a human team member when requested or when approval is required.",
  );

  // Instant Callback fields
  const [objectives, setObjectives] = useState<string[]>([
    "Understand customer requirements",
    "Identify interested customers",
    "Arrange human callbacks",
  ]);
  const [customObjective, setCustomObjective] = useState("");
  const [leadSources, setLeadSources] = useState<LeadSourceType[]>(["website_form"]);
  const [callbackDelaySeconds, setCallbackDelaySeconds] = useState(60);
  const [maxRetries, setMaxRetries] = useState(3);
  const [retryIntervalMinutes, setRetryIntervalMinutes] = useState(30);
  const [humanCallbackRules, setHumanCallbackRules] = useState(
    "Escalate when customer requests a human specialist.",
  );
  const [appointmentRules, setAppointmentRules] = useState(
    "Collect preferred date and time; never claim a booking is confirmed.",
  );
  const [qualificationCriteria, setQualificationCriteria] = useState(
    "Interested customer with clear requirement and valid contact details.",
  );

  // Outbound Sales fields
  const [targetSegment, setTargetSegment] = useState("all_contacts");
  const [productToPromote, setProductToPromote] = useState("");

  // Receptionist fields
  const [departmentsText, setDepartmentsText] = useState("Sales, Support, Billing");
  const [afterHoursBehavior, setAfterHoursBehavior] = useState("Collect callback request");

  // Support fields
  const [commonIssuesText, setCommonIssuesText] = useState("Order status, Pricing, Account help");
  const [responsibleTeam, setResponsibleTeam] = useState("Customer Support");

  // Appointment fields
  const [servicesText, setServicesText] = useState("Consultation");
  const [businessLocation, setBusinessLocation] = useState("");
  const [durationMinutes, setDurationMinutes] = useState(30);

  // Follow-up fields
  const [followupStages, setFollowupStages] = useState<string[]>(["contacted", "qualified"]);
  const [followupIntervalHours, setFollowupIntervalHours] = useState(24);
  const [stopConditions, setStopConditions] = useState("Stop on opt-out, completion, or escalation");

  // Website Assistant fields
  const [authorizedDomain, setAuthorizedDomain] = useState("");
  const [appearanceTitle, setAppearanceTitle] = useState("Website Assistant");

  const [stepError, setStepError] = useState("");

  function selectRole(role: TemplateId) {
    setSelectedRole(role);
    setStepError("");
    const tpl = templates.find((t) => t.id === role);
    if (!name.trim()) setName(templateNames[role]);
    if (role === "instant_callback" || role === "receptionist" || role === "sales") {
      setDesiredChannels(["phone"]);
    } else if (role === "website_chatbot") {
      setDesiredChannels(["website_chat"]);
    } else if (role === "followup") {
      setDesiredChannels(["whatsapp", "email"]);
    }
    if (tpl) {
      setGreeting(tpl.draft.greeting);
      setPersonality(tpl.draft.personality);
      setBusinessDescription(tpl.draft.description);
      if (!responsibilities.trim()) setResponsibilities(tpl.draft.instructions);
      if (tpl.draft.languages.length > 0) setLanguages(tpl.draft.languages);
    } else {
      setBusinessDescription(templateDescriptions[role]);
    }
  }

  function toggleItem<T>(list: T[], value: T, setter: (next: T[]) => void) {
    setter(
      list.includes(value)
        ? list.filter((item) => item !== value)
        : [...list, value],
    );
  }

  function nextStep() {
    setStepError("");
    if (step === 0 && !selectedRole) {
      setStepError("Select a role for your AI employee.");
      return;
    }
    if (step === 1) {
      if (!name.trim()) {
        setStepError("Enter a name for your AI employee.");
        return;
      }
      if (!greeting.trim()) {
        setStepError("Enter a greeting message.");
        return;
      }
    }
    if (step === 3 && !responsibilities.trim()) {
      setStepError("Describe what your AI employee should accomplish.");
      return;
    }
    setStep((s) => Math.min(wizardSteps.length - 1, s + 1));
  }

  async function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedRole || disabled) return;
    const instructions = composeTeachingInstructions({
      responsibilities,
      questionsToAnswer,
      infoToCollect,
      tasksToAvoid,
    });
    if (!instructions.trim()) {
      setStepError("Describe what your AI employee should accomplish.");
      setStep(3);
      return;
    }

    const callback_config: CallbackConfig | null =
      selectedRole === "instant_callback"
        ? {
            objectives,
            custom_objective: customObjective.trim(),
            lead_sources: leadSources,
            callback_delay_seconds: callbackDelaySeconds,
            calling_hours_start: hoursStart,
            calling_hours_end: hoursEnd,
            timezone: timezone.trim() || "Asia/Kolkata",
            max_retries: maxRetries,
            retry_interval_minutes: retryIntervalMinutes,
            human_callback_rules: humanCallbackRules.trim(),
            appointment_rules: appointmentRules.trim(),
            qualification_criteria: qualificationCriteria.trim(),
          }
        : null;

    const workflow_config: WorkflowConfig = {
      business_objective: businessDescription.trim() || templateDescriptions[selectedRole],
      trigger:
        selectedRole === "instant_callback"
          ? "enquiry.received"
          : selectedRole === "receptionist"
            ? "call.incoming"
            : selectedRole === "appointment"
              ? "appointment.requested"
              : selectedRole === "followup"
                ? "followup.required"
                : selectedRole === "website_chatbot"
                  ? "website.visitor_message"
                  : selectedRole === "sales"
                    ? "campaign.scheduled"
                    : "support.message",
      input_sources:
        selectedRole === "instant_callback"
          ? leadSources
          : selectedRole === "sales"
            ? [targetSegment]
            : selectedRole === "followup"
              ? followupStages
              : desiredChannels,
      permitted_actions: ["read_authorized_knowledge", "find_customer", "request_human_callback"],
      escalation_rules: escalationRules.trim(),
      operating_hours_start: hoursStart,
      operating_hours_end: hoursEnd,
      timezone: timezone.trim() || "Asia/Kolkata",
      output_requirements: "Record structured summary and next action.",
      success_criteria: templateDescriptions[selectedRole],
      paused: false,
      outbound_sales:
        selectedRole === "sales"
          ? {
              target_segment: targetSegment,
              product_to_promote: productToPromote.trim(),
              qualification_questions: questionsToAnswer
                .split("\n")
                .map((s) => s.trim())
                .filter(Boolean)
                .slice(0, 10),
              max_retries: maxRetries,
              retry_interval_minutes: retryIntervalMinutes,
              handover_rules: escalationRules.trim(),
            }
          : null,
      receptionist:
        selectedRole === "receptionist"
          ? {
              phone_number_label: "Pending number connection",
              departments: departmentsText
                .split(",")
                .map((s) => s.trim())
                .filter(Boolean)
                .slice(0, 15),
              transfer_rules: escalationRules.trim(),
              after_hours_behavior: afterHoursBehavior.trim(),
            }
          : null,
      customer_support:
        selectedRole === "customer_support"
          ? {
              common_issues: commonIssuesText
                .split(",")
                .map((s) => s.trim())
                .filter(Boolean)
                .slice(0, 15),
              allowed_support_actions: ["Answer from verified knowledge"],
              escalation_conditions: escalationRules.trim(),
              responsible_team: responsibleTeam.trim(),
            }
          : null,
      appointment:
        selectedRole === "appointment"
          ? {
              services: servicesText
                .split(",")
                .map((s) => s.trim())
                .filter(Boolean)
                .slice(0, 20),
              business_location: businessLocation.trim(),
              duration_minutes: durationMinutes,
              working_days: ["Mon", "Tue", "Wed", "Thu", "Fri"],
              calendar_integration: "not_connected",
              booking_rules: escalationRules.trim(),
              reminder_preferences: "none",
            }
          : null,
      followup:
        selectedRole === "followup"
          ? {
              lead_stages: followupStages,
              followup_channels: desiredChannels,
              interval_hours: followupIntervalHours,
              max_attempts: maxRetries,
              stop_conditions: stopConditions.trim(),
            }
          : null,
      website_chatbot:
        selectedRole === "website_chatbot"
          ? {
              authorized_domain: authorizedDomain.trim(),
              appearance_title: appearanceTitle.trim() || "Website Assistant",
              info_to_collect: infoToCollect
                .split(",")
                .map((s) => s.trim())
                .filter(Boolean)
                .slice(0, 10),
              qualification_questions: questionsToAnswer
                .split("\n")
                .map((s) => s.trim())
                .filter(Boolean)
                .slice(0, 10),
              callback_behavior: "offer_callback",
            }
          : null,
    };

    await onCreateDraft(selectedRole, {
      name: name.trim(),
      template: selectedRole,
      description: businessDescription.trim().slice(0, 1000),
      greeting: greeting.trim().slice(0, 500),
      instructions: instructions.slice(0, 12000),
      personality: personality.trim().slice(0, 1000),
      languages,
      desired_channels: desiredChannels,
      knowledge_source_ids: selectedKnowledgeIds,
      callback_config,
      workflow_config,
    });
  }

  return (
    <div className="agent-panel agent-wizard">
      <div className="agent-heading-row">
        <div>
          <h2>Create AI employee</h2>
          <p className="agent-caption">
            Step {step + 1} of {wizardSteps.length}: {wizardSteps[step]}
          </p>
        </div>
        <button type="button" disabled={disabled} onClick={onCancel}>
          Cancel
        </button>
      </div>

      <ol className="agent-wizard-steps" aria-label="Creation steps">
        {wizardSteps.map((label, idx) => (
          <li
            key={label}
            className={
              idx < step ? "is-done" : idx === step ? "is-current" : undefined
            }
          >
            <span>{idx < step ? <Check size={13} /> : idx + 1}</span>
            <span>{label}</span>
          </li>
        ))}
      </ol>

      {stepError && (
        <p role="alert" className="agent-error">
          {stepError}
        </p>
      )}

      <form
        className="agent-wizard-body"
        onSubmit={(event) => void handleSave(event)}
      >
        {step === 0 && (
          <div className="agent-wizard-step">
            <h3>What would you like your AI employee to do?</h3>
            <div className="agent-role-grid">
              {roleOrder.map((roleId) => {
                const tpl = templates.find((item) => item.id === roleId);
                const selected = selectedRole === roleId;
                return (
                  <button
                    key={roleId}
                    type="button"
                    aria-pressed={selected}
                    className={`agent-role-card${selected ? " is-selected" : ""}`}
                    disabled={disabled}
                    onClick={() => selectRole(roleId)}
                  >
                    <strong>{templateNames[roleId]}</strong>
                    <span>{tpl?.description ?? templateDescriptions[roleId]}</span>
                  </button>
                );
              })}
            </div>
            {selectedRole === "instant_callback" && (
              <div className="agent-wizard-step" style={{ marginTop: "0.5rem" }}>
                <h4>What should your AI accomplish?</h4>
                <div className="agent-chip-grid">
                  {callbackObjectives.map((obj) => (
                    <button
                      key={obj}
                      type="button"
                      aria-pressed={objectives.includes(obj)}
                      className={`agent-chip${objectives.includes(obj) ? " is-selected" : ""}`}
                      onClick={() => toggleItem(objectives, obj, setObjectives)}
                    >
                      {obj}
                    </button>
                  ))}
                </div>
                <label htmlFor="wizard-custom-obj">Custom objective</label>
                <input
                  id="wizard-custom-obj"
                  maxLength={500}
                  value={customObjective}
                  onChange={(e) => setCustomObjective(e.target.value)}
                />
              </div>
            )}
          </div>
        )}

        {step === 1 && (
          <div className="agent-wizard-step agent-form-fields">
            <h3>Personalize &amp; schedule</h3>
            <label htmlFor="wizard-name">Employee name</label>
            <input
              id="wizard-name"
              maxLength={120}
              required
              disabled={disabled}
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
            <label htmlFor="wizard-greeting">Greeting</label>
            <textarea
              id="wizard-greeting"
              maxLength={500}
              rows={2}
              required
              disabled={disabled}
              value={greeting}
              onChange={(e) => setGreeting(e.target.value)}
            />
            <label htmlFor="wizard-personality">Personality &amp; tone</label>
            <textarea
              id="wizard-personality"
              maxLength={1000}
              rows={2}
              disabled={disabled}
              value={personality}
              onChange={(e) => setPersonality(e.target.value)}
            />
            <fieldset className="agent-fieldset">
              <legend>Preferred languages</legend>
              <div className="agent-chip-grid">
                {commonLanguages.map((lang) => {
                  const active = languages.includes(lang.code);
                  return (
                    <button
                      key={lang.code}
                      type="button"
                      aria-pressed={active}
                      className={`agent-chip${active ? " is-selected" : ""}`}
                      disabled={disabled}
                      onClick={() =>
                        setLanguages((prev) =>
                          prev.includes(lang.code)
                            ? prev.length > 1
                              ? prev.filter((c) => c !== lang.code)
                              : prev
                            : [...prev, lang.code],
                        )
                      }
                    >
                      {lang.label} ({lang.code})
                    </button>
                  );
                })}
              </div>
            </fieldset>

            <div className="registration-form__row">
              <div>
                <label htmlFor="wizard-hours-start">Operating hours start</label>
                <input
                  id="wizard-hours-start"
                  value={hoursStart}
                  onChange={(e) => setHoursStart(e.target.value)}
                />
              </div>
              <div>
                <label htmlFor="wizard-hours-end">Operating hours end</label>
                <input
                  id="wizard-hours-end"
                  value={hoursEnd}
                  onChange={(e) => setHoursEnd(e.target.value)}
                />
              </div>
            </div>
            <label htmlFor="wizard-tz">Timezone</label>
            <input
              id="wizard-tz"
              value={timezone}
              onChange={(e) => setTimezone(e.target.value)}
            />

            {selectedRole === "instant_callback" && (
              <>
                <label htmlFor="wizard-delay">Desired callback delay (seconds)</label>
                <input
                  id="wizard-delay"
                  type="number"
                  min={0}
                  max={86400}
                  value={callbackDelaySeconds}
                  onChange={(e) => setCallbackDelaySeconds(Number(e.target.value) || 0)}
                />
                <div className="registration-form__row">
                  <div>
                    <label htmlFor="wizard-retries">Max retry attempts</label>
                    <input
                      id="wizard-retries"
                      type="number"
                      min={0}
                      max={10}
                      value={maxRetries}
                      onChange={(e) => setMaxRetries(Number(e.target.value) || 0)}
                    />
                  </div>
                  <div>
                    <label htmlFor="wizard-retry-min">Retry interval (minutes)</label>
                    <input
                      id="wizard-retry-min"
                      type="number"
                      min={5}
                      max={1440}
                      value={retryIntervalMinutes}
                      onChange={(e) => setRetryIntervalMinutes(Number(e.target.value) || 5)}
                    />
                  </div>
                </div>
              </>
            )}

            {selectedRole === "appointment" && (
              <>
                <label htmlFor="wizard-services">Available services (comma-separated)</label>
                <input
                  id="wizard-services"
                  value={servicesText}
                  onChange={(e) => setServicesText(e.target.value)}
                />
                <label htmlFor="wizard-location">Business location</label>
                <input
                  id="wizard-location"
                  value={businessLocation}
                  onChange={(e) => setBusinessLocation(e.target.value)}
                  placeholder="e.g. Jubilee Hills Clinic, Hyderabad"
                />
                <label htmlFor="wizard-duration">Appointment duration (minutes)</label>
                <input
                  id="wizard-duration"
                  type="number"
                  min={5}
                  max={480}
                  value={durationMinutes}
                  onChange={(e) => setDurationMinutes(Number(e.target.value) || 30)}
                />
              </>
            )}

            {selectedRole === "followup" && (
              <div className="registration-form__row">
                <div>
                  <label htmlFor="wizard-fu-hours">Follow-up interval (hours)</label>
                  <input
                    id="wizard-fu-hours"
                    type="number"
                    min={1}
                    max={720}
                    value={followupIntervalHours}
                    onChange={(e) => setFollowupIntervalHours(Number(e.target.value) || 24)}
                  />
                </div>
                <div>
                  <label htmlFor="wizard-fu-attempts">Maximum attempts</label>
                  <input
                    id="wizard-fu-attempts"
                    type="number"
                    min={1}
                    max={10}
                    value={maxRetries}
                    onChange={(e) => setMaxRetries(Number(e.target.value) || 1)}
                  />
                </div>
              </div>
            )}

            <div className="agent-integration-note">
              <strong>Voice &amp; live telephony not connected yet</strong>
              <p>
                A voice catalog and phone number selector will appear here once
                telephony and speech providers are connected.
              </p>
            </div>
          </div>
        )}

        {step === 2 && (
          <div className="agent-wizard-step agent-form-fields">
            {selectedRole === "instant_callback" && (
              <>
                <h3>Where do your enquiries come from?</h3>
                <div className="agent-role-grid">
                  {leadSourceOptions.map((src) => {
                    const active = leadSources.includes(src.id);
                    return (
                      <button
                        key={src.id}
                        type="button"
                        aria-pressed={active}
                        className={`agent-role-card${active ? " is-selected" : ""}`}
                        onClick={() => toggleItem(leadSources, src.id, setLeadSources)}
                      >
                        <strong>{src.label}</strong>
                        <small>
                          {src.connected
                            ? "Ingestion endpoint ready"
                            : "External connector not connected"}
                        </small>
                      </button>
                    );
                  })}
                </div>
              </>
            )}

            {selectedRole === "sales" && (
              <>
                <h3>Which customers should your AI contact?</h3>
                <label htmlFor="wizard-segment">Customer segment</label>
                <select
                  id="wizard-segment"
                  value={targetSegment}
                  onChange={(e) => setTargetSegment(e.target.value)}
                >
                  <option value="all_contacts">Workspace Customers (consent verified only)</option>
                  <option value="csv_import">Imported customer list (consent verified only)</option>
                </select>
                <label htmlFor="wizard-product">Product or service to promote</label>
                <input
                  id="wizard-product"
                  value={productToPromote}
                  onChange={(e) => setProductToPromote(e.target.value)}
                  placeholder="e.g. Enterprise Annual Plan"
                />
              </>
            )}

            {selectedRole === "receptionist" && (
              <>
                <h3>Departments &amp; after-hours handling</h3>
                <label htmlFor="wizard-depts">Business departments (comma-separated)</label>
                <input
                  id="wizard-depts"
                  value={departmentsText}
                  onChange={(e) => setDepartmentsText(e.target.value)}
                />
                <label htmlFor="wizard-after-hours">When staff are unavailable</label>
                <input
                  id="wizard-after-hours"
                  value={afterHoursBehavior}
                  onChange={(e) => setAfterHoursBehavior(e.target.value)}
                />
              </>
            )}

            {selectedRole === "customer_support" && (
              <>
                <h3>Common issues &amp; support team</h3>
                <label htmlFor="wizard-issues">Common customer issues (comma-separated)</label>
                <input
                  id="wizard-issues"
                  value={commonIssuesText}
                  onChange={(e) => setCommonIssuesText(e.target.value)}
                />
                <label htmlFor="wizard-team">Responsible human team</label>
                <input
                  id="wizard-team"
                  value={responsibleTeam}
                  onChange={(e) => setResponsibleTeam(e.target.value)}
                />
              </>
            )}

            {selectedRole === "followup" && (
              <>
                <h3>Which leads should your AI follow up with?</h3>
                <div className="agent-chip-grid">
                  {["new", "contacted", "qualified"].map((stage) => (
                    <button
                      key={stage}
                      type="button"
                      aria-pressed={followupStages.includes(stage)}
                      className={`agent-chip${followupStages.includes(stage) ? " is-selected" : ""}`}
                      onClick={() => toggleItem(followupStages, stage, setFollowupStages)}
                    >
                      {stage}
                    </button>
                  ))}
                </div>
                <label htmlFor="wizard-stop">When follow-up must stop</label>
                <input
                  id="wizard-stop"
                  value={stopConditions}
                  onChange={(e) => setStopConditions(e.target.value)}
                />
              </>
            )}

            {selectedRole === "website_chatbot" && (
              <>
                <h3>Website domain &amp; widget</h3>
                <label htmlFor="wizard-domain">Authorized website domain</label>
                <input
                  id="wizard-domain"
                  value={authorizedDomain}
                  onChange={(e) => setAuthorizedDomain(e.target.value)}
                  placeholder="https://yourcompany.com"
                />
                <label htmlFor="wizard-widget-title">Assistant display title</label>
                <input
                  id="wizard-widget-title"
                  value={appearanceTitle}
                  onChange={(e) => setAppearanceTitle(e.target.value)}
                />
              </>
            )}

            <h3>Where should your AI communicate?</h3>
            <div className="agent-role-grid">
              {channelOrder.map((ch) => {
                const active = desiredChannels.includes(ch.id);
                return (
                  <button
                    key={ch.id}
                    type="button"
                    aria-pressed={active}
                    className={`agent-role-card${active ? " is-selected" : ""}`}
                    disabled={disabled}
                    onClick={() => toggleItem(desiredChannels, ch.id, setDesiredChannels)}
                  >
                    <strong>{ch.label}</strong>
                    <span>{ch.hint}</span>
                    <small>Status: Not connected yet</small>
                  </button>
                );
              })}
            </div>
          </div>
        )}

        {step === 3 && (
          <div className="agent-wizard-step agent-form-fields">
            <h3>What should your AI know &amp; accomplish?</h3>
            {knowledgeSources.length > 0 && (
              <fieldset className="agent-fieldset">
                <legend>Select workspace knowledge sources</legend>
                <div className="agent-chip-grid">
                  {knowledgeSources.map((src) => {
                    const active = selectedKnowledgeIds.includes(src.id);
                    return (
                      <button
                        key={src.id}
                        type="button"
                        aria-pressed={active}
                        className={`agent-chip${active ? " is-selected" : ""}`}
                        onClick={() =>
                          toggleItem(selectedKnowledgeIds, src.id, setSelectedKnowledgeIds)
                        }
                      >
                        {src.title} ({src.status})
                      </button>
                    );
                  })}
                </div>
              </fieldset>
            )}
            <label htmlFor="wizard-business">About your business</label>
            <textarea
              id="wizard-business"
              maxLength={1000}
              rows={2}
              disabled={disabled}
              value={businessDescription}
              onChange={(e) => setBusinessDescription(e.target.value)}
            />
            <label htmlFor="wizard-responsibilities">What should your AI accomplish?</label>
            <textarea
              id="wizard-responsibilities"
              maxLength={6000}
              rows={4}
              required
              disabled={disabled}
              value={responsibilities}
              onChange={(e) => setResponsibilities(e.target.value)}
            />
            <label htmlFor="wizard-questions">Questions to ask or answer</label>
            <textarea
              id="wizard-questions"
              maxLength={2000}
              rows={2}
              disabled={disabled}
              value={questionsToAnswer}
              onChange={(e) => setQuestionsToAnswer(e.target.value)}
            />
            <label htmlFor="wizard-collect">Information to collect</label>
            <textarea
              id="wizard-collect"
              maxLength={2000}
              rows={2}
              disabled={disabled}
              value={infoToCollect}
              onChange={(e) => setInfoToCollect(e.target.value)}
            />
            <label htmlFor="wizard-escalation">When should a human take over?</label>
            <textarea
              id="wizard-escalation"
              maxLength={1000}
              rows={2}
              disabled={disabled}
              value={escalationRules}
              onChange={(e) => setEscalationRules(e.target.value)}
            />
            {selectedRole === "instant_callback" && (
              <>
                <label htmlFor="wizard-human-rules">Human callback rules</label>
                <textarea
                  id="wizard-human-rules"
                  rows={2}
                  value={humanCallbackRules}
                  onChange={(e) => setHumanCallbackRules(e.target.value)}
                />
                <label htmlFor="wizard-appt-rules">Appointment request rules</label>
                <textarea
                  id="wizard-appt-rules"
                  rows={2}
                  value={appointmentRules}
                  onChange={(e) => setAppointmentRules(e.target.value)}
                />
                <label htmlFor="wizard-qual">Interested-customer criteria</label>
                <textarea
                  id="wizard-qual"
                  rows={2}
                  value={qualificationCriteria}
                  onChange={(e) => setQualificationCriteria(e.target.value)}
                />
              </>
            )}
            <label htmlFor="wizard-avoid">What tasks must it not perform?</label>
            <textarea
              id="wizard-avoid"
              maxLength={2000}
              rows={2}
              disabled={disabled}
              value={tasksToAvoid}
              onChange={(e) => setTasksToAvoid(e.target.value)}
            />
          </div>
        )}

        {step === 4 && (
          <div className="agent-wizard-step">
            <h3>Review and save as draft</h3>
            <p className="agent-caption">
              Publishing a configuration does not activate live calls or messages
              until required integrations and the universal AI runtime are connected.
            </p>
            <dl className="agent-details">
              <div>
                <dt>Employee name</dt>
                <dd>{name.trim()}</dd>
              </div>
              <div>
                <dt>Role workflow</dt>
                <dd>{selectedRole ? templateNames[selectedRole] : "Not selected"}</dd>
              </div>
              <div>
                <dt>Languages</dt>
                <dd>{languages.join(", ")}</dd>
              </div>
              <div>
                <dt>Operating hours</dt>
                <dd>
                  {hoursStart}–{hoursEnd} ({timezone})
                </dd>
              </div>
              <div>
                <dt>Desired channels</dt>
                <dd>
                  {desiredChannels.length > 0
                    ? desiredChannels.map((c) => desiredChannelLabels[c]).join(", ")
                    : "None selected"}
                </dd>
              </div>
              <div>
                <dt>Readiness state</dt>
                <dd>
                  Draft (Configuration saved: Yes · Published: No · Integrations
                  connected: 0 · Runtime ready: No · Active: No)
                </dd>
              </div>
            </dl>
          </div>
        )}

        <div className="agent-wizard-footer">
          {step > 0 && (
            <button
              type="button"
              disabled={disabled}
              onClick={() => {
                setStepError("");
                setStep((s) => s - 1);
              }}
            >
              <ArrowLeft size={15} aria-hidden="true" /> Back
            </button>
          )}
          {step < wizardSteps.length - 1 ? (
            <button
              type="button"
              className="agent-primary"
              disabled={disabled}
              onClick={nextStep}
            >
              Next <ArrowRight size={15} aria-hidden="true" />
            </button>
          ) : (
            <button type="submit" className="agent-primary" disabled={disabled}>
              Save as draft
            </button>
          )}
        </div>
      </form>
    </div>
  );
}
