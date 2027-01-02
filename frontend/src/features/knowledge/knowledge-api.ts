import { apiRequest } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";

export type KnowledgeSourceType =
  | "website"
  | "pdf"
  | "docx"
  | "text"
  | "faq"
  | "manual";

export type KnowledgeStatus =
  | "uploaded"
  | "processing"
  | "ready"
  | "failed"
  | "ocr_required"
  | "unsupported";

export type KnowledgeSource = {
  id: string;
  organization_id: string;
  title: string;
  source_type: KnowledgeSourceType;
  status: KnowledgeStatus;
  error_detail: string | null;
  source_url: string | null;
  filename: string | null;
  content_hash: string;
  page_count: number;
  chunk_count: number;
  assigned_agent_ids: string[];
  created_at: string;
  updated_at: string;
};

export type KnowledgeChunk = {
  id: string;
  source_id: string;
  chunk_index: number;
  page_number: number | null;
  source_url: string | null;
  text: string;
};

function base(org: string, suffix = "") {
  return `organizations/${encodeURIComponent(org)}/knowledge${suffix}`;
}

function request<T>(
  token: string,
  url: string,
  method = "GET",
  body?: unknown,
): Promise<T> {
  return apiRequest<T>(url, {
    method,
    headers: {
      Authorization: `Bearer ${token}`,
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
    },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });
}

export const knowledgeApi = {
  listSources(token: string, org: string, agentId?: string) {
    const query = agentId
      ? `?limit=50&agent_id=${encodeURIComponent(agentId)}`
      : "?limit=50";
    return request<{ items: KnowledgeSource[]; next_offset: number | null }>(
      token,
      base(org, `/sources${query}`),
    );
  },
  createText(
    token: string,
    org: string,
    payload: {
      title: string;
      source_type: "text" | "faq" | "manual";
      content: string;
    },
  ) {
    return request<KnowledgeSource>(
      token,
      base(org, "/sources/text"),
      "POST",
      payload,
    );
  },
  createWebsite(
    token: string,
    org: string,
    payload: {
      title: string;
      url: string;
      max_pages?: number;
      max_depth?: number;
    },
  ) {
    return request<KnowledgeSource>(
      token,
      base(org, "/sources/website"),
      "POST",
      payload,
    );
  },
  uploadDocument(
    token: string,
    org: string,
    payload: { title: string; filename: string; content_base64: string },
  ) {
    return request<KnowledgeSource>(
      token,
      base(org, "/sources/upload"),
      "POST",
      payload,
    );
  },
  listChunks(token: string, org: string, sourceId: string) {
    return request<KnowledgeChunk[]>(
      token,
      base(org, `/sources/${encodeURIComponent(sourceId)}/chunks`),
    );
  },
  reprocess(token: string, org: string, sourceId: string) {
    return request<KnowledgeSource>(
      token,
      base(org, `/sources/${encodeURIComponent(sourceId)}/reprocess`),
      "POST",
    );
  },
  assignAgents(
    token: string,
    org: string,
    sourceId: string,
    agentIds: string[],
  ) {
    return request<KnowledgeSource>(
      token,
      base(org, `/sources/${encodeURIComponent(sourceId)}/assign`),
      "PUT",
      { agent_ids: agentIds },
    );
  },
  deleteSource(token: string, org: string, sourceId: string) {
    return request<void>(
      token,
      base(org, `/sources/${encodeURIComponent(sourceId)}`),
      "DELETE",
    );
  },
};

export function knowledgeError(error: unknown): string {
  if (error instanceof ApiError) {
    return error.message;
  }
  return "Unable to complete knowledge request.";
}
