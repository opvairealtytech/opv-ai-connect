import { beforeEach, expect, it, vi } from "vitest";
import { apiRequest } from "@/lib/api/client";
import { peopleApi } from "@/features/people/people-api";

vi.mock("@/lib/api/client", () => ({ apiRequest: vi.fn() }));
const request = vi.mocked(apiRequest);
const fields = { display_name: "Customer", email: "person@example.org", phone_number: null, company: "" };
const contact = { ...fields, id: "contact-1", organization_id: "org-1", revision: 1,
  outreach_status: "unverified" as const, created_at: "2027-01-02", updated_at: "2027-01-02" };
const lead = { id: "lead-1", organization_id: "org-1", contact_id: contact.id, title: "Enquiry",
  stage: "new" as const, notes: "", revision: 1, created_at: "2027-01-02", updated_at: "2027-01-02" };

beforeEach(() => request.mockReset());

it("scopes creation to the selected workspace and forwards retry keys", async () => {
  request.mockResolvedValue(contact);
  await peopleApi.saveContact("token", "org-1", fields, null, "same-key");
  await peopleApi.saveContact("token", "org-1", fields, null, "same-key");
  expect(request.mock.calls[0]).toEqual(request.mock.calls[1]);
  expect(request.mock.calls[0]?.[0]).toBe("organizations/org-1/contacts");
  expect(request.mock.calls[0]?.[1]?.headers).toMatchObject({ Authorization: "Bearer token", "Idempotency-Key": "same-key" });
});
it("sends the current revision when updating", async () => {
  request.mockResolvedValue(contact);
  await peopleApi.saveContact("token", "org-1", fields, contact, "unused");
  expect(request.mock.calls[0]?.[1]?.body).toBe(JSON.stringify({ ...fields, revision: 1 }));
});
it("rejects another workspace, invalid pagination and unrelated leads", async () => {
  request.mockResolvedValue({ items: [{ ...contact, organization_id: "other" }], next_offset: null });
  await expect(peopleApi.contacts("token", "org-1")).rejects.toMatchObject({ kind: "invalid_response" });
  request.mockResolvedValue({ items: [], next_offset: 0 });
  await expect(peopleApi.contacts("token", "org-1")).rejects.toMatchObject({ kind: "invalid_response" });
  request.mockResolvedValue({ items: [lead], next_offset: null });
  await expect(peopleApi.leads("token", "org-1", 0, "", "different")).rejects.toMatchObject({ kind: "invalid_response" });
});
it("links a lead at creation without permitting reassignment on update", async () => {
  request.mockResolvedValue(lead);
  const input = { title: lead.title, stage: lead.stage, notes: lead.notes };
  await peopleApi.saveLead("token", "org-1", input, contact.id, null, "key");
  expect(request.mock.calls[0]?.[1]?.body).toBe(JSON.stringify({ ...input, contact_id: contact.id }));
  await peopleApi.saveLead("token", "org-1", input, contact.id, lead, "unused");
  expect(request.mock.calls[1]?.[1]?.body).toBe(JSON.stringify({ ...input, revision: 1 }));
});
