import { ApiError } from "@/lib/api/errors";

export function getApiBaseUrl(): string {
  const configuredUrl = process.env.NEXT_PUBLIC_API_BASE_URL?.trim();

  if (!configuredUrl) {
    throw new ApiError("NEXT_PUBLIC_API_BASE_URL must be configured.", {
      kind: "configuration",
    });
  }

  let apiUrl: URL;

  try {
    apiUrl = new URL(configuredUrl);
  } catch {
    throw new ApiError("NEXT_PUBLIC_API_BASE_URL must be a valid URL.", {
      kind: "configuration",
    });
  }

  if (apiUrl.protocol !== "http:" && apiUrl.protocol !== "https:") {
    throw new ApiError("NEXT_PUBLIC_API_BASE_URL must use HTTP or HTTPS.", {
      kind: "configuration",
    });
  }

  return apiUrl.toString().replace(/\/+$/, "");
}
