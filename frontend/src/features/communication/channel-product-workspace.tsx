"use client";

import { useEffect, useState, type FormEvent } from "react";
import { Mail, MessageCircle, PhoneCall, Smartphone, Trash2 } from "lucide-react";
import type { Workspace } from "@/features/workspaces/workspace-api";
import {
  communicationApi,
  communicationError,
  type ChannelConnection,
  type ChannelOwnership,
  type ChannelProductType,
} from "./communication-api";

type ProductMeta = {
  title: string;
  subtitle: string;
  identifierLabel: string;
  identifierPlaceholder: string;
  addButtonLabel: string;
  capabilities: { name: string; status: string }[];
  icon: typeof MessageCircle;
};

const productMeta: Record<ChannelProductType, ProductMeta> = {
  whatsapp: {
    title: "WhatsApp Business",
    subtitle:
      "Connect WhatsApp numbers, manage approved templates, and handle customer conversations independently.",
    identifierLabel: "WhatsApp Business number (E.164)",
    identifierPlaceholder: "+919876543210",
    addButtonLabel: "Add WhatsApp number",
    icon: MessageCircle,
    capabilities: [
      { name: "Business account & number registry", status: "Available (pending verification)" },
      { name: "Approved message templates", status: "Not connected yet" },
      { name: "Individual & broadcast messaging", status: "Not connected yet" },
      { name: "Incoming conversations & delivery status", status: "Not connected yet" },
      { name: "Human & optional AI responses", status: "Not connected yet" },
    ],
  },
  sms: {
    title: "SMS Communications",
    subtitle:
      "Manage SMS sender IDs for OTP, transactional alerts, promotional campaigns, and Developer API delivery.",
    identifierLabel: "Sender ID (e.g. OPVCON) or number",
    identifierPlaceholder: "OPVCON",
    addButtonLabel: "Add SMS sender ID",
    icon: Smartphone,
    capabilities: [
      { name: "Sender ID registry", status: "Available (pending verification)" },
      { name: "OTP, transactional & promotional SMS", status: "Not connected yet (auth OTP remains isolated)" },
      { name: "Approved templates & bulk campaigns", status: "Not connected yet" },
      { name: "Delivery status & Developer API", status: "Not connected yet" },
    ],
  },
  email: {
    title: "Email Communications",
    subtitle:
      "Configure sending domains and sender identities for transactional email, templates, and campaigns.",
    identifierLabel: "Sending domain or sender address",
    identifierPlaceholder: "mail.yourcompany.com",
    addButtonLabel: "Add sending domain",
    icon: Mail,
    capabilities: [
      { name: "Sending domain & identity registry", status: "Available (pending verification)" },
      { name: "Transactional emails & templates", status: "Not connected yet (auth email remains isolated)" },
      { name: "Email campaigns & individual emails", status: "Not connected yet" },
      { name: "Delivery, bounce & complaint events", status: "Not connected yet" },
    ],
  },
  telephony: {
    title: "Cloud Telephony",
    subtitle:
      "Manage business phone numbers, call routing, IVR, human calling, and optional AI calling.",
    identifierLabel: "Business phone number (E.164)",
    identifierPlaceholder: "+918040001234",
    addButtonLabel: "Add business number",
    icon: PhoneCall,
    capabilities: [
      { name: "Business phone number registry", status: "Available (pending verification)" },
      { name: "Incoming & outgoing human-operated calls", status: "Not connected yet" },
      { name: "Call forwarding & IVR", status: "Not connected yet" },
      { name: "Optional AI-operated calling & call history", status: "Not connected yet" },
    ],
  },
};

export function ChannelProductWorkspace({
  product,
  workspace,
  token,
}: {
  product: ChannelProductType;
  workspace: Workspace;
  token: string;
}) {
  const meta = productMeta[product];
  const Icon = meta.icon;
  const canWrite = workspace.role === "owner" || workspace.role === "admin";
  const [items, setItems] = useState<ChannelConnection[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [displayName, setDisplayName] = useState("");
  const [identifier, setIdentifier] = useState("");
  const [ownership, setOwnership] = useState<ChannelOwnership>("customer_owned");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    let active = true;
    communicationApi
      .listChannels(token, workspace.id, product)
      .then((res) => {
        if (!active) return;
        setItems(res.items);
        setError("");
      })
      .catch((err: unknown) => {
        if (!active) return;
        setError(communicationError(err));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [token, workspace.id, product]);

  async function handleCreate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canWrite || busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const created = await communicationApi.createChannel(token, workspace.id, {
        channel_type: product,
        display_name: displayName.trim(),
        identifier: identifier.trim(),
        ownership,
        capabilities: [product],
      });
      setItems((prev) => [created, ...prev]);
      setDisplayName("");
      setIdentifier("");
      setNotice(
        `Saved "${created.display_name}" (${created.status}). Live provider verification is required before sending.`,
      );
    } catch (err) {
      setError(communicationError(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleDelete(id: string) {
    if (!canWrite || busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await communicationApi.deleteChannel(token, workspace.id, id);
      setItems((prev) => prev.filter((item) => item.id !== id));
      setNotice("Channel identity removed.");
    } catch (err) {
      setError(communicationError(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="agent-workspace" aria-label={meta.title}>
      <header className="agent-heading">
        <div style={{ display: "flex", alignItems: "center", gap: "0.75rem" }}>
          <span className="agent-avatar">
            <Icon size={22} aria-hidden="true" />
          </span>
          <div>
            <h1>{meta.title}</h1>
            <p>{meta.subtitle}</p>
          </div>
        </div>
      </header>

      <div className="agent-integration-note">
        <strong>Provider status: Not connected for live customer traffic</strong>
        <p>
          You can register workspace identities below without creating an AI
          employee. Live sending and receiving require provider verification and
          remain disabled. Platform authentication OTPs remain isolated.
        </p>
      </div>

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

      <div className="agent-studio-layout">
        <div className="agent-panel">
          <h2>Configured identities ({items.length})</h2>
          {loading ? (
            <p role="status">Loading identities…</p>
          ) : items.length === 0 ? (
            <p className="agent-caption">
              No {meta.title} identities registered in {workspace.name} yet.
            </p>
          ) : (
            <ul className="agent-list">
              {items.map((item) => (
                <li
                  key={item.id}
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: "0.75rem",
                    padding: "0.8rem",
                    border: "1px solid #e4e7ec",
                    borderRadius: "10px",
                  }}
                >
                  <div>
                    <strong>{item.display_name}</strong>
                    <div className="agent-caption">
                      {item.identifier} · {item.ownership} ·{" "}
                      <span className="agent-status" data-status="draft">
                        {item.status}
                      </span>
                    </div>
                  </div>
                  {canWrite && (
                    <button
                      type="button"
                      className="agent-danger"
                      disabled={busy}
                      onClick={() => void handleDelete(item.id)}
                    >
                      <Trash2 size={14} style={{ display: "inline", marginRight: 4 }} />
                      Remove
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}

          {canWrite && (
            <form
              className="agent-form-fields"
              onSubmit={(e) => void handleCreate(e)}
              style={{ marginTop: "1rem", paddingTop: "1rem", borderTop: "1px solid #edf0ee" }}
            >
              <h3>{meta.addButtonLabel}</h3>
              <label htmlFor="ch-display-name">Label</label>
              <input
                id="ch-display-name"
                required
                maxLength={120}
                disabled={busy}
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                placeholder="e.g. Support Desk"
              />
              <label htmlFor="ch-identifier">{meta.identifierLabel}</label>
              <input
                id="ch-identifier"
                required
                maxLength={160}
                disabled={busy}
                value={identifier}
                onChange={(e) => setIdentifier(e.target.value)}
                placeholder={meta.identifierPlaceholder}
              />
              <label htmlFor="ch-ownership">Ownership</label>
              <select
                id="ch-ownership"
                disabled={busy}
                value={ownership}
                onChange={(e) =>
                  setOwnership(e.target.value as ChannelOwnership)
                }
              >
                <option value="customer_owned">Customer-owned account</option>
                <option value="platform_managed">Platform-managed account</option>
              </select>
              <button type="submit" className="agent-primary" disabled={busy}>
                {meta.addButtonLabel}
              </button>
            </form>
          )}
        </div>

        <div className="agent-panel">
          <h2>Product capabilities</h2>
          <ul className="agent-list">
            {meta.capabilities.map((cap) => (
              <li
                key={cap.name}
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  gap: "0.75rem",
                  padding: "0.65rem 0",
                  borderBottom: "1px solid #edf0ee",
                }}
              >
                <strong>{cap.name}</strong>
                <span className="agent-caption">{cap.status}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  );
}
