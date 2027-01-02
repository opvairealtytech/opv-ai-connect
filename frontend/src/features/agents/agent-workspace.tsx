"use client";

import { useEffect, useRef, useState } from "react";
import { Bot } from "lucide-react";
import { CallbacksWorkspace } from "@/features/callbacks/callbacks-workspace";
import { AgentStudio, type StudioSection } from "./agent-studio";
import { AgentCreationWizard } from "./agent-wizard";
import {
  agentStatus,
  agentStatusLabel,
  desiredChannelLabels,
  filterAgents,
  templateNames,
  validateStudioDraft,
  type AgentFilter,
} from "./agent-studio-model";
import {
  agentApi,
  agentError,
  type Agent,
  type AgentDraft,
  type AgentOperations,
  type AgentReadiness,
  type AgentVersion,
  type DesiredChannel,
  type Template,
  type TemplateId,
} from "./agent-api";
import {
  knowledgeApi,
  type KnowledgeSource,
} from "@/features/knowledge/knowledge-api";
import type { Workspace } from "@/features/workspaces/workspace-api";
import "./agent-workspace.css";

type RetryKey = { payload: string; key: string };
function creationKey(previous: RetryKey | null, payload: string): RetryKey {
  return previous?.payload === payload
    ? previous
    : { payload, key: crypto.randomUUID() };
}

function merge<T extends { id: string }>(current: T[], next: T[]): T[] {
  const result = new Map(current.map((item) => [item.id, item]));
  for (const item of next) result.set(item.id, item);
  return [...result.values()];
}

type AgentWorkspaceProps = {
  workspace: Workspace;
  token: string;
  parentBusy: boolean;
  onDirty: (dirty: boolean) => void;
  onBusy: (busy: boolean) => void;
};

export function AgentWorkspace(props: AgentWorkspaceProps) {
  return (
    <section className="agent-workspace" aria-label="AI employee management">
      <header className="agent-heading">
        <h1>AI Employees</h1>
        <p>Create and manage AI employees within your workspace.</p>
      </header>
      <AgentManager key={props.workspace.id} {...props} />
    </section>
  );
}

function AgentManager({
  workspace,
  token,
  parentBusy,
  onDirty,
  onBusy,
}: AgentWorkspaceProps) {
  const org = workspace.id;
  const canWrite = workspace.role === "owner" || workspace.role === "admin";
  const [agents, setAgents] = useState<Agent[]>([]);
  const [templates, setTemplates] = useState<Template[]>([]);
  const [knowledgeSources, setKnowledgeSources] = useState<KnowledgeSource[]>([]);
  const [nextOffset, setNextOffset] = useState<number | null>(null);
  const [selected, setSelected] = useState<Agent | null>(null);
  const [draft, setDraft] = useState<AgentDraft | null>(null);
  const [languages, setLanguages] = useState("");
  const [versions, setVersions] = useState<AgentVersion[]>([]);
  const [versionsOffset, setVersionsOffset] = useState<number | null>(null);
  const [preview, setPreview] = useState<AgentVersion | null>(null);
  const [readiness, setReadiness] = useState<AgentReadiness | null>(null);
  const [operations, setOperations] = useState<AgentOperations | null>(null);
  const [section, setSection] = useState<StudioSection>("overview");
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<AgentFilter>("all");
  const [creating, setCreating] = useState(false);
  const [showCallbacks, setShowCallbacks] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const retryKey = useRef<RetryKey | null>(null);
  const disabled = busy || parentBusy;
  const editable = canWrite && selected?.status === "active";
  const dirty =
    !!selected &&
    !!draft &&
    (JSON.stringify(draft) !== JSON.stringify(selected.draft) ||
      languages !== selected.draft.languages.join(", "));

  useEffect(() => {
    onDirty(dirty);
  }, [dirty, onDirty]);
  useEffect(
    () => () => {
      onDirty(false);
      onBusy(false);
    },
    [onDirty, onBusy],
  );
  useEffect(() => {
    let cancelled = false;
    Promise.all([
      agentApi.agents(token, org),
      agentApi.templates(token, org),
      knowledgeApi.listSources(token, org).catch(() => ({ items: [], next_offset: null })),
    ])
      .then(([page, available, kbPage]) => {
        if (cancelled) return;
        setAgents(page.items);
        setNextOffset(page.next_offset);
        setTemplates(available);
        setKnowledgeSources(kbPage.items);
        setLoaded(true);
      })
      .catch((e: unknown) => {
        if (!cancelled) {
          setError(agentError(e));
          setLoaded(true);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [token, org]);

  async function run(operation: () => Promise<void>) {
    if (disabled) return;
    setBusy(true);
    onBusy(true);
    setError("");
    setNotice("");
    try {
      await operation();
    } catch (e) {
      setError(agentError(e));
    } finally {
      setBusy(false);
      onBusy(false);
    }
  }

  function install(item: Agent) {
    setSelected(item);
    setDraft(item.draft);
    setLanguages(item.draft.languages.join(", "));
    setAgents((current) => merge(current, [item]));
  }

  async function loadHistory(id: string, offset = 0) {
    const page = await agentApi.versions(token, org, id, offset);
    setVersions((current) =>
      offset === 0 ? page.items : merge(current, page.items),
    );
    setVersionsOffset(page.next_offset);
  }

  function mayDiscard() {
    return !dirty || window.confirm("Discard unsaved AI employee changes?");
  }

  async function open(
    id: string,
    resetSection = true,
    targetSection: StudioSection = "overview",
  ) {
    if (!mayDiscard()) return;
    await run(async () => {
      const [item, rd, ops] = await Promise.all([
        agentApi.get(token, org, id),
        agentApi.readiness?.(token, org, id).catch(() => null) ?? Promise.resolve(null),
        agentApi.operations?.(token, org, id).catch(() => null) ?? Promise.resolve(null),
      ]);
      install(item);
      setReadiness(rd);
      setOperations(ops);
      if (resetSection) setSection(targetSection);
      setVersions([]);
      setVersionsOffset(null);
      setPreview(null);
      await loadHistory(id);
    });
  }

  async function reloadList(offset = 0) {
    await run(async () => {
      const [page, available] = await Promise.all([
        agentApi.agents(token, org, offset),
        agentApi.templates(token, org),
      ]);
      setAgents((current) =>
        offset === 0 ? page.items : merge(current, page.items),
      );
      setNextOffset(page.next_offset);
      setTemplates(available);
    });
  }

  async function createFromWizard(
    selectedTemplate: TemplateId,
    wizardDraft: AgentDraft,
  ) {
    if (!mayDiscard()) return;
    await run(async () => {
      retryKey.current = creationKey(
        retryKey.current,
        JSON.stringify([wizardDraft.name, selectedTemplate]),
      );
      const created = await agentApi.create(
        token,
        org,
        wizardDraft.name,
        selectedTemplate,
        retryKey.current.key,
      );
      const updated = await agentApi.update(token, org, created, wizardDraft);
      install(updated);
      setSection("overview");
      setCreating(false);
      setVersions([]);
      setVersionsOffset(null);
      setPreview(null);
      retryKey.current = null;
      setNotice("AI employee draft saved.");
      await loadHistory(updated.id);
    });
  }

  async function save() {
    if (!selected || !draft || !editable) return;
    const item = selected;
    const validation = validateStudioDraft(draft, languages);
    if (!validation.ok) {
      setError(validation.message);
      setSection(validation.section);
      return;
    }
    await run(async () => {
      install(await agentApi.update(token, org, item, validation.draft));
      setNotice("Draft saved.");
    });
  }

  function backToDirectory() {
    if (disabled || !mayDiscard()) return;
    setSelected(null);
    setDraft(null);
    setLanguages("");
    setPreview(null);
    setVersions([]);
    setVersionsOffset(null);
    setError("");
    setNotice("");
  }

  async function action(
    kind: "publish" | "archive" | "restore",
    versionId?: string,
  ) {
    if (!selected || !editable || dirty) return;
    const item = selected;
    if (
      kind === "archive" &&
      !window.confirm(
        "Archive this AI employee? Its history will be retained.",
      )
    )
      return;
    if (
      kind === "restore" &&
      !window.confirm(
        "Replace the saved draft with this version? Its published configuration will not change.",
      )
    )
      return;
    await run(async () => {
      install(await agentApi.action(token, org, item, kind, versionId));
      setPreview(null);
      setNotice(
        kind === "publish"
          ? "Configuration published."
          : kind === "archive"
            ? "AI employee archived."
            : "Version restored to draft. Publish to update the published configuration.",
      );
      await loadHistory(item.id);
    });
  }

  function change(
    field: Exclude<
      keyof AgentDraft,
      | "template"
      | "languages"
      | "desired_channels"
      | "knowledge_source_ids"
      | "callback_config"
      | "workflow_config"
    >,
    value: string,
  ) {
    setDraft((current) =>
      current ? { ...current, [field]: value } : current,
    );
  }

  function toggleDesiredChannel(ch: DesiredChannel) {
    setDraft((current) => {
      if (!current) return current;
      const existing = current.desired_channels ?? [];
      const next = existing.includes(ch)
        ? existing.filter((item) => item !== ch)
        : [...existing, ch];
      return { ...current, desired_channels: next };
    });
  }

  function toggleKnowledgeSource(sourceId: string) {
    setDraft((current) => {
      if (!current) return current;
      const existing = current.knowledge_source_ids ?? [];
      const next = existing.includes(sourceId)
        ? existing.filter((item) => item !== sourceId)
        : [...existing, sourceId];
      return { ...current, knowledge_source_ids: next };
    });
  }

  const visible = filterAgents(agents, query, filter);

  return (
    <>
      {error && (
        <p role="alert" className="agent-error">
          {error}
        </p>
      )}
      {notice && (
        <p role="status" className="agent-notice">
          {notice}
        </p>
      )}
      {!loaded ? (
        <p role="status">Loading AI employees…</p>
      ) : showCallbacks ? (
        <div>
          <button
            type="button"
            className="agent-back"
            disabled={disabled}
            onClick={() => setShowCallbacks(false)}
          >
            <span aria-hidden="true">←</span> Back to AI employees
          </button>
          <CallbacksWorkspace workspace={workspace} token={token} />
        </div>
      ) : selected && draft ? (
        <AgentStudio
          token={token}
          org={org}
          agent={selected}
          draft={draft}
          languages={languages}
          section={section}
          onSection={setSection}
          disabled={disabled}
          editable={editable}
          canWrite={canWrite}
          dirty={dirty}
          versions={versions}
          versionsOffset={versionsOffset}
          preview={preview}
          readiness={readiness}
          operations={operations}
          onOpenCallbackOperations={() => setShowCallbacks(true)}
          onPreview={setPreview}
          onChange={change}
          onLanguages={setLanguages}
          onToggleChannel={toggleDesiredChannel}
          knowledgeSources={knowledgeSources}
          onToggleKnowledge={toggleKnowledgeSource}
          onBack={backToDirectory}
          onReload={() => void open(selected.id, false)}
          onSave={() => void save()}
          onPublish={() => void action("publish")}
          onArchive={() => void action("archive")}
          onRestore={(id) => void action("restore", id)}
          onMoreVersions={() => {
            if (versionsOffset !== null) {
              void run(() => loadHistory(selected.id, versionsOffset));
            }
          }}
        />
      ) : creating && canWrite ? (
        <AgentCreationWizard
          templates={templates}
          knowledgeSources={knowledgeSources}
          disabled={disabled}
          onCancel={() => setCreating(false)}
          onCreateDraft={createFromWizard}
        />
      ) : (
        <div className="agent-directory">
          <div className="agent-heading-row agent-directory-heading">
            <div>
              <h2>Your AI employees</h2>
              <p>Manage the AI employees in {workspace.name}.</p>
            </div>
            {canWrite && (
              <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() => {
                    setError("");
                    setNotice("");
                    setShowCallbacks(true);
                  }}
                >
                  Callback Operations
                </button>
                <button
                  type="button"
                  className="agent-primary"
                  disabled={disabled}
                  onClick={() => {
                    setError("");
                    setNotice("");
                    setCreating(true);
                  }}
                >
                  + Create AI employee
                </button>
              </div>
            )}
          </div>

          <div className="agent-panel agent-directory-toolbar">
            <div>
              <label htmlFor="agent-search">Search AI employees</label>
              <input
                id="agent-search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Search name or role"
              />
            </div>
            <div>
              <label htmlFor="agent-filter">Status</label>
              <select
                id="agent-filter"
                value={filter}
                onChange={(event) => {
                  const value = event.target.value;
                  if (
                    value === "all" ||
                    value === "draft" ||
                    value === "published" ||
                    value === "archived"
                  )
                    setFilter(value);
                }}
              >
                <option value="all">All statuses</option>
                <option value="draft">Draft</option>
                <option value="published">Published</option>
                <option value="archived">Archived</option>
              </select>
            </div>
            <button
              type="button"
              disabled={disabled}
              onClick={() => void reloadList()}
            >
              Refresh list
            </button>
          </div>
          <p className="agent-caption">
            {visible.length} of {agents.length} loaded{" "}
            {agents.length === 1 ? "AI employee" : "AI employees"}
            {nextOffset !== null
              ? " · Load more to search additional AI employees"
              : ""}
          </p>
          {!agents.length && !error ? (
            <div className="agent-panel agent-empty">
              <Bot size={32} aria-hidden="true" />
              <h3>No AI employees yet.</h3>
              <p>
                {canWrite
                  ? "Create your first AI employee using the guided wizard."
                  : "Ask a workspace administrator to create an AI employee."}
              </p>
            </div>
          ) : !visible.length && agents.length > 0 ? (
            <div className="agent-panel agent-empty">
              <h3>No matching AI employees</h3>
              <button
                type="button"
                onClick={() => {
                  setQuery("");
                  setFilter("all");
                }}
              >
                Clear filters
              </button>
            </div>
          ) : (
            <ul className="agent-directory-grid">
              {visible.map((item) => {
                const desired = item.draft.desired_channels ?? [];
                return (
                  <li key={item.id} className="agent-directory-card">
                    <div className="agent-card-top">
                      <span className="agent-avatar">
                        <Bot size={25} aria-hidden="true" />
                      </span>
                      <span
                        className="agent-status"
                        data-status={agentStatus(item)}
                      >
                        {agentStatusLabel(item)}
                      </span>
                    </div>
                    <strong className="agent-card-name">
                      {item.draft.name}
                    </strong>
                    <span className="agent-caption">
                      Role: {templateNames[item.draft.template]}
                    </span>
                    {item.draft.description && (
                      <span className="agent-card-description">
                        {item.draft.description}
                      </span>
                    )}
                    <div className="agent-card-meta">
                      <span>
                        Connected channels: None connected
                        {desired.length > 0
                          ? ` (Planned: ${desired.map((c) => desiredChannelLabels[c]).join(", ")})`
                          : ""}
                      </span>
                      <span>Voice: Not configured</span>
                      <span>Languages: {item.draft.languages.join(", ")}</span>
                    </div>
                    <div className="agent-card-actions">
                      <button
                        type="button"
                        disabled={disabled}
                        onClick={() => void open(item.id, true, "overview")}
                      >
                        Edit
                      </button>
                      {item.draft.template === "instant_callback" && (
                        <button
                          type="button"
                          disabled={disabled}
                          onClick={() => setShowCallbacks(true)}
                        >
                          Operations
                        </button>
                      )}
                      <button
                        type="button"
                        className="agent-primary"
                        disabled={disabled}
                        onClick={() => void open(item.id, true, "settings")}
                      >
                        Manage
                      </button>
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
          {nextOffset !== null && (
            <button
              type="button"
              disabled={disabled}
              onClick={() => void reloadList(nextOffset)}
            >
              Load more AI employees
            </button>
          )}
        </div>
      )}
    </>
  );
}
