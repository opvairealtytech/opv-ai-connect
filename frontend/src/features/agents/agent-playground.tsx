"use client";

import { useEffect, useState } from "react";
import {
  agentApi,
  agentError,
  type Agent,
  type AIConversation,
} from "./agent-api";

function isRuntimeUnavailable(err: unknown): boolean {
  return (
    typeof err === "object" &&
    err !== null &&
    "status" in err &&
    (err as { status?: unknown }).status === 503
  );
}

export function AgentPlayground({
  token,
  org,
  agent,
  disabled,
}: {
  token: string;
  org: string;
  agent: Agent;
  disabled?: boolean;
}) {
  const [conversations, setConversations] = useState<AIConversation[]>([]);
  const [active, setActive] = useState<AIConversation | null>(null);
  const [configTarget, setConfigTarget] = useState<"draft" | "published">("draft");
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [runtimeUnavailable, setRuntimeUnavailable] = useState(false);
  const [showDiagnostics, setShowDiagnostics] = useState(false);

  useEffect(() => {
    let cancelled = false;
    agentApi
      .listConversations(token, org, agent.id, "playground")
      .then((res) => {
        if (cancelled) return;
        setError(null);
        setRuntimeUnavailable(false);
        setConversations(res.items);
        setActive(res.items[0] ?? null);
      })
      .catch((err) => {
        if (cancelled) return;
        if (isRuntimeUnavailable(err)) {
          setError(null);
          setRuntimeUnavailable(true);
        } else {
          setRuntimeUnavailable(false);
          setError(agentError(err));
        }
      });
    return () => {
      cancelled = true;
    };
  }, [token, org, agent.id]);

  async function startNew() {
    setBusy(true);
    setError(null);
    setRuntimeUnavailable(false);
    try {
      const created = await agentApi.startConversation(token, org, agent.id, {
        mode: "playground",
        config_target: configTarget,
      });
      setConversations((prev) => [created, ...prev]);
      setActive(created);
    } catch (err) {
      if (isRuntimeUnavailable(err)) {
        setRuntimeUnavailable(true);
      } else {
        setError(agentError(err));
      }
    } finally {
      setBusy(false);
    }
  }

  async function send() {
    const trimmed = input.trim();
    if (!trimmed || !active || busy) return;
    setBusy(true);
    setError(null);
    try {
      const updated = await agentApi.sendConversationMessage(
        token,
        org,
        active.id,
        trimmed,
      );
      setActive(updated);
      setConversations((prev) =>
        prev.map((c) => (c.id === updated.id ? updated : c)),
      );
      setInput("");
    } catch (err) {
      if (isRuntimeUnavailable(err)) {
        setRuntimeUnavailable(true);
      } else {
        setError(agentError(err));
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="agent-playground">
      <div className="agent-section-heading">
        <h3>Test &amp; Preview</h3>
        <p>
          Simulate a real conversation against your draft or published AI
          employee. Tool actions stay in preview mode and never modify live
          customer data.
        </p>
      </div>

      {runtimeUnavailable && (
        <div className="agent-integration-note" role="status">
          <strong>AI runtime not connected</strong>
          <p>
            Enable <code>AI_RUNTIME_ENABLED=true</code> with a configured
            provider in the backend environment to run live test conversations.
          </p>
        </div>
      )}

      {error && (
        <p className="agent-inline-error" role="alert">
          {error}
        </p>
      )}

      <div className="agent-playground-controls" style={{ display: "flex", gap: "0.75rem", alignItems: "center", flexWrap: "wrap", marginBottom: "1rem" }}>
        <label style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
          <span>Configuration:</span>
          <select
            aria-label="Test configuration target"
            value={configTarget}
            disabled={busy || disabled}
            onChange={(e) =>
              setConfigTarget(e.target.value as "draft" | "published")
            }
          >
            <option value="draft">Current Draft</option>
            <option value="published" disabled={!agent.published_version_id}>
              Published Version {!agent.published_version_id ? "(Not published)" : ""}
            </option>
          </select>
        </label>
        <button
          type="button"
          className="agent-primary"
          disabled={busy || disabled || agent.status === "archived"}
          onClick={startNew}
        >
          {busy ? "Working..." : "Start New Test"}
        </button>
        {conversations.length > 0 && (
          <select
            aria-label="Select test conversation"
            value={active?.id ?? ""}
            onChange={(e) => {
              const found = conversations.find((c) => c.id === e.target.value);
              if (found) setActive(found);
            }}
          >
            {conversations.map((c) => (
              <option key={c.id} value={c.id}>
                {c.config_target} • {c.messages.length} msgs
              </option>
            ))}
          </select>
        )}
        <label style={{ marginLeft: "auto", display: "flex", gap: "0.4rem", alignItems: "center" }}>
          <input
            type="checkbox"
            checked={showDiagnostics}
            onChange={(e) => setShowDiagnostics(e.target.checked)}
          />
          <span>Show diagnostics</span>
        </label>
      </div>

      {!active ? (
        <div className="agent-integration-note">
          <strong>No active test conversation</strong>
          <p>Click Start New Test to begin chatting with {agent.draft.name}.</p>
        </div>
      ) : (
        <div className="agent-playground-thread">
          <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem", marginBottom: "1rem" }}>
            {active.messages.map((msg, idx) => (
              <div
                key={`${msg.created_at}-${idx}`}
                className={`agent-chat-bubble agent-chat-${msg.role}`}
                style={{
                  padding: "0.75rem 1rem",
                  borderRadius: "0.5rem",
                  border: "1px solid var(--border-subtle, #e2e8f0)",
                  alignSelf: msg.role === "user" ? "flex-end" : "flex-start",
                  maxWidth: "85%",
                }}
              >
                <div style={{ fontSize: "0.75rem", opacity: 0.7, marginBottom: "0.25rem" }}>
                  {msg.role === "user" ? "Test Customer" : active.agent_name}
                </div>
                <div style={{ whiteSpace: "pre-wrap" }}>{msg.content}</div>
                {msg.citations.length > 0 && (
                  <div style={{ marginTop: "0.5rem", fontSize: "0.8rem" }}>
                    <strong>Sources:</strong>{" "}
                    {msg.citations
                      .map((c) =>
                        c.page_number
                          ? `${c.source_title} (p.${c.page_number})`
                          : c.source_title,
                      )
                      .join(", ")}
                  </div>
                )}
                {msg.proposed_actions.length > 0 && (
                  <div style={{ marginTop: "0.5rem", fontSize: "0.8rem" }}>
                    <strong>Proposed actions (preview only):</strong>
                    <ul>
                      {msg.proposed_actions.map((act, aIdx) => (
                        <li key={`${act.action}-${aIdx}`}>
                          {act.summary} — <code>{JSON.stringify(act.arguments)}</code>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            ))}
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              void send();
            }}
            style={{ display: "flex", gap: "0.5rem", marginBottom: "1rem" }}
          >
            <input
              type="text"
              aria-label="Test message"
              placeholder="Type a customer message to test..."
              value={input}
              disabled={busy || disabled}
              onChange={(e) => setInput(e.target.value)}
              style={{ flex: 1 }}
            />
            <button
              type="submit"
              className="agent-primary"
              disabled={busy || disabled || !input.trim()}
            >
              Send
            </button>
          </form>

          {active.outcome.conversation_summary && (
            <div className="agent-integration-note" style={{ marginBottom: "0.75rem" }}>
              <strong>Structured Outcome</strong>
              <p>
                Summary: {active.outcome.conversation_summary} • Interest:{" "}
                {active.outcome.interest_classification} • Resolution:{" "}
                {active.outcome.resolution_status} • Next action:{" "}
                {active.outcome.proposed_next_action}
              </p>
            </div>
          )}

          {showDiagnostics && (
            <div className="agent-integration-note">
              <strong>Diagnostics</strong>
              <p>
                Provider: {active.provider} ({active.model}) • Tokens:{" "}
                {active.usage.total_tokens} (in {active.usage.input_tokens}, out{" "}
                {active.usage.output_tokens})
                {active.latency_ms ? ` • Latency: ${active.latency_ms} ms` : ""}
              </p>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
