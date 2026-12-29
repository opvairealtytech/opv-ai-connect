import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  checkApiHealth,
  checkApiLiveness,
  checkDatabaseConnectivity,
} from "../../src/features/system-status/health-service";
import { ApiError } from "../../src/lib/api/errors";

beforeEach(() => {
  vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", "http://127.0.0.1:8000/api/v1");
});

describe("system health service", () => {
  it("validates the API health response", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ status: "ok" }), {
        headers: { "content-type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(checkApiHealth()).resolves.toEqual({
      state: "healthy",
      message: "Connected",
    });
    expect(fetchMock).toHaveBeenCalledWith(
      "http://127.0.0.1:8000/api/v1/health",
      expect.any(Object),
    );
  });

  it("rejects an unexpected successful response", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ status: "almost" }), {
          headers: { "content-type": "application/json" },
        }),
      ),
    );

    await expect(checkApiLiveness()).rejects.toMatchObject({
      kind: "invalid_response",
    } satisfies Partial<ApiError>);
  });

  it.each([
    ["disabled", "disabled", "Database checks are disabled"],
    ["unavailable", "unavailable", "Database is unavailable"],
  ] as const)(
    "reports a database that is %s without treating it as a transport failure",
    async (_description, status, message) => {
      vi.stubGlobal(
        "fetch",
        vi.fn().mockResolvedValue(
          new Response(JSON.stringify({ status }), {
            status: 503,
            headers: { "content-type": "application/json" },
          }),
        ),
      );

      await expect(checkDatabaseConnectivity()).resolves.toEqual({
        state: status,
        message,
      });
    },
  );

  it("reports a missing API configuration without making a request", async () => {
    vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", "");
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    await expect(checkApiHealth()).rejects.toMatchObject({
      kind: "configuration",
    } satisfies Partial<ApiError>);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
