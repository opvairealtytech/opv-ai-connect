import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { PeopleWorkspace } from "@/features/people/people-workspace";
import type { Workspace } from "@/features/workspaces/workspace-api";

const api = vi.hoisted(() => ({ contacts: vi.fn(), leads: vi.fn(), saveContact: vi.fn(), saveLead: vi.fn(), getContact: vi.fn() }));
vi.mock("@/features/people/people-api", async (importOriginal) => ({
  ...await importOriginal<typeof import("@/features/people/people-api")>(), peopleApi: api,
}));
const workspace: Workspace = { id: "org-1", name: "OPV", role: "owner", created_at: "2027-01-02" };
const contact = { id: "contact-1", organization_id: workspace.id, display_name: "Test Customer",
  email: "person@example.org", phone_number: null, company: "", outreach_status: "unverified", revision: 1,
  created_at: workspace.created_at, updated_at: workspace.created_at };
const noop = () => undefined;
beforeEach(() => {
  vi.resetAllMocks();
  api.contacts.mockResolvedValue({ items: [contact], next_offset: null });
  api.leads.mockResolvedValue({ items: [], next_offset: null });
});
function show(role: Workspace["role"] = "owner") {
  return render(<PeopleWorkspace workspace={{ ...workspace, role }} token="token" parentBusy={false} onDirty={noop} onBusy={noop} />);
}
it("opens a real contact and creates a linked lead", async () => {
  api.saveLead.mockResolvedValue({ id: "lead-1", contact_id: contact.id, organization_id: workspace.id,
    title: "Villa enquiry", notes: "", stage: "new", revision: 1 });
  show();
  fireEvent.click(await screen.findByRole("button", { name: /Test Customer/ }));
  expect(screen.getByLabelText("Email")).toHaveValue(contact.email);
  fireEvent.click(screen.getByRole("button", { name: "Create lead" }));
  fireEvent.change(screen.getByLabelText("Lead title"), { target: { value: "Villa enquiry" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(api.saveLead).toHaveBeenCalledWith("token", workspace.id,
    { title: "Villa enquiry", notes: "", stage: "new" }, contact.id, null, expect.any(String)));
  expect(await screen.findByText("Saved.")).toBeInTheDocument();
});
it("keeps members read-only", async () => {
  show("member");
  fireEvent.click(await screen.findByRole("button", { name: /Test Customer/ }));
  expect(screen.getByLabelText("Email")).toBeDisabled();
  expect(screen.queryByRole("button", { name: "Add contact" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
});
