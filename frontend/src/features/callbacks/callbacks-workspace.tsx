"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import type { Workspace } from "@/features/workspaces/workspace-api";
import {
  callbacksApi,
  callbacksError,
  type CallbackDashboardResponse,
  type CallbackTask,
} from "./callbacks-api";
import type { LeadSourceType } from "@/features/agents/agent-api";

export function CallbacksWorkspace({
  workspace,
  token,
}: {
  workspace: Workspace;
  token: string;
}) {
  const canWrite = workspace.role === "owner" || workspace.role === "admin";
  const [data, setData] = useState<CallbackDashboardResponse | null>(null);
  const [selected, setSelected] = useState<CallbackTask | null>(null);
  const [sourceFilter, setSourceFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // Test enquiry ingestion form
  const [showIngest, setShowIngest] = useState(false);
  const [enqSource, setEnqSource] = useState<LeadSourceType>("website_form");
  const [enqName, setEnqName] = useState("");
  const [enqEmail, setEnqEmail] = useState("");
  const [enqPhone, setEnqPhone] = useState("");
  const [enqNotes, setEnqNotes] = useState("");

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const res = await callbacksApi.dashboard(token, workspace.id, {
        source: sourceFilter || undefined,
        lifecycle_status: statusFilter || undefined,
        q: q.trim() || undefined,
      });
      setData(res);
      setError("");
    } catch (err) {
      setError(callbacksError(err));
    } finally {
      setBusy(false);
    }
  }, [token, workspace.id, sourceFilter, statusFilter, q]);

  useEffect(() => {
    let active = true;
    callbacksApi
      .dashboard(token, workspace.id, {
        source: sourceFilter || undefined,
        lifecycle_status: statusFilter || undefined,
        q: q.trim() || undefined,
      })
      .then((res) => {
        if (!active) return;
        setData(res);
        setError("");
      })
      .catch((err: unknown) => {
        if (!active) return;
        setError(callbacksError(err));
      });
    return () => {
      active = false;
    };
  }, [token, workspace.id, sourceFilter, statusFilter, q]);

  async function handleIngest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canWrite || busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const res = await callbacksApi.ingestEnquiry(token, workspace.id, {
        event_id: `ui-${crypto.randomUUID()}`,
        source: enqSource,
        display_name: enqName.trim(),
        email: enqEmail.trim() || null,
        phone_number: enqPhone.trim() || null,
        notes: enqNotes.trim(),
      });
      setEnqName("");
      setEnqEmail("");
      setEnqPhone("");
      setEnqNotes("");
      setShowIngest(false);
      setNotice(
        `Enquiry recorded (${res.lifecycle_status}). Customer & lead created.`,
      );
      await load();
    } catch (err) {
      setError(callbacksError(err));
    } finally {
      setBusy(false);
    }
  }

  const counts = data?.counts;

  return (
    <section className="agent-workspace" aria-label="Callback Operations">
      <div className="agent-heading-row">
        <header className="agent-heading">
          <h1>Callback Operations</h1>
          <p>
            Track incoming enquiries, callback readiness, and customer outcomes
            for {workspace.name}.
          </p>
        </header>
        {canWrite && (
          <button
            type="button"
            className="agent-primary"
            onClick={() => setShowIngest((v) => !v)}
          >
            {showIngest ? "Cancel" : "+ Record enquiry"}
          </button>
        )}
      </div>

      <div className="agent-integration-note">
        <strong>Telephony &amp; live AI voice runtime not connected</strong>
        <p>
          Incoming enquiries safely create Customers, Leads, and Callback Tasks,
          but outbound calls remain blocked until telephony and outreach consent
          are verified. No fake calls or recordings are generated.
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

      {showIngest && canWrite && (
        <form
          className="agent-panel agent-form-fields"
          onSubmit={(e) => void handleIngest(e)}
        >
          <h3>Record incoming enquiry</h3>
          <label htmlFor="enq-source">Enquiry source</label>
          <select
            id="enq-source"
            value={enqSource}
            onChange={(e) => setEnqSource(e.target.value as LeadSourceType)}
          >
            <option value="website_form">Website enquiry form</option>
            <option value="website_chatbot">Website chatbot</option>
            <option value="crm">CRM integration</option>
            <option value="whatsapp">WhatsApp enquiry</option>
            <option value="meta_lead_forms">Meta lead form</option>
            <option value="api">API integration</option>
          </select>
          <label htmlFor="enq-name">Customer name</label>
          <input
            id="enq-name"
            required
            value={enqName}
            onChange={(e) => setEnqName(e.target.value)}
          />
          <label htmlFor="enq-email">Email</label>
          <input
            id="enq-email"
            type="email"
            value={enqEmail}
            onChange={(e) => setEnqEmail(e.target.value)}
          />
          <label htmlFor="enq-phone">Phone (E.164, e.g. +919876543210)</label>
          <input
            id="enq-phone"
            type="tel"
            value={enqPhone}
            onChange={(e) => setEnqPhone(e.target.value)}
          />
          <label htmlFor="enq-notes">Enquiry notes</label>
          <textarea
            id="enq-notes"
            rows={2}
            value={enqNotes}
            onChange={(e) => setEnqNotes(e.target.value)}
          />
          <button type="submit" className="agent-primary" disabled={busy}>
            Save enquiry
          </button>
        </form>
      )}

      {counts && (
        <div className="agent-summary-grid">
          <div>
            <span>Enquiries received</span>
            <strong>{counts.enquiries_received}</strong>
          </div>
          <div>
            <span>Waiting for connection</span>
            <strong>{counts.waiting_for_connection}</strong>
          </div>
          <div>
            <span>Eligible tasks</span>
            <strong>{counts.eligible_tasks}</strong>
          </div>
          <div>
            <span>Customers contacted</span>
            <strong>{counts.customers_contacted}</strong>
          </div>
          <div>
            <span>Interested customers</span>
            <strong>{counts.interested_customers}</strong>
          </div>
          <div>
            <span>Follow-ups required</span>
            <strong>{counts.follow_ups_required}</strong>
          </div>
          <div>
            <span>Human callbacks requested</span>
            <strong>{counts.human_callbacks_requested}</strong>
          </div>
          <div>
            <span>Appointment requests</span>
            <strong>{counts.appointment_requests}</strong>
          </div>
          <div>
            <span>Failed callbacks</span>
            <strong>{counts.failed_callbacks}</strong>
          </div>
        </div>
      )}

      <div className="agent-panel agent-directory-toolbar">
        <div>
          <label htmlFor="cb-search">Search customer or lead</label>
          <input
            id="cb-search"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Name, email, phone"
          />
        </div>
        <div>
          <label htmlFor="cb-source">Enquiry source</label>
          <select
            id="cb-source"
            value={sourceFilter}
            onChange={(e) => setSourceFilter(e.target.value)}
          >
            <option value="">All sources</option>
            <option value="website_form">Website form</option>
            <option value="website_chatbot">Website chatbot</option>
            <option value="crm">CRM</option>
            <option value="whatsapp">WhatsApp</option>
            <option value="meta_lead_forms">Meta lead forms</option>
            <option value="api">API</option>
          </select>
        </div>
        <div>
          <label htmlFor="cb-status">Callback status</label>
          <select
            id="cb-status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
          >
            <option value="">All statuses</option>
            <option value="blocked">Blocked</option>
            <option value="waiting_for_eligible_callback">
              Waiting for eligible callback
            </option>
            <option value="scheduled">Scheduled</option>
            <option value="completed">Completed</option>
            <option value="failed">Failed</option>
          </select>
        </div>
        <button type="button" disabled={busy} onClick={() => void load()}>
          Refresh
        </button>
      </div>

      <div className="agent-studio-layout">
        <div className="agent-panel">
          <h2>Callback tasks ({data?.items.length ?? 0})</h2>
          {!data || data.items.length === 0 ? (
            <p className="agent-caption">
              No enquiries recorded yet. Enquiries submitted via website forms or
              API appear here.
            </p>
          ) : (
            <ul className="agent-list">
              {data.items.map((item) => (
                <li key={item.id}>
                  <button
                    type="button"
                    className="agent-directory-card"
                    style={{ width: "100%", textAlign: "left" }}
                    onClick={() => setSelected(item)}
                  >
                    <div className="agent-card-top">
                      <strong>{item.customer_name}</strong>
                      <span className="agent-status" data-status="draft">
                        {item.lifecycle_status}
                      </span>
                    </div>
                    <span className="agent-caption">
                      Source: {item.source} · Next: {item.required_next_action}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="agent-panel">
          {!selected ? (
            <p className="agent-caption">
              Select a callback task to view customer, lead, and readiness
              details.
            </p>
          ) : (
            <dl className="agent-details">
              <div>
                <dt>Customer</dt>
                <dd>{selected.customer_name}</dd>
              </div>
              <div>
                <dt>Email / Phone</dt>
                <dd>
                  {selected.customer_email ?? "—"} ·{" "}
                  {selected.customer_phone ?? "—"}
                </dd>
              </div>
              <div>
                <dt>Outreach consent</dt>
                <dd>{selected.outreach_status}</dd>
              </div>
              <div>
                <dt>Lead</dt>
                <dd>
                  {selected.lead_title} ({selected.lead_stage})
                </dd>
              </div>
              <div>
                <dt>Lifecycle status</dt>
                <dd>{selected.lifecycle_status}</dd>
              </div>
              <div>
                <dt>Blocked reason</dt>
                <dd>{selected.blocked_reason ?? "None"}</dd>
              </div>
              <div>
                <dt>Next required action</dt>
                <dd>{selected.required_next_action}</dd>
              </div>
              <div>
                <dt>Interest / Qualification</dt>
                <dd>
                  {selected.customer_interest} / {selected.lead_qualification}
                </dd>
              </div>
            </dl>
          )}
        </div>
      </div>
    </section>
  );
}
