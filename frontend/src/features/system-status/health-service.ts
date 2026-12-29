import { apiRequest } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";

export type HealthCheckResult =
  | { state: "healthy"; message: string }
  | { state: "disabled"; message: string }
  | { state: "unavailable"; message: string };

type HealthStatus = "ok" | "alive" | "connected" | "disabled" | "unavailable";

function isHealthStatus(value: unknown): value is { status: HealthStatus } {
  return (
    typeof value === "object" &&
    value !== null &&
    "status" in value &&
    (value.status === "ok" ||
      value.status === "alive" ||
      value.status === "connected" ||
      value.status === "disabled" ||
      value.status === "unavailable")
  );
}

function getExpectedResponse(
  response: unknown,
  expectedStatus: "ok" | "alive" | "connected",
): HealthCheckResult {
  if (!isHealthStatus(response) || response.status !== expectedStatus) {
    throw new ApiError("The API returned an unexpected health response.", {
      kind: "invalid_response",
    });
  }

  return { state: "healthy", message: "Connected" };
}

function getDatabaseUnavailableResponse(error: unknown): HealthCheckResult {
  if (
    !(error instanceof ApiError) ||
    error.kind !== "http" ||
    error.status !== 503
  ) {
    throw error;
  }

  if (!isHealthStatus(error.body)) {
    throw new ApiError("The API returned an unexpected database response.", {
      kind: "invalid_response",
      status: error.status,
    });
  }

  if (error.body.status === "disabled") {
    return { state: "disabled", message: "Database checks are disabled" };
  }

  if (error.body.status === "unavailable") {
    return { state: "unavailable", message: "Database is unavailable" };
  }

  throw new ApiError("The API returned an unexpected database response.", {
    kind: "invalid_response",
    status: error.status,
  });
}

export async function checkApiHealth(): Promise<HealthCheckResult> {
  const response = await apiRequest<unknown>("health");
  return getExpectedResponse(response, "ok");
}

export async function checkApiLiveness(): Promise<HealthCheckResult> {
  const response = await apiRequest<unknown>("health/live");
  return getExpectedResponse(response, "alive");
}

export async function checkDatabaseConnectivity(): Promise<HealthCheckResult> {
  try {
    const response = await apiRequest<unknown>("health/database");
    return getExpectedResponse(response, "connected");
  } catch (error) {
    return getDatabaseUnavailableResponse(error);
  }
}
