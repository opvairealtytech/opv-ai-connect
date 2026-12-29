import { ApiError } from "@/lib/api/errors";
import { getApiBaseUrl } from "@/lib/config/env";

export interface ApiRequestOptions extends Omit<RequestInit, "signal"> {
  signal?: AbortSignal | null;
  timeoutMs?: number;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

async function readResponseBody(response: Response): Promise<unknown> {
  const text = await response.text();

  if (!text) {
    return undefined;
  }

  const contentType = response.headers.get("content-type") ?? "";

  if (!contentType.includes("json")) {
    return text;
  }

  try {
    return JSON.parse(text) as unknown;
  } catch (error) {
    if (error instanceof SyntaxError) {
      throw new ApiError("The API returned invalid JSON.", {
        kind: "invalid_response",
        status: response.status,
      });
    }

    throw error;
  }
}

function getHttpErrorMessage(
  body: unknown,
  statusText: string,
  status: number,
): string {
  if (isRecord(body) && typeof body.detail === "string" && body.detail.trim()) {
    return body.detail;
  }

  return statusText || `Request failed with status ${status}.`;
}

export async function apiRequest<T>(
  path: string,
  options: ApiRequestOptions = {},
): Promise<T> {
  const { signal, timeoutMs = 10_000, ...requestOptions } = options;

  if (
    !path.trim() ||
    /^[a-z][a-z\d+.-]*:/i.test(path) ||
    path.startsWith("//")
  ) {
    throw new TypeError("API request path must be a non-empty relative path.");
  }

  if (!Number.isFinite(timeoutMs) || timeoutMs <= 0) {
    throw new RangeError("timeoutMs must be a positive finite number.");
  }

  const controller = new AbortController();
  let timedOut = false;
  const relayAbort = () => controller.abort(signal?.reason);

  if (signal?.aborted) {
    relayAbort();
  } else {
    signal?.addEventListener("abort", relayAbort, { once: true });
  }

  const timeoutId = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  try {
    const headers = new Headers(requestOptions.headers);
    if (!headers.has("Accept")) {
      headers.set("Accept", "application/json");
    }

    const response = await fetch(
      `${getApiBaseUrl()}/${path.replace(/^\/+/, "")}`,
      {
        ...requestOptions,
        headers,
        signal: controller.signal,
      },
    );

    const body =
      response.status === 204 ? undefined : await readResponseBody(response);

    if (!response.ok) {
      throw new ApiError(
        getHttpErrorMessage(body, response.statusText, response.status),
        {
          kind: "http",
          status: response.status,
          body,
        },
      );
    }

    return body as T;
  } catch (error) {
    if (error instanceof ApiError) {
      throw error;
    }

    if (timedOut) {
      throw new ApiError(`Request timed out after ${timeoutMs} ms.`, {
        kind: "timeout",
      });
    }

    if (signal?.aborted) {
      throw new ApiError("Request was cancelled.", { kind: "aborted" });
    }

    if (error instanceof SyntaxError) {
      throw new ApiError("The API returned an invalid response.", {
        kind: "invalid_response",
      });
    }

    throw new ApiError(
      error instanceof Error
        ? `Network request failed: ${error.message}`
        : "Network request failed.",
      { kind: "network" },
    );
  } finally {
    clearTimeout(timeoutId);
    signal?.removeEventListener("abort", relayAbort);
  }
}
