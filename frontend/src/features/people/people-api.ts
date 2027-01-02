import { apiRequest } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";

export const stages = ["new", "contacted", "qualified", "won", "lost"] as const;
export type Stage = (typeof stages)[number];
export type ContactFields = {
  display_name: string; email: string | null; phone_number: string | null; company: string;
};
type Base = { id: string; organization_id: string; revision: number; created_at: string; updated_at: string };
export type Contact = Base & ContactFields & { outreach_status: "unverified" };
export type LeadFields = { title: string; stage: Stage; notes: string };
export type Lead = Base & LeadFields & { contact_id: string };
export type Page<T> = { items: T[]; next_offset: number | null };

function invalid(): never {
  throw new ApiError("The People service returned an invalid response.", { kind: "invalid_response" });
}
function record(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}
function base(v: Record<string, unknown>, org: string): Base {
  if (typeof v.id !== "string" || !v.id || v.organization_id !== org ||
      typeof v.revision !== "number" || !Number.isSafeInteger(v.revision) || v.revision < 1 ||
      typeof v.created_at !== "string" || typeof v.updated_at !== "string") invalid();
  return { id: v.id, organization_id: org, revision: v.revision, created_at: v.created_at, updated_at: v.updated_at };
}
function contact(v: unknown, org: string): Contact {
  if (!record(v) || typeof v.display_name !== "string" ||
      (v.email !== null && typeof v.email !== "string") ||
      (v.phone_number !== null && typeof v.phone_number !== "string") ||
      typeof v.company !== "string" || v.outreach_status !== "unverified") invalid();
  return { ...base(v, org), display_name: v.display_name, email: v.email,
    phone_number: v.phone_number, company: v.company, outreach_status: "unverified" };
}
function isStage(v: unknown): v is Stage {
  return stages.some((s) => s === v);
}
function lead(v: unknown, org: string): Lead {
  if (!record(v) || typeof v.contact_id !== "string" || typeof v.title !== "string" ||
      !isStage(v.stage) || typeof v.notes !== "string") invalid();
  return { ...base(v, org), contact_id: v.contact_id, title: v.title, stage: v.stage, notes: v.notes };
}
function page<T>(v: unknown, parse: (v: unknown) => T, offset: number): Page<T> {
  if (!record(v) || !Array.isArray(v.items) || (v.next_offset !== null &&
      (typeof v.next_offset !== "number" || !Number.isSafeInteger(v.next_offset) || v.next_offset <= offset))) invalid();
  return { items: v.items.map(parse), next_offset: v.next_offset };
}
function path(org: string, resource: "contacts" | "leads", id?: string) {
  return "organizations/" + encodeURIComponent(org) + "/" + resource + (id ? "/" + encodeURIComponent(id) : "");
}
function request(token: string, url: string, method = "GET", body?: unknown, key?: string) {
  return apiRequest<unknown>(url, {
    method, headers: { Authorization: "Bearer " + token,
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      ...(key ? { "Idempotency-Key": key } : {}) },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });
}
function query(offset: number, q: string, contactId?: string) {
  return "?" + new URLSearchParams({ offset: String(offset), limit: "25", q,
    ...(contactId ? { contact_id: contactId } : {}) }).toString();
}
export const peopleApi = {
  async contacts(token: string, org: string, offset = 0, q = "") {
    return page(await request(token, path(org, "contacts") + query(offset, q)), (v) => contact(v, org), offset);
  },
  async leads(token: string, org: string, offset = 0, q = "", contactId?: string) {
    return page(await request(token, path(org, "leads") + query(offset, q, contactId)), (v) => {
      const item = lead(v, org);
      if (contactId && item.contact_id !== contactId) invalid();
      return item;
    }, offset);
  },
  async getContact(token: string, org: string, id: string) {
    const item = contact(await request(token, path(org, "contacts", id)), org);
    if (item.id !== id) invalid();
    return item;
  },
  async saveContact(token: string, org: string, fields: ContactFields, existing: Contact | null, key: string) {
    const item = contact(await request(token, path(org, "contacts", existing?.id),
      existing ? "PUT" : "POST", existing ? { ...fields, revision: existing.revision } : fields,
      existing ? undefined : key), org);
    if (existing && item.id !== existing.id) invalid();
    return item;
  },
  async saveLead(token: string, org: string, fields: LeadFields, contactId: string, existing: Lead | null, key: string) {
    const item = lead(await request(token, path(org, "leads", existing?.id),
      existing ? "PUT" : "POST", existing ? { ...fields, revision: existing.revision } : { ...fields, contact_id: contactId },
      existing ? undefined : key), org);
    if ((existing && item.id !== existing.id) || item.contact_id !== contactId) invalid();
    return item;
  },
};
export function peopleError(error: unknown) {
  if (error instanceof ApiError) {
    if (error.status === 401) return "Your session expired. Sign in again.";
    if (error.status === 403) return "Your workspace role cannot perform this action.";
    if (error.status === 409) return "A contact already exists, or this record changed. Refresh and check before retrying.";
    if (error.status === 422) return "Check the required fields, email and international phone number.";
    if (error.status === 404) return "This record is no longer available.";
  }
  return "Unable to complete the request. Try again.";
}
