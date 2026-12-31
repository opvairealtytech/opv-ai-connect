import axios, { AxiosError, type AxiosRequestConfig } from "axios";
import { ApiError } from "@/lib/api/errors";
import { getApiBaseUrl } from "@/lib/config/env";

export type OtpChannel = "email" | "phone";

export type RegistrationRequest = {
  email: string;
  first_name: string;
  last_name: string;
  country_code: string;
  company_website: string;
  marketing_consent: boolean;
  terms_accepted: true;
};

export type AuthTokenResponse = {
  access_token: string;
  token_type: "Bearer";
  expires_in: number;
  onboarding_status: string;
  csrf_token: string | null;
};

export type CurrentUser = {
  id: string;
  email: string;
  full_name: string;
  phone_number: string | null;
  onboarding_status: string;
};

export type AuthUser = {
  id: string;
  email: string;
  displayName: string;
  phoneNumber: string | null;
  onboardingStatus: string;
};

export const authClient = axios.create({
  timeout: 10_000,
  withCredentials: true,
});

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function invalidResponse(): ApiError {
  return new ApiError(
    "The authentication service returned an invalid response.",
    {
      kind: "invalid_response",
    },
  );
}

function parseAuthTokenResponse(value: unknown): AuthTokenResponse {
  if (
    !isRecord(value) ||
    typeof value.access_token !== "string" ||
    value.access_token.length === 0 ||
    value.token_type !== "Bearer" ||
    typeof value.expires_in !== "number" ||
    !Number.isFinite(value.expires_in) ||
    typeof value.onboarding_status !== "string" ||
    (value.csrf_token !== null && typeof value.csrf_token !== "string")
  ) {
    throw invalidResponse();
  }

  return {
    access_token: value.access_token,
    token_type: value.token_type,
    expires_in: value.expires_in,
    onboarding_status: value.onboarding_status,
    csrf_token: value.csrf_token,
  };
}

function parseCurrentUser(value: unknown): CurrentUser {
  if (
    !isRecord(value) ||
    typeof value.id !== "string" ||
    typeof value.email !== "string" ||
    typeof value.full_name !== "string" ||
    (value.phone_number !== null && typeof value.phone_number !== "string") ||
    typeof value.onboarding_status !== "string"
  ) {
    throw invalidResponse();
  }

  return {
    id: value.id,
    email: value.email,
    full_name: value.full_name,
    phone_number: value.phone_number,
    onboarding_status: value.onboarding_status,
  };
}

function errorMessage(error: unknown): string {
  if (axios.isAxiosError(error)) {
    const body: unknown = error.response?.data;
    if (isRecord(body)) {
      if (typeof body.detail === "string") return body.detail;
      if (isRecord(body.error) && typeof body.error.message === "string") {
        return body.error.message;
      }
    }

    return error.message || "The authentication request failed.";
  }

  return error instanceof Error
    ? error.message
    : "The authentication request failed.";
}

async function request<T>(
  method: "get" | "post",
  path: string,
  config: AxiosRequestConfig = {},
): Promise<T> {
  try {
    const response =
      method === "get"
        ? await authClient.get<T>(path, {
            ...config,
            baseURL: getApiBaseUrl(),
          })
        : await authClient.post<T>(path, config.data, {
            ...config,
            baseURL: getApiBaseUrl(),
          });
    return response.data;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    const status = axios.isAxiosError(error)
      ? error.response?.status
      : undefined;
    const body = axios.isAxiosError(error) ? error.response?.data : undefined;
    throw new ApiError(errorMessage(error), {
      kind: status ? "http" : "network",
      status,
      body,
    });
  }
}

async function requestOtp(
  path: string,
  payload: Record<string, unknown>,
  accessToken?: string,
): Promise<string> {
  const response: unknown = await request("post", path, {
    data: payload,
    headers: accessToken ? { Authorization: `Bearer ${accessToken}` } : {},
  });

  if (
    !isRecord(response) ||
    response.status !== "accepted" ||
    typeof response.challenge_id !== "string" ||
    response.challenge_id.length === 0
  ) {
    throw new ApiError("The service did not return a verification challenge.", {
      kind: "invalid_response",
    });
  }

  return response.challenge_id;
}

export async function requestLoginOtp(
  channel: OtpChannel,
  value: string,
): Promise<string | null> {
  const payload =
    channel === "email"
      ? { channel, email: value }
      : { channel, phone_number: value };
  const response: unknown = await request("post", "/auth/login/request-otp", {
    data: payload,
  });

  if (!isRecord(response) || response.status !== "accepted") {
    throw invalidResponse();
  }
  if (response.challenge_id === null) return null;
  if (
    typeof response.challenge_id !== "string" ||
    response.challenge_id.length === 0
  ) {
    throw invalidResponse();
  }

  return response.challenge_id;
}

async function ensureCsrfToken(
  token: AuthTokenResponse,
): Promise<AuthTokenResponse> {
  if (token.csrf_token) return token;
  const csrf = await bootstrapCsrf();
  return { ...token, csrf_token: csrf.csrf_token };
}

export function requestRegistrationOtp(payload: RegistrationRequest) {
  return requestOtp("/auth/register/request-otp", payload);
}

export async function checkRegistrationEmail(email: string): Promise<boolean> {
  const response: unknown = await request(
    "post",
    "/auth/register/check-email",
    {
      data: { email },
    },
  );
  if (!isRecord(response) || typeof response.eligible !== "boolean") {
    throw invalidResponse();
  }
  return response.eligible;
}

export function requestRegistrationPhoneOtp(
  accessToken: string,
  countryCode: string,
  phoneNumber: string,
) {
  return requestOtp(
    "/auth/register/request-otp",
    {
      channel: "phone",
      country_code: countryCode,
      phone_number: phoneNumber,
    },
    accessToken,
  );
}

export function verifyRegistrationOtp(
  challengeId: string,
  code: string,
  accessToken?: string,
) {
  return request<unknown>("post", "/auth/register/verify-otp", {
    data: { challenge_id: challengeId, code },
    headers: accessToken ? { Authorization: `Bearer ${accessToken}` } : {},
  })
    .then(parseAuthTokenResponse)
    .then(ensureCsrfToken);
}

export function changeRegistrationEmail(challengeId: string, email: string) {
  return requestOtp("/auth/register/change-email", {
    challenge_id: challengeId,
    email,
  });
}

export function changeRegistrationPhone(
  accessToken: string,
  countryCode: string,
  phoneNumber: string,
) {
  return requestOtp(
    "/auth/register/change-phone",
    {
      country_code: countryCode,
      phone_number: phoneNumber,
    },
    accessToken,
  );
}

export type RegistrationStatus = {
  onboarding_status: string;
  email_verified: boolean;
  phone_verified: boolean;
  email_challenge_id: string | null;
  phone_challenge_id: string | null;
};

export function getRegistrationStatus(
  accessToken: string,
): Promise<RegistrationStatus> {
  return request<unknown>("get", "/auth/register/status", {
    headers: { Authorization: `Bearer ${accessToken}` },
  }).then((value) => {
    if (
      !isRecord(value) ||
      typeof value.onboarding_status !== "string" ||
      typeof value.email_verified !== "boolean" ||
      typeof value.phone_verified !== "boolean"
    ) {
      throw invalidResponse();
    }
    return value as unknown as RegistrationStatus;
  });
}

export function verifyLoginOtp(challengeId: string, code: string) {
  return request<unknown>("post", "/auth/login/verify-otp", {
    data: { challenge_id: challengeId, code },
  })
    .then(parseAuthTokenResponse)
    .then(ensureCsrfToken);
}

export function getCurrentUser(accessToken: string) {
  return request<unknown>("get", "/auth/me", {
    headers: { Authorization: `Bearer ${accessToken}` },
  }).then(parseCurrentUser);
}

export function bootstrapCsrf() {
  return request<unknown>("post", "/auth/csrf").then((value) => {
    if (!isRecord(value) || typeof value.csrf_token !== "string") {
      throw invalidResponse();
    }

    return { csrf_token: value.csrf_token };
  });
}

export function refreshSession(csrfToken: string) {
  return request<unknown>("post", "/auth/refresh", {
    headers: { "X-CSRF-Token": csrfToken },
  })
    .then(parseAuthTokenResponse)
    .then(ensureCsrfToken);
}

export function logoutSession(accessToken: string, csrfToken: string) {
  return request<void>("post", "/auth/logout", {
    headers: {
      Authorization: `Bearer ${accessToken}`,
      "X-CSRF-Token": csrfToken,
    },
  });
}

export function toAuthUser(user: CurrentUser): AuthUser {
  return {
    id: user.id,
    email: user.email,
    displayName: user.full_name,
    phoneNumber: user.phone_number,
    onboardingStatus: user.onboarding_status,
  };
}

export function isUnauthorized(error: unknown): boolean {
  return (
    (error instanceof ApiError && error.status === 401) ||
    (error instanceof AxiosError && error.response?.status === 401)
  );
}
