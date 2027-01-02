"use client";

import { useEffect, useState, type ChangeEvent, type FormEvent } from "react";
import { BookOpen, Globe, RefreshCw, Trash2, Upload } from "lucide-react";
import { agentApi, type Agent } from "@/features/agents/agent-api";
import type { Workspace } from "@/features/workspaces/workspace-api";
import {
  knowledgeApi,
  knowledgeError,
  type KnowledgeChunk,
  type KnowledgeSource,
} from "./knowledge-api";

type Mode = "website" | "upload" | "faq" | "manual";

function fileToBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = String(reader.result ?? "");
      const comma = result.indexOf(",");
      resolve(comma >= 0 ? result.slice(comma + 1) : result);
    };
    reader.onerror = () => reject(new Error("Could not read file."));
    reader.readAsDataURL(file);
  });
}

export function KnowledgeWorkspace({
  workspace,
  token,
}: {
  workspace: Workspace;
  token: string;
}) {
  const canWrite = workspace.role === "owner" || workspace.role === "admin";
  const [sources, setSources] = useState<KnowledgeSource[]>([]);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [selected, setSelected] = useState<KnowledgeSource | null>(null);
  const [chunks, setChunks] = useState<KnowledgeChunk[]>([]);
  const [mode, setMode] = useState<Mode>("manual");
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [websiteUrl, setWebsiteUrl] = useState("");
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    let active = true;
    Promise.all([
      knowledgeApi.listSources(token, workspace.id),
      agentApi.agents(token, workspace.id),
    ])
      .then(([srcPage, agentPage]) => {
        if (!active) return;
        setSources(srcPage.items);
        setAgents(agentPage.items);
        setError("");
      })
      .catch((err: unknown) => {
        if (!active) return;
        setError(knowledgeError(err));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [token, workspace.id]);

  async function openPreview(source: KnowledgeSource) {
    setSelected(source);
    setChunks([]);
    setError("");
    try {
      const rows = await knowledgeApi.listChunks(token, workspace.id, source.id);
      setChunks(rows);
    } catch (err) {
      setError(knowledgeError(err));
    }
  }

  async function handleCreate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canWrite || busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      let created: KnowledgeSource;
      if (mode === "website") {
        created = await knowledgeApi.createWebsite(token, workspace.id, {
          title: title.trim() || websiteUrl.trim(),
          url: websiteUrl.trim(),
          max_pages: 5,
          max_depth: 1,
        });
      } else if (mode === "upload") {
        if (!uploadFile) {
          setError("Choose a PDF, DOCX, or TXT file to upload.");
          setBusy(false);
          return;
        }
        const b64 = await fileToBase64(uploadFile);
        created = await knowledgeApi.uploadDocument(token, workspace.id, {
          title: title.trim() || uploadFile.name,
          filename: uploadFile.name,
          content_base64: b64,
        });
      } else {
        created = await knowledgeApi.createText(token, workspace.id, {
          title: title.trim(),
          source_type: mode === "faq" ? "faq" : "manual",
          content: content.trim(),
        });
      }
      setSources((prev) => [created, ...prev]);
      setTitle("");
      setContent("");
      setWebsiteUrl("");
      setUploadFile(null);
      setNotice(`Knowledge source "${created.title}" saved (${created.status}).`);
      await openPreview(created);
    } catch (err) {
      setError(knowledgeError(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleReprocess(source: KnowledgeSource) {
    if (!canWrite || busy) return;
    setBusy(true);
    setError("");
    try {
      const updated = await knowledgeApi.reprocess(
        token,
        workspace.id,
        source.id,
      );
      setSources((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));
      if (selected?.id === updated.id) {
        await openPreview(updated);
      }
      setNotice(`Reprocessed "${updated.title}" (${updated.status}).`);
    } catch (err) {
      setError(knowledgeError(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleRemove(source: KnowledgeSource) {
    if (!canWrite || busy) return;
    setBusy(true);
    setError("");
    try {
      await knowledgeApi.deleteSource(token, workspace.id, source.id);
      setSources((prev) => prev.filter((s) => s.id !== source.id));
      if (selected?.id === source.id) {
        setSelected(null);
        setChunks([]);
      }
      setNotice(`Removed "${source.title}".`);
    } catch (err) {
      setError(knowledgeError(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleToggleAgent(source: KnowledgeSource, agentId: string) {
    if (!canWrite || busy) return;
    const next = source.assigned_agent_ids.includes(agentId)
      ? source.assigned_agent_ids.filter((id) => id !== agentId)
      : [...source.assigned_agent_ids, agentId];
    setBusy(true);
    setError("");
    try {
      const updated = await knowledgeApi.assignAgents(
        token,
        workspace.id,
        source.id,
        next,
      );
      setSources((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));
      if (selected?.id === updated.id) {
        setSelected(updated);
      }
    } catch (err) {
      setError(knowledgeError(err));
    } finally {
      setBusy(false);
    }
  }

  function handleFileChange(e: ChangeEvent<HTMLInputElement>) {
    setUploadFile(e.target.files?.[0] ?? null);
  }

  return (
    <section className="agent-workspace" aria-label="Shared Knowledge Base">
      <header className="agent-heading">
        <h1>Knowledge Base</h1>
        <p>
          Add business information once and share it across multiple AI
          employees in {workspace.name}.
        </p>
      </header>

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

      {canWrite && (
        <div className="agent-panel">
          <div className="agent-chip-grid" role="group" aria-label="Source type">
            <button
              type="button"
              className={`agent-chip${mode === "manual" ? " is-selected" : ""}`}
              onClick={() => setMode("manual")}
            >
              <BookOpen size={14} style={{ display: "inline", marginRight: 6 }} />
              Add business information
            </button>
            <button
              type="button"
              className={`agent-chip${mode === "faq" ? " is-selected" : ""}`}
              onClick={() => setMode("faq")}
            >
              Add FAQ
            </button>
            <button
              type="button"
              className={`agent-chip${mode === "website" ? " is-selected" : ""}`}
              onClick={() => setMode("website")}
            >
              <Globe size={14} style={{ display: "inline", marginRight: 6 }} />
              Add website
            </button>
            <button
              type="button"
              className={`agent-chip${mode === "upload" ? " is-selected" : ""}`}
              onClick={() => setMode("upload")}
            >
              <Upload size={14} style={{ display: "inline", marginRight: 6 }} />
              Upload document
            </button>
          </div>

          <form
            className="agent-form-fields"
            onSubmit={(e) => void handleCreate(e)}
          >
            <label htmlFor="kb-title">Source title</label>
            <input
              id="kb-title"
              maxLength={160}
              required={mode !== "upload"}
              disabled={busy}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder={
                mode === "website"
                  ? "e.g. Company Website"
                  : mode === "faq"
                    ? "e.g. Pricing & Warranty FAQs"
                    : "e.g. Services Overview"
              }
            />

            {mode === "website" && (
              <>
                <label htmlFor="kb-url">Company website URL</label>
                <input
                  id="kb-url"
                  type="url"
                  required
                  disabled={busy}
                  value={websiteUrl}
                  onChange={(e) => setWebsiteUrl(e.target.value)}
                  placeholder="https://example.com"
                />
                <span className="agent-field-hint">
                  Imports up to 5 public same-domain pages. Private or internal
                  network addresses are blocked.
                </span>
              </>
            )}

            {mode === "upload" && (
              <>
                <label htmlFor="kb-file">Document (.pdf, .docx, .txt, max 5 MB)</label>
                <input
                  id="kb-file"
                  type="file"
                  accept=".pdf,.docx,.txt"
                  disabled={busy}
                  onChange={handleFileChange}
                />
              </>
            )}

            {(mode === "manual" || mode === "faq") && (
              <>
                <label htmlFor="kb-content">
                  {mode === "faq" ? "Questions and answers" : "Business details"}
                </label>
                <textarea
                  id="kb-content"
                  rows={5}
                  required
                  disabled={busy}
                  value={content}
                  onChange={(e) => setContent(e.target.value)}
                  placeholder="Paste or write verified information for your AI employees."
                />
              </>
            )}

            <button type="submit" className="agent-primary" disabled={busy}>
              {busy ? "Processing…" : "Save knowledge source"}
            </button>
          </form>
        </div>
      )}

      <div className="agent-studio-layout">
        <div className="agent-panel">
          <h2>Workspace knowledge sources ({sources.length})</h2>
          {loading ? (
            <p role="status">Loading knowledge sources…</p>
          ) : sources.length === 0 ? (
            <p className="agent-caption">
              No knowledge sources added yet. Add a website, document, FAQ, or
              business note above.
            </p>
          ) : (
            <ul className="agent-list">
              {sources.map((src) => (
                <li
                  key={src.id}
                  style={{
                    display: "grid",
                    gap: "0.5rem",
                    padding: "0.85rem",
                    border: "1px solid #e4e7ec",
                    borderRadius: "10px",
                  }}
                >
                  <div className="agent-heading-row">
                    <strong>{src.title}</strong>
                    <span
                      className="agent-status"
                      data-status={src.status === "ready" ? "published" : "draft"}
                    >
                      {src.status}
                    </span>
                  </div>
                  <span className="agent-caption">
                    Type: {src.source_type} · {src.page_count} page(s) ·{" "}
                    {src.chunk_count} chunk(s)
                    {src.source_url ? ` · ${src.source_url}` : ""}
                  </span>
                  {src.error_detail && (
                    <span className="agent-error">{src.error_detail}</span>
                  )}
                  <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void openPreview(src)}
                    >
                      Preview content
                    </button>
                    {canWrite && (
                      <>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handleReprocess(src)}
                        >
                          <RefreshCw size={13} style={{ display: "inline", marginRight: 4 }} />
                          Reprocess
                        </button>
                        <button
                          type="button"
                          className="agent-danger"
                          disabled={busy}
                          onClick={() => void handleRemove(src)}
                        >
                          <Trash2 size={13} style={{ display: "inline", marginRight: 4 }} />
                          Remove
                        </button>
                      </>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="agent-panel">
          {!selected ? (
            <p className="agent-caption">
              Select a knowledge source to preview extracted content and assign
              AI employees.
            </p>
          ) : (
            <div style={{ display: "grid", gap: "1rem" }}>
              <div>
                <h3>{selected.title}</h3>
                <p className="agent-caption">
                  Status: {selected.status} · Retrieval mode: Lexical (no fake
                  embeddings)
                </p>
              </div>

              <div>
                <h4>Assigned AI employees</h4>
                {agents.length === 0 ? (
                  <p className="agent-caption">No AI employees created yet.</p>
                ) : (
                  <div className="agent-chip-grid">
                    {agents.map((ag) => {
                      const assigned = selected.assigned_agent_ids.includes(ag.id);
                      return (
                        <button
                          key={ag.id}
                          type="button"
                          aria-pressed={assigned}
                          className={`agent-chip${assigned ? " is-selected" : ""}`}
                          disabled={!canWrite || busy}
                          onClick={() => void handleToggleAgent(selected, ag.id)}
                        >
                          {ag.draft.name}
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>

              <div>
                <h4>Extracted content preview ({chunks.length} chunks)</h4>
                {chunks.length === 0 ? (
                  <p className="agent-caption">No extracted chunks available.</p>
                ) : (
                  <ul className="agent-list">
                    {chunks.slice(0, 10).map((chunk) => (
                      <li
                        key={chunk.id}
                        style={{
                          padding: "0.75rem",
                          background: "#f8f9fa",
                          borderRadius: "8px",
                          fontSize: "0.85rem",
                        }}
                      >
                        <div className="agent-caption">
                          Chunk {chunk.chunk_index + 1}
                          {chunk.page_number ? ` · Page ${chunk.page_number}` : ""}
                          {chunk.source_url ? ` · ${chunk.source_url}` : ""}
                        </div>
                        <p style={{ margin: "0.35rem 0 0", whiteSpace: "pre-wrap" }}>
                          {chunk.text}
                        </p>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
