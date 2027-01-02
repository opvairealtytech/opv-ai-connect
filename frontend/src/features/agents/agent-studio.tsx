"use client";

import { useEffect, useRef } from "react";
import {
  ArrowRight,
  BookOpen,
  Bot,
  FileText,
  LayoutDashboard,
  MessageCircle,
  Network,
  PhoneCall,
  ShieldCheck,
  type LucideIcon,
} from "lucide-react";
import type { KnowledgeSource } from "@/features/knowledge/knowledge-api";
import type {
  Agent,
  AgentDraft,
  AgentOperations,
  AgentReadiness,
  AgentVersion,
  DesiredChannel,
} from "./agent-api";
import {
  agentStatusLabel,
  desiredChannelLabels,
  templateNames,
} from "./agent-studio-model";
import { AgentPlayground } from "./agent-playground";

export type StudioSection =
  | "overview"
  | "operations"
  | "intelligence"
  | "voice"
  | "channels"
  | "knowledge"
  | "playground"
  | "versions"
  | "settings";

const sections: { id: StudioSection; label: string; icon: LucideIcon }[] = [
  { id: "overview", label: "Overview & Readiness", icon: LayoutDashboard },
  { id: "operations", label: "Operations Dashboard", icon: ShieldCheck },
  { id: "intelligence", label: "Responsibilities & Teaching", icon: Bot },
  { id: "voice", label: "Language & Voice", icon: PhoneCall },
  { id: "channels", label: "Channels", icon: Network },
  { id: "knowledge", label: "Knowledge", icon: BookOpen },
  { id: "playground", label: "Test", icon: MessageCircle },
  { id: "versions", label: "Version History", icon: FileText },
  { id: "settings", label: "Advanced Settings", icon: ShieldCheck },
];

const channelChoices: DesiredChannel[] = [
  "phone",
  "whatsapp",
  "sms",
  "email",
  "website_chat",
];

type EditableField = Exclude<
  keyof AgentDraft,
  | "template"
  | "languages"
  | "desired_channels"
  | "knowledge_source_ids"
  | "callback_config"
  | "workflow_config"
>;

type Props = {
  token?: string;
  org?: string;
  agent: Agent;
  draft: AgentDraft;
  languages: string;
  section: StudioSection;
  onSection: (section: StudioSection) => void;
  disabled: boolean;
  editable: boolean;
  canWrite: boolean;
  dirty: boolean;
  versions: AgentVersion[];
  versionsOffset: number | null;
  preview: AgentVersion | null;
  readiness?: AgentReadiness | null;
  operations?: AgentOperations | null;
  onOpenCallbackOperations?: () => void;
  onPreview: (version: AgentVersion | null) => void;
  onChange: (field: EditableField, value: string) => void;
  onLanguages: (value: string) => void;
  onToggleChannel: (channel: DesiredChannel) => void;
  knowledgeSources?: KnowledgeSource[];
  onToggleKnowledge?: (sourceId: string) => void;
  onBack: () => void;
  onReload: () => void;
  onSave: () => void;
  onPublish: () => void;
  onArchive: () => void;
  onRestore: (versionId: string) => void;
  onMoreVersions: () => void;
};

export function AgentStudio(props: Props) {
  const {
    token,
    org,
    agent,
    draft,
    languages,
    section,
    onSection,
    disabled,
    editable,
    canWrite,
    dirty,
    versions,
    versionsOffset,
    preview,
    readiness = null,
    operations = null,
    onOpenCallbackOperations,
    onPreview,
    onChange,
    onLanguages,
    onToggleChannel,
    knowledgeSources = [],
    onToggleKnowledge,
    onBack,
    onReload,
    onSave,
    onPublish,
    onArchive,
    onRestore,
    onMoreVersions,
  } = props;
  const titleRef = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    titleRef.current?.focus();
  }, [agent.id]);

  const locked = disabled || !editable;
  const activeName = sections.find((item) => item.id === section)?.label;
  const desiredChannels = draft.desired_channels ?? [];

  return (
    <div className="agent-studio">
      <button
        type="button"
        className="agent-back"
        disabled={disabled}
        onClick={onBack}
      >
        <span aria-hidden="true">←</span> All AI employees
      </button>
      <header className="agent-panel agent-studio-header">
        <div className="agent-identity">
          <span className="agent-avatar">
            <Bot size={26} aria-hidden="true" />
          </span>
          <div>
            <h2 ref={titleRef} tabIndex={-1}>
              {agent.draft.name}
            </h2>
            <p>{templateNames[agent.draft.template]}</p>
            <span
              className="agent-status"
              data-status={
                agent.status === "archived"
                  ? "archived"
                  : agent.published_version_id
                    ? "published"
                    : "draft"
              }
            >
              {agentStatusLabel(agent)}
            </span>
          </div>
        </div>
        <div className="agent-actions">
          <button type="button" disabled={disabled} onClick={onReload}>
            Reload
          </button>
          {editable && (
            <>
              <button
                type="button"
                disabled={disabled || !dirty}
                onClick={onSave}
              >
                Save draft
              </button>
              <button
                type="button"
                className="agent-primary"
                disabled={disabled || dirty}
                onClick={onPublish}
              >
                Publish configuration
              </button>
            </>
          )}
        </div>
        {dirty && (
          <p className="agent-unsaved" role="status">
            Unsaved changes. Save your draft before publishing or leaving this AI
            employee.
          </p>
        )}
        {!canWrite && <p>Your workspace role has read-only access.</p>}
      </header>

      <div className="agent-studio-layout">
        <nav
          className="agent-panel agent-studio-nav"
          aria-label="AI employee configuration"
        >
          {sections.map(({ id, label, icon: Icon }) => (
            <button
              type="button"
              key={id}
              aria-current={section === id ? "page" : undefined}
              disabled={disabled}
              onClick={() => onSection(id)}
            >
              <Icon aria-hidden="true" size={18} />
              <span>{label}</span>
              {section === id && <ArrowRight aria-hidden="true" size={14} />}
            </button>
          ))}
        </nav>
        <section
          className="agent-panel agent-studio-content"
          aria-label={activeName}
        >
          {section === "overview" && (
            <>
              <div className="agent-section-heading">
                <h3>Overview</h3>
                <p>Manage this AI employee’s name, role summary, and status.</p>
              </div>
              <div className="agent-summary-grid">
                <div>
                  <span>Configuration</span>
                  <strong>{agentStatusLabel(agent)}</strong>
                </div>
                <div>
                  <span>Integrations connected</span>
                  <strong>{readiness ? readiness.channels_connected_count : 0}</strong>
                </div>
                <div>
                  <span>Runtime ready</span>
                  <strong>No (runtime not connected)</strong>
                </div>
                <div>
                  <span>Employee active</span>
                  <strong>
                    {readiness?.lifecycle_state === "paused"
                      ? "Paused"
                      : agent.status === "archived"
                        ? "Archived"
                        : "Not active"}
                  </strong>
                </div>
              </div>
              {readiness && readiness.missing_requirements.length > 0 && (
                <div className="agent-integration-note">
                  <strong>Readiness checklist</strong>
                  <ul style={{ margin: "0.4rem 0 0", paddingLeft: "1.2rem" }}>
                    {readiness.missing_requirements.map((item) => (
                      <li key={item}>{item}</li>
                    ))}
                  </ul>
                </div>
              )}
              <fieldset className="agent-form-fields" disabled={locked}>
                <label htmlFor="edit-agent-name">Employee name</label>
                <input
                  id="edit-agent-name"
                  required
                  maxLength={120}
                  value={draft.name}
                  onChange={(e) => onChange("name", e.target.value)}
                />
                <label htmlFor="edit-agent-description">
                  Business &amp; role summary
                </label>
                <textarea
                  id="edit-agent-description"
                  maxLength={1000}
                  rows={3}
                  value={draft.description}
                  onChange={(e) => onChange("description", e.target.value)}
                />
              </fieldset>
              <dl className="agent-details">
                <div>
                  <dt>Assigned role</dt>
                  <dd>{templateNames[agent.draft.template]}</dd>
                </div>
                <div>
                  <dt>Languages</dt>
                  <dd>{agent.draft.languages.join(", ")}</dd>
                </div>
                <div>
                  <dt>Desired channels</dt>
                  <dd>
                    {desiredChannels.length > 0
                      ? desiredChannels
                          .map((c) => desiredChannelLabels[c])
                          .join(", ")
                      : "None selected"}
                  </dd>
                </div>
                <div>
                  <dt>Voice</dt>
                  <dd>Not configured</dd>
                </div>
              </dl>
            </>
          )}
          {section === "operations" && (
            <>
              <div className="agent-section-heading">
                <h3>{templateNames[agent.draft.template]} Operations</h3>
                <p>
                  Actual persisted operational metrics for this AI employee role.
                </p>
              </div>
              <div className="agent-integration-note">
                <strong>AI &amp; communication runtime not connected</strong>
                <p>
                  No calls, conversations, or bookings are simulated. Counts
                  remain 0 until live integrations and the universal runtime are
                  connected.
                </p>
              </div>
              {operations && (
                <div className="agent-summary-grid">
                  {operations.metrics.map((m) => (
                    <div key={m.label}>
                      <span>{m.label}</span>
                      <strong>{m.value}</strong>
                    </div>
                  ))}
                </div>
              )}
              {agent.draft.template === "instant_callback" &&
                onOpenCallbackOperations && (
                  <button
                    type="button"
                    className="agent-primary"
                    onClick={onOpenCallbackOperations}
                  >
                    Open full Callback Operations dashboard
                  </button>
                )}
            </>
          )}
          {section === "intelligence" && (
            <>
              <div className="agent-section-heading">
                <h3>Responsibilities &amp; Teaching</h3>
                <p>
                  Define how this AI employee greets customers and handles
                  enquiries.
                </p>
              </div>
              <div className="agent-integration-note">
                <strong>AI runtime not connected</strong>
                <p>
                  These instructions are saved with your AI employee. Live
                  responses will be enabled when the AI runtime is connected.
                </p>
              </div>
              <fieldset className="agent-form-fields" disabled={locked}>
                <label htmlFor="edit-agent-greeting">Greeting</label>
                <textarea
                  id="edit-agent-greeting"
                  required
                  maxLength={500}
                  rows={3}
                  value={draft.greeting}
                  onChange={(e) => onChange("greeting", e.target.value)}
                />
                <label htmlFor="edit-agent-instructions">
                  Responsibilities &amp; instructions
                </label>
                <textarea
                  id="edit-agent-instructions"
                  required
                  maxLength={12000}
                  rows={10}
                  value={draft.instructions}
                  onChange={(e) => onChange("instructions", e.target.value)}
                />
                <span className="agent-field-hint">
                  {draft.instructions.length}/12000 characters
                </span>
                <label htmlFor="edit-agent-personality">
                  Personality &amp; tone
                </label>
                <textarea
                  id="edit-agent-personality"
                  maxLength={1000}
                  rows={4}
                  value={draft.personality}
                  onChange={(e) => onChange("personality", e.target.value)}
                />
              </fieldset>
            </>
          )}
          {section === "voice" && (
            <>
              <div className="agent-section-heading">
                <h3>Language &amp; Voice</h3>
                <p>Configure the languages this AI employee supports.</p>
              </div>
              <fieldset className="agent-form-fields" disabled={locked}>
                <label htmlFor="edit-agent-languages">
                  Preferred language codes (comma-separated)
                </label>
                <input
                  id="edit-agent-languages"
                  required
                  value={languages}
                  onChange={(e) => onLanguages(e.target.value)}
                  placeholder="en-IN, te-IN, hi-IN"
                />
                <span className="agent-field-hint">
                  Use up to 10 unique codes. Examples: en-IN (English), te-IN
                  (Telugu), hi-IN (Hindi).
                </span>
              </fieldset>
              <div className="agent-integration-note">
                <strong>Voice selection not connected</strong>
                <p>
                  Voice catalog and speech settings will appear here once voice
                  providers are connected. No voice is currently assigned or
                  operational.
                </p>
                <dl className="agent-details">
                  <div>
                    <dt>Speech provider</dt>
                    <dd>Not connected</dd>
                  </div>
                  <div>
                    <dt>Selected voice</dt>
                    <dd>Not configured</dd>
                  </div>
                </dl>
              </div>
            </>
          )}
          {section === "channels" && (
            <>
              <div className="agent-section-heading">
                <h3>Channels</h3>
                <p>
                  Select the communication channels you intend to use for this
                  AI employee.
                </p>
              </div>
              <div className="agent-integration-note">
                <strong>Channel providers not connected</strong>
                <p>
                  Publishing a configuration does not activate live channels.
                  Connected channels: 0.
                </p>
              </div>
              <div className="agent-chip-grid">
                {channelChoices.map((ch) => {
                  const active = desiredChannels.includes(ch);
                  return (
                    <button
                      key={ch}
                      type="button"
                      aria-pressed={active}
                      className={`agent-chip${active ? " is-selected" : ""}`}
                      disabled={locked}
                      onClick={() => onToggleChannel(ch)}
                    >
                      {desiredChannelLabels[ch]}
                    </button>
                  );
                })}
              </div>
            </>
          )}
          {section === "knowledge" && (
            <div className="agent-section-heading">
              <h3>Shared Knowledge</h3>
              <p>
                Assign workspace knowledge sources to this AI employee without
                duplicating data.
              </p>
              {knowledgeSources.length === 0 ? (
                <div className="agent-integration-note">
                  <strong>No workspace knowledge sources yet</strong>
                  <p>
                    Add websites, PDFs, DOCX files, FAQs, or business details in
                    the Knowledge Base section to assign them here.
                  </p>
                </div>
              ) : (
                <div className="agent-chip-grid">
                  {knowledgeSources.map((src) => {
                    const selectedIds = draft.knowledge_source_ids ?? [];
                    const active = selectedIds.includes(src.id);
                    return (
                      <button
                        key={src.id}
                        type="button"
                        aria-pressed={active}
                        className={`agent-chip${active ? " is-selected" : ""}`}
                        disabled={locked || !onToggleKnowledge}
                        onClick={() => onToggleKnowledge?.(src.id)}
                      >
                        {src.title} ({src.status})
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          )}
          {section === "playground" && (
            token && org ? (
              <AgentPlayground
                token={token}
                org={org}
                agent={agent}
                disabled={disabled}
              />
            ) : (
              <div className="agent-section-heading">
                <h3>Test</h3>
                <p>Select a workspace to test your AI employee.</p>
              </div>
            )
          )}
          {section === "versions" && (
            <>
              <div className="agent-section-heading">
                <h3>Version History</h3>
                <p>Review published configurations or restore one as a draft.</p>
              </div>
              {!versions.length && <p>No published versions yet.</p>}
              <ul className="agent-list">
                {versions.map((item) => (
                  <li key={item.id} className="agent-version">
                    <button
                      type="button"
                      disabled={disabled}
                      onClick={() => onPreview(item)}
                    >
                      Version {item.number}{" "}
                      {item.id === agent.published_version_id
                        ? "(current)"
                        : ""}
                    </button>
                    {editable && (
                      <button
                        type="button"
                        disabled={disabled || dirty}
                        onClick={() => onRestore(item.id)}
                      >
                        Restore to draft
                      </button>
                    )}
                  </li>
                ))}
              </ul>
              {versionsOffset !== null && (
                <button
                  type="button"
                  disabled={disabled}
                  onClick={onMoreVersions}
                >
                  Load more versions
                </button>
              )}
              {preview && (
                <div className="agent-version-detail">
                  <div className="agent-heading-row">
                    <h3>Version {preview.number}</h3>
                    <button type="button" onClick={() => onPreview(null)}>
                      Close
                    </button>
                  </div>
                  <dl>
                    <dt>Name</dt>
                    <dd>{preview.configuration.name}</dd>
                    <dt>Description</dt>
                    <dd>{preview.configuration.description || "None"}</dd>
                    <dt>Greeting</dt>
                    <dd>{preview.configuration.greeting}</dd>
                    <dt>Instructions</dt>
                    <dd>{preview.configuration.instructions}</dd>
                    <dt>Personality</dt>
                    <dd>{preview.configuration.personality || "None"}</dd>
                    <dt>Languages</dt>
                    <dd>{preview.configuration.languages.join(", ")}</dd>
                  </dl>
                </div>
              )}
            </>
          )}
          {section === "settings" && (
            <>
              <div className="agent-section-heading">
                <h3>Advanced Settings</h3>
                <p>Technical identifiers, revision tracking, and archiving.</p>
              </div>
              <dl className="agent-details">
                <div>
                  <dt>AI Employee ID</dt>
                  <dd className="agent-id">{agent.id}</dd>
                </div>
                <div>
                  <dt>Revision number</dt>
                  <dd>{agent.revision}</dd>
                </div>
                <div>
                  <dt>Lifecycle status</dt>
                  <dd>{agent.status}</dd>
                </div>
                <div>
                  <dt>Workspace permissions</dt>
                  <dd>{editable ? "Manage AI employee" : "Read only"}</dd>
                </div>
              </dl>
              {editable && (
                <div className="agent-integration-note">
                  <strong>Archive this AI employee</strong>
                  <p>
                    Keep the configuration and version history while preventing
                    further edits.
                  </p>
                  <button
                    type="button"
                    className="agent-danger"
                    disabled={disabled || dirty}
                    onClick={onArchive}
                  >
                    Archive AI employee
                  </button>
                </div>
              )}
            </>
          )}
        </section>
      </div>
    </div>
  );
}
