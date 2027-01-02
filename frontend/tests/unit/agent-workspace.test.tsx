import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AgentWorkspace } from "@/features/agents/agent-workspace";
import { PrototypeDashboard } from "@/features/dashboard/prototype-dashboard";
import type { Workspace } from "@/features/workspaces/workspace-api";

const api = vi.hoisted(() => ({
  agents: vi.fn(),
  templates: vi.fn(),
  create: vi.fn(),
  get: vi.fn(),
  versions: vi.fn(),
  update: vi.fn(),
  action: vi.fn(),
}));
const workspaces = vi.hoisted(() => ({ list: vi.fn(), create: vi.fn() }));
vi.mock("@/features/workspaces/workspace-api", () => ({
  workspaceApi: workspaces,
  workspaceError: () => "Workspace request failed.",
}));
vi.mock("@/lib/redux/hooks", () => ({
  useAppSelector: (selector: (state: unknown) => unknown) =>
    selector({
      auth: {
        accessToken: "token",
        error: null,
        user: {
          id: "user-1",
          displayName: "Demo User",
          email: "member@example.com",
          onboardingStatus: "completed",
        },
      },
    }),
  useAppDispatch: () => vi.fn(),
}));
vi.mock("@/features/agents/agent-api", () => ({
  agentApi: api,
  agentError: () => "Request failed.",
}));

const date = "2027-01-02T00:00:00Z";
const workspace: Workspace = {
  id: "org-1",
  name: "OPV",
  role: "owner",
  created_at: date,
};
const other: Workspace = { ...workspace, id: "org-2", name: "Other" };
const noop = () => undefined;
function renderAgent(role: Workspace["role"] = "owner") {
  return render(
    <AgentWorkspace
      workspace={{ ...workspace, role }}
      token="token"
      parentBusy={false}
      onDirty={noop}
      onBusy={noop}
    />,
  );
}
const draft = {
  name: "Sales assistant",
  template: "sales" as const,
  description: "",
  greeting: "Hello",
  instructions: "Assist buyers.",
  personality: "",
  languages: ["en-IN"],
  desired_channels: [],
  knowledge_source_ids: [],
  callback_config: null,
  workflow_config: null,
};
const agent = {
  id: "agent-1",
  organization_id: "org-1",
  status: "active" as const,
  draft,
  revision: 1,
  version_number: 0,
  published_version_id: null,
  created_at: date,
  updated_at: date,
};

async function openAgents() {
  const nav = await screen.findByRole("button", { name: "AI Employees" });
  fireEvent.click(nav);
  await screen.findByRole("heading", { name: "AI Employees" });
}

beforeEach(() => {
  vi.resetAllMocks();
  workspaces.list.mockResolvedValue({ items: [workspace], next_offset: null });
  api.agents.mockResolvedValue({ items: [agent], next_offset: null });
  api.templates.mockResolvedValue([
    { id: "sales", name: "Sales assistant", description: "Help buyers", draft },
    {
      id: "appointment",
      name: "Appointment assistant",
      description: "Schedule bookings",
      draft: { ...draft, template: "appointment", name: "Appointment assistant" },
    },
  ]);
  api.get.mockResolvedValue(agent);
  api.versions.mockResolvedValue({ items: [], next_offset: null });
});

it("loads persisted AI employees, saves a draft, and publishes the new revision", async () => {
  api.update.mockResolvedValue({
    ...agent,
    revision: 2,
    draft: { ...draft, greeting: "Welcome" },
  });
  api.action.mockResolvedValue({
    ...agent,
    revision: 3,
    draft: { ...draft, greeting: "Welcome" },
    published_version_id: "version-1",
    version_number: 1,
  });
  renderAgent();
  fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
  const teaching = await screen.findByRole("button", {
    name: "Responsibilities & Teaching",
  });
  await waitFor(() => expect(teaching).toBeEnabled());
  fireEvent.click(teaching);
  const greeting = await screen.findByLabelText("Greeting");
  await waitFor(() => expect(greeting).toBeEnabled());
  fireEvent.change(greeting, { target: { value: "Welcome" } });
  expect(
    screen.getByRole("button", { name: "Publish configuration" }),
  ).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
  await screen.findByText("Draft saved.");
  expect(api.update).toHaveBeenCalledWith("token", "org-1", agent, {
    ...draft,
    greeting: "Welcome",
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Publish configuration" }),
  );
  await screen.findByText("Configuration published.");
  expect(api.action).toHaveBeenCalledWith(
    "token",
    "org-1",
    expect.objectContaining({ revision: 2 }),
    "publish",
    undefined,
  );
});

it("creates an AI employee through the 5-step guided wizard and saves a real draft", async () => {
  const created = {
    ...agent,
    id: "agent-2",
    draft: {
      ...draft,
      template: "appointment" as const,
      name: "Booking Desk",
    },
  };
  const saved = {
    ...created,
    revision: 2,
    draft: {
      ...created.draft,
      desired_channels: ["phone", "whatsapp"] as const,
    },
  };
  api.agents.mockResolvedValue({ items: [], next_offset: null });
  api.create.mockResolvedValue(created);
  api.update.mockResolvedValue(saved);

  renderAgent();
  fireEvent.click(
    await screen.findByRole("button", { name: "+ Create AI employee" }),
  );
  expect(
    screen.getByText("What would you like your AI employee to do?"),
  ).toBeVisible();
  fireEvent.click(
    screen.getByRole("button", { name: /Appointment Assistant/i }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Next" }));

  const nameInput = screen.getByLabelText("Employee name");
  fireEvent.change(nameInput, { target: { value: "Booking Desk" } });
  expect(
    screen.getByText("Voice & live telephony not connected yet"),
  ).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Next" }));

  fireEvent.click(screen.getByRole("button", { name: /Phone calls/i }));
  fireEvent.click(screen.getByRole("button", { name: /WhatsApp/i }));
  fireEvent.click(screen.getByRole("button", { name: "Next" }));

  fireEvent.change(screen.getByLabelText("What should your AI accomplish?"), {
    target: { value: "Collect preferred appointment slots." },
  });
  fireEvent.click(screen.getByRole("button", { name: "Next" }));

  expect(screen.getByText("Review and save as draft")).toBeVisible();
  expect(
    screen.getByText("Draft (Configuration saved: Yes · Published: No · Integrations connected: 0 · Runtime ready: No · Active: No)"),
  ).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Save as draft" }));

  await screen.findByText("AI employee draft saved.");
  expect(api.create).toHaveBeenCalledWith(
    "token",
    "org-1",
    "Booking Desk",
    "appointment",
    expect.any(String),
  );
  expect(api.update).toHaveBeenCalledWith(
    "token",
    "org-1",
    created,
    expect.objectContaining({
      name: "Booking Desk",
      template: "appointment",
      desired_channels: ["phone", "whatsapp"],
    }),
  );
});

it("does not offer write operations to read-only members", async () => {
  renderAgent("member");
  fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
  expect(
    await screen.findByText("Your workspace role has read-only access."),
  ).toBeVisible();
  expect(
    screen.queryByRole("button", { name: "+ Create AI employee" }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "Publish configuration" }),
  ).not.toBeInTheDocument();
});

it("switches workspaces without showing the other workspace's AI employees", async () => {
  workspaces.list.mockResolvedValue({
    items: [workspace, other],
    next_offset: null,
  });
  api.agents.mockImplementation(async (_token: string, org: string) => ({
    items: org === "org-1" ? [agent] : [],
    next_offset: null,
  }));
  render(<PrototypeDashboard />);
  await openAgents();
  await screen.findByText("Sales assistant");
  fireEvent.change(screen.getByLabelText("Current workspace"), {
    target: { value: "org-2" },
  });
  await screen.findByText("No AI employees yet.");
  expect(screen.queryByText("Sales assistant")).not.toBeInTheDocument();
  expect(api.agents).toHaveBeenLastCalledWith("token", "org-2");
});

it("preserves draft edits across studio sections and validates all fields", async () => {
  const updated = {
    ...draft,
    name: "OPV Sales",
    greeting: "Welcome",
    languages: ["en-IN", "te-IN"],
  };
  api.update.mockResolvedValue({ ...agent, revision: 2, draft: updated });
  renderAgent();
  fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
  const name = await screen.findByLabelText("Employee name");
  await waitFor(() => expect(name).toBeEnabled());
  fireEvent.change(name, { target: { value: "OPV Sales" } });
  fireEvent.click(
    screen.getByRole("button", { name: "Responsibilities & Teaching" }),
  );
  fireEvent.change(screen.getByLabelText("Greeting"), {
    target: { value: "Welcome" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Language & Voice" }));
  expect(screen.getByText("Voice selection not connected")).toBeVisible();
  expect(screen.getByText("Not configured")).toBeVisible();
  fireEvent.change(
    screen.getByLabelText("Preferred language codes (comma-separated)"),
    { target: { value: "invalid!" } },
  );
  fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Enter 1–10 unique language codes",
  );
  expect(api.update).not.toHaveBeenCalled();
  fireEvent.change(
    screen.getByLabelText("Preferred language codes (comma-separated)"),
    { target: { value: "en-IN, te-IN" } },
  );
  fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
  await screen.findByText("Draft saved.");
  expect(api.update).toHaveBeenCalledWith("token", "org-1", agent, updated);
});

it("searches persisted AI employees and returns from the studio to the directory", async () => {
  renderAgent();
  await screen.findByText("Sales assistant");
  fireEvent.change(screen.getByLabelText("Search AI employees"), {
    target: { value: "unknown" },
  });
  expect(screen.getByText("No matching AI employees")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
  fireEvent.click(screen.getByRole("button", { name: "Edit" }));
  const back = await screen.findByRole("button", { name: "All AI employees" });
  await waitFor(() => expect(back).toBeEnabled());
  fireEvent.click(back);
  expect(await screen.findByText("Sales assistant")).toBeVisible();
});

it("shows only persisted versions and restores using the current revision", async () => {
  const published = {
    ...agent,
    revision: 3,
    version_number: 2,
    published_version_id: "version-2",
  };
  const previous = {
    id: "version-1",
    organization_id: "org-1",
    agent_id: agent.id,
    number: 1,
    configuration: draft,
    published_at: date,
  };
  api.agents.mockResolvedValue({ items: [published], next_offset: null });
  api.get.mockResolvedValue(published);
  api.versions.mockResolvedValue({ items: [previous], next_offset: null });
  api.action.mockResolvedValue({ ...published, revision: 4 });
  const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
  try {
    renderAgent();
    fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
    const versions = await screen.findByRole("button", {
      name: "Version History",
    });
    await waitFor(() => expect(versions).toBeEnabled());
    fireEvent.click(versions);
    fireEvent.click(screen.getByRole("button", { name: "Version 1" }));
    expect(screen.getByText("Assist buyers.")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Restore to draft" }));
    await screen.findByText(
      "Version restored to draft. Publish to update the published configuration.",
    );
    expect(api.action).toHaveBeenCalledWith(
      "token",
      "org-1",
      published,
      "restore",
      "version-1",
    );
  } finally {
    confirm.mockRestore();
  }
});

it("creates the first workspace at dashboard level and keeps the global selector outside AI Employees", async () => {
  workspaces.list.mockResolvedValue({ items: [], next_offset: null });
  workspaces.create.mockResolvedValue(workspace);
  api.agents.mockResolvedValue({ items: [], next_offset: null });
  render(<PrototypeDashboard />);
  const input = await screen.findByLabelText("Workspace name");
  fireEvent.change(input, { target: { value: "OPV" } });
  fireEvent.click(screen.getByRole("button", { name: "Create workspace" }));
  await screen.findByText("Workspace created.");
  expect(workspaces.create).toHaveBeenCalledWith(
    "token",
    "OPV",
    expect.any(String),
  );
  expect(screen.getByLabelText("Current workspace")).toHaveValue("org-1");
  await openAgents();
  expect(screen.queryByLabelText("Workspace name")).not.toBeInTheDocument();
  expect(screen.getByLabelText("Current workspace")).toHaveValue("org-1");
  expect(api.agents).toHaveBeenCalledWith("token", "org-1");
});

it("protects unsaved edits when switching the global workspace", async () => {
  workspaces.list.mockResolvedValue({
    items: [workspace, other],
    next_offset: null,
  });
  api.agents.mockImplementation(async (_token: string, org: string) => ({
    items: org === "org-1" ? [agent] : [],
    next_offset: null,
  }));
  const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
  try {
    render(<PrototypeDashboard />);
    await openAgents();
    fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
    const name = await screen.findByLabelText("Employee name");
    await waitFor(() => expect(name).toBeEnabled());
    fireEvent.change(name, { target: { value: "Unsaved name" } });
    const selector = screen.getByLabelText("Current workspace");
    fireEvent.change(selector, { target: { value: "org-2" } });
    expect(confirm).toHaveBeenCalledWith("Discard unsaved AI employee changes?");
    expect(selector).toHaveValue("org-1");
    expect(name).toHaveValue("Unsaved name");
    confirm.mockReturnValue(true);
    fireEvent.change(selector, { target: { value: "org-2" } });
    await screen.findByText("No AI employees yet.");
    expect(screen.queryByLabelText("Employee name")).not.toBeInTheDocument();
    expect(api.agents).toHaveBeenLastCalledWith("token", "org-2");
  } finally {
    confirm.mockRestore();
  }
});
