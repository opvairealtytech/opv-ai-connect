import { apiRequest } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";

export type Workspace = {
  id: string;
  name: string;
  role: "owner" | "admin" | "member";
  created_at: string;
};
export type WorkspacePage = { items: Workspace[]; next_offset: number | null };

function record(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function invalid(): never {
  throw new ApiError("The workspace service returned an invalid response.", {
    kind: "invalid_response",
  });
}

function parseWorkspace(value: unknown): Workspace {
  if (
    !record(value) ||
    typeof value.id !== "string" || !value.id ||
    typeof value.name !== "string" ||
    typeof value.created_at !== "string" ||
    (value.role !== "owner" && value.role !== "admin" && value.role !== "member")
  ) invalid();
  return {
    id: value.id,
    name: value.name,
    created_at: value.created_at,
    role: value.role,
  };
}

export const workspaceApi = {
  async list(token: string, offset = 0): Promise<WorkspacePage> {
    const value = await apiRequest<unknown>("organizations?offset=" + offset + "&limit=25", {
      method: "GET",
      headers: { Authorization: "Bearer " + token },
    });
    if (
      !record(value) ||
      !Array.isArray(value.items) ||
      (value.next_offset !== null &&
        (typeof value.next_offset !== "number" ||
          !Number.isSafeInteger(value.next_offset) ||
          value.next_offset <= offset))
    ) invalid();
    return { items: value.items.map(parseWorkspace), next_offset: value.next_offset };
  },
  async create(token: string, name: string, key: string): Promise<Workspace> {
    const value = await apiRequest<unknown>("organizations", {
      method: "POST",
      headers: {
        Authorization: "Bearer " + token,
        "Content-Type": "application/json",
        "Idempotency-Key": key,
      },
      body: JSON.stringify({ name }),
    });
    return parseWorkspace(value);
  },
};

export function workspaceError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 401) return "Your session expired. Sign in again.";
    if (error.status === 403) return "You do not have workspace access.";
    if (error.status === 409) return "This workspace request conflicts. Reload your workspaces.";
    if (error.status === 422) return "Check the workspace name.";
    return error.message;
  }
  return "Unable to retrieve or manage workspaces. Please try again.";
}
