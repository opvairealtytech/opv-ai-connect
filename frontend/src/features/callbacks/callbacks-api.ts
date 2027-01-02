import { apiRequest } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";
import type { LeadSourceType } from "@/features/agents/agent-api";

export type CallbackTask = {
  id: string;
  organization_id: string;
  enquiry_id: string;
  contact_id: string;
  lead_id: string;
  agent_id: string | null;
  source: LeadSourceType;
  customer_name: string;
  customer_email: string | null;
  customer_phone: string | null;
  lead_title: string;
  lead_stage: string;
  outreach_status: "unverified";
  lifecycle_status: string;
  blocked_reason: string | null;
  technical_call_status: string;
  customer_interest: string;
  lead_qualification: string;
  required_next_action: string;
  attempt_count: number;
  created_at: string;
  updated_at: string;
};

export type CallbackDashboardResponse = {
  telephony_connected: false;
  counts: {
    enquiries_received: number;
    eligible_tasks: number;
    waiting_for_connection: number;
    customers_contacted: number;
    interested_customers: number;
    follow_ups_required: number;
    human_callbacks_requested: number;
    appointment_requests: number;
    failed_callbacks: number;
  };
  items: CallbackTask[];
};

export type EnquiryIngestResult = {
  status: "accepted";
  duplicate: boolean;
  enquiry_id: string;
  contact_id: string;
  lead_id: string;
  callback_task_id: string;
  lifecycle_status: string;
  blocked_reason: string | null;
};

function base(org: string, suffix = "") {
  return `organizations/${encodeURIComponent(org)}/callbacks${suffix}`;
}

export const callbacksApi = {
  dashboard(
    token: string,
    org: string,
    filters: {
      source?: string;
      lifecycle_status?: string;
      next_action?: string;
      lead_stage?: string;
      q?: string;
    } = {},
  ) {
    const params = new URLSearchParams();
    if (filters.source) params.set("source", filters.source);
    if (filters.lifecycle_status)
      params.set("lifecycle_status", filters.lifecycle_status);
    if (filters.next_action) params.set("next_action", filters.next_action);
    if (filters.lead_stage) params.set("lead_stage", filters.lead_stage);
    if (filters.q) params.set("q", filters.q);
    const qs = params.toString();
    return apiRequest<CallbackDashboardResponse>(
      base(org, `/dashboard${qs ? `?${qs}` : ""}`),
      {
        headers: { Authorization: `Bearer ${token}` },
      },
    );
  },
  ingestEnquiry(
    token: string,
    org: string,
    payload: {
      event_id: string;
      source: LeadSourceType;
      display_name: string;
      email?: string | null;
      phone_number?: string | null;
      company?: string;
      notes?: string;
      agent_id?: string | null;
    },
  ) {
    return apiRequest<EnquiryIngestResult>(base(org, "/enquiries"), {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify(payload),
    });
  },
};

export function callbacksError(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return "Unable to load callback operations.";
}
