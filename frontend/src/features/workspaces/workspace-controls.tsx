"use client";

import { useState, type FormEvent } from "react";
import { Network } from "lucide-react";
import type { WorkspaceManager } from "./use-workspaces";
import "./workspace-controls.css";

type SwitcherProps = {
  manager: WorkspaceManager;
  tokenAvailable: boolean;
  disabled: boolean;
  onSelect: (id: string) => void;
  onManage: () => void;
};

export function WorkspaceSwitcher({
  manager, tokenAvailable, disabled, onSelect, onManage,
}: SwitcherProps) {
  return (
    <div className="global-workspace-switcher">
      <label htmlFor="global-workspace-select">Current workspace</label>
      <div className="global-workspace-select-row">
        <span aria-hidden="true"><Network size={17} /></span>
        <select
          id="global-workspace-select"
          value={manager.workspace?.id ?? ""}
          disabled={disabled || manager.busy || !manager.items.length}
          onChange={(event) => onSelect(event.target.value)}
        >
          {!manager.items.length && (
            <option value="">{!tokenAvailable ? "No session" : manager.loaded ? "No workspace" : "Loading…"}</option>
          )}
          {manager.items.map((item) => (
            <option key={item.id} value={item.id}>{item.name}</option>
          ))}
        </select>
      </div>
      <div className="global-workspace-meta">
        {manager.workspace && <span>{manager.workspace.role}</span>}
        <button type="button" disabled={disabled || manager.busy} onClick={onManage}>
          Manage workspaces
        </button>
      </div>
    </div>
  );
}

type PageProps = {
  manager: WorkspaceManager;
  tokenAvailable: boolean;
  disabled: boolean;
  onSelect: (id: string) => void;
  onCreated: () => void;
};

export function WorkspacesPage({
  manager, tokenAvailable, disabled, onSelect, onCreated,
}: PageProps) {
  const [name, setName] = useState("");
  const busy = disabled || manager.busy;

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !name.trim()) return;
    if (await manager.create(name)) {
      setName("");
      onCreated();
    }
  }

  return (
    <section className="global-workspaces-page" aria-label="Workspace management">
      <header>
        <h1>{manager.loaded && !manager.initialFailed && !manager.items.length ? "Create your workspace" : "Workspaces"}</h1>
        <p>A workspace holds your company’s agents and connected services. Choose the workspace you want to manage.</p>
      </header>
      {!tokenAvailable ? (
        <p role="alert" className="global-workspace-error">Your session is unavailable. Sign in again to access workspaces.</p>
      ) : !manager.loaded ? (
        <p role="status">Loading workspaces…</p>
      ) : (
        <>
          {manager.error && <p role="alert" className="global-workspace-error">{manager.error}</p>}
          {manager.initialFailed ? (
            <button type="button" className="workspace-button workspace-button--primary"
              disabled={busy} onClick={() => void manager.load()}>
              Retry workspace lookup
            </button>
          ) : (
            <>
              {!!manager.items.length && (
                <div className="global-workspaces-panel">
                  <div className="global-workspaces-heading">
                    <h2>Your workspaces</h2>
                    <button type="button" className="workspace-button" disabled={busy}
                      onClick={() => void manager.load()}>Refresh list</button>
                  </div>
                  <ul className="global-workspaces-list">
                    {manager.items.map((item) => (
                      <li key={item.id}>
                        <span className="global-workspace-icon" aria-hidden="true"><Network size={20} /></span>
                        <div>
                          <strong>{item.name}</strong>
                          <span>{item.role}</span>
                        </div>
                        {manager.workspace?.id === item.id ? (
                          <span className="global-workspace-active">Current workspace</span>
                        ) : (
                          <button type="button" className="workspace-button" disabled={busy} onClick={() => onSelect(item.id)}>
                            Switch to {item.name}
                          </button>
                        )}
                      </li>
                    ))}
                  </ul>
                  {manager.nextOffset !== null && (
                    <button type="button" className="workspace-button" disabled={busy}
                      onClick={() => {
                        if (manager.nextOffset !== null) void manager.load(manager.nextOffset);
                      }}>Load more workspaces</button>
                  )}
                </div>
              )}
              <form className="global-workspaces-panel" onSubmit={(event) => void create(event)}>
                <h2>{manager.items.length ? "Create another workspace" : "Company details"}</h2>
                <label htmlFor="global-new-workspace-name">Workspace name</label>
                <input id="global-new-workspace-name" value={name} onChange={(event) => setName(event.target.value)}
                  required maxLength={120} disabled={busy} placeholder="Your company name" />
                <button className="workspace-button workspace-button--primary" disabled={busy || !name.trim()}>
                  {manager.busy ? "Please wait…" : "Create workspace"}
                </button>
              </form>
            </>
          )}
        </>
      )}
    </section>
  );
}
