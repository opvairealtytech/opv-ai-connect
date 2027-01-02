import { apiRequest } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";

export type ChannelProductType = "whatsapp" | "sms" | "email" | "telephony";
export type ChannelOwnership = "customer_owned" | "platform_managed";

export type ChannelConnection = {
  id: string;
  organization_id: string;
  channel_type: ChannelProductType;
  display_name: string;
  identifier: string;
  ownership: ChannelOwnership;
  status: "pending_verification" | "not_connected";
  capabilities: string[];
  created_at: string;
  updated_at: string;
};

export type ProductReadinessItem = {
  channel_type: ChannelProductType;
  connected_count: number;
  pending_count: number;
  live_delivery_available: false;
  status_label: string;
};

export type WorkspaceReadiness = {
  auth_otp_isolated: true;
  products: ProductReadinessItem[];
  customers_count: number;
  leads_count: number;
  ai_employees_count: number;
  knowledge_sources_count: number;
  enquiries_count: number;
};

function base(org: string, suffix = "") {
  return `organizations/${encodeURIComponent(org)}/communication${suffix}`;
}

export const communicationApi = {
  readiness(token: string, org: string) {
    return apiRequest<WorkspaceReadiness>(base(org, "/readiness"), {
      headers: { Authorization: `Bearer ${token}` },
    });
  },
  listChannels(
    token: string,
    org: string,
    channelType?: ChannelProductType,
  ) {
    const query = channelType ? `?channel_type=${channelType}` : "";
    return apiRequest<{ items: ChannelConnection[] }>(
      base(org, `/channels${query}`),
      {
        headers: { Authorization: `Bearer ${token}` },
      },
    );
  },
  createChannel(
    token: string,
    org: string,
    payload: {
      channel_type: ChannelProductType;
      display_name: string;
      identifier: string;
      ownership: ChannelOwnership;
      capabilities: string[];
    },
  ) {
    return apiRequest<ChannelConnection>(base(org, "/channels"), {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify(payload),
    });
  },
  deleteChannel(token: string, org: string, channelId: string) {
    return apiRequest<void>(
      base(org, `/channels/${encodeURIComponent(channelId)}`),
      {
        method: "DELETE",
        headers: { Authorization: `Bearer ${token}` },
      },
    );
  },
};

export function communicationError(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return "Unable to complete communication request.";
}
