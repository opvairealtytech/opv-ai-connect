import { beforeEach, describe, expect, it, vi } from "vitest";
import { apiRequest } from "../../src/lib/api/client";
import { ApiError } from "../../src/lib/api/errors";

beforeEach(() => {
  vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", "http://127.0.0.1:8000/api/v1");
});

describe("apiRequest", () => {
  it("returns JSON from the configured API base URL", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ id: "contact-1" }), {
        headers: { "content-type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(apiRequest<{ id: string }>("/contacts")).resolves.toEqual({
      id: "contact-1",
    });
    expect(fetchMock).toHaveBeenCalledWith(
      "http://127.0.0.1:8000/api/v1/contacts",
      expect.objectContaining({
        headers: expect.any(Headers),
        signal: expect.any(AbortSignal),
      }),
    );
  });

  it("returns a typed HTTP error with the backend detail", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ detail: "Request rejected." }), {
          status: 403,
          headers: { "content-type": "application/json" },
        }),
      ),
    );

    await expect(apiRequest("/contacts")).rejects.toMatchObject({
      kind: "http",
      message: "Request rejected.",
      status: 403,
    } satisfies Partial<ApiError>);
  });

  it("reports request timeouts distinctly", async () => {
    vi.useFakeTimers();
    vi.stubGlobal(
      "fetch",
      vi.fn(
        (_input: RequestInfo | URL, init?: RequestInit) =>
          new Promise<Response>((_resolve, reject) => {
            init?.signal?.addEventListener(
              "abort",
              () => reject(new DOMException("Aborted", "AbortError")),
              { once: true },
            );
          }),
      ),
    );

    const result = apiRequest("/contacts", { timeoutMs: 25 });
    const assertion = expect(result).rejects.toMatchObject({
      kind: "timeout",
      message: "Request timed out after 25 ms.",
    });

    await vi.advanceTimersByTimeAsync(25);
    await assertion;
  });
});
