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

export type RegistrationUpdateDetailsRequest = {
  first_name: string;
  last_name: string;
  country_code: string;
  company_website: string;
  marketing_consent: boolean;
};

export type OtpChallengeResponse = {
  status: "accepted";
  challenge_id: string;
  channel: OtpChannel;
  expires_in: number;
  resend_available_in: number;
};

export type RegistrationResume = {
  step: "email-code" | "phone" | "phone-code";
  email: string;
  first_name: string;
  last_name: string;
  country_code: string;
  company_website: string;
  marketing_consent: boolean;
  email_verified: boolean;
  phone_number: string | null;
  phone_verified: boolean;
  email_challenge_id: string | null;
  phone_challenge_id: string | null;
  resend_available_in: number;
};

export type AuthTokenResponse = {
  access_token: string;
  token_type: "Bearer";
  expires_in: number;
  csrf_token: string | null;
};

export type UserProfile = {
  id: string;
  email: string;
  first_name: string;
  last_name: string;
  full_name: string;
  phone_number: string;
  country_code: string;
  company_website: string;
  marketing_consent: boolean;
  email_verified: boolean;
  phone_verified: boolean;
  status: string;
  created_at: string;
  recent_auth_valid_until: string | null;
};

export type AuthUser = {
  id: string;
  email: string;
  firstName: string;
  lastName: string;
  displayName: string;
  phoneNumber: string;
  countryCode: string;
  companyWebsite: string;
  marketingConsent: boolean;
  recentAuthValidUntil: string | null;
  onboardingStatus: "completed";
};

export type SessionItem = {
  id: string;
  device_label: string;
  created_at: string;
  last_seen_at: string;
  expires_at: string;
  is_current: boolean;
};

export type LoginHistoryItem = {
  id: string;
  event_type: string;
  outcome: string;
  channel: string | null;
  device_label: string | null;
  detail: string | null;
  created_at: string;
};

export type ContactChangeChallengeResponse = {
  status: "accepted";
  request_id: string;
  challenge_id: string;
  channel: OtpChannel;
  expires_in: number;
  resend_available_in: number;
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
    { kind: "invalid_response" },
  );
}

function extractErrorMessage(error: unknown): string {
  if (axios.isAxiosError(error)) {
    const body: unknown = error.response?.data;
    if (isRecord(body)) {
      if (typeof body.detail === "string" && body.detail.trim()) {
        return body.detail;
      }
      if (Array.isArray(body.detail) && body.detail.length > 0) {
        const first = body.detail[0];
        if (isRecord(first) && typeof first.msg === "string") {
          return first.msg.replace(/^Value error,\s*/i, "");
        }
      }
    }
    if (error.response?.status === 429) {
      return "Too many requests. Please wait before trying again.";
    }
    return error.message || "The authentication request failed.";
  }
  return error instanceof Error
    ? error.message
    : "The authentication request failed.";
}

async function request<T>(
  method: "get" | "post" | "put",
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
        : method === "put"
          ? await authClient.put<T>(path, config.data, {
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
    throw new ApiError(extractErrorMessage(error), {
      kind: status ? "http" : "network",
      status,
      body,
    });
  }
}

function parseOtpChallenge(value: unknown): OtpChallengeResponse {
  if (
    !isRecord(value) ||
    value.status !== "accepted" ||
    typeof value.challenge_id !== "string" ||
    (value.channel !== "email" && value.channel !== "phone") ||
    typeof value.expires_in !== "number" ||
    typeof value.resend_available_in !== "number"
  ) {
    throw invalidResponse();
  }
  return {
    status: "accepted",
    challenge_id: value.challenge_id,
    channel: value.channel,
    expires_in: value.expires_in,
    resend_available_in: value.resend_available_in,
  };
}

function parseAuthTokenResponse(value: unknown): AuthTokenResponse {
  if (
    !isRecord(value) ||
    typeof value.access_token !== "string" ||
    value.access_token.length === 0 ||
    value.token_type !== "Bearer" ||
    typeof value.expires_in !== "number" ||
    (value.csrf_token !== null &&
      value.csrf_token !== undefined &&
      typeof value.csrf_token !== "string")
  ) {
    throw invalidResponse();
  }
  return {
    access_token: value.access_token,
    token_type: "Bearer",
    expires_in: value.expires_in,
    csrf_token: value.csrf_token ?? null,
  };
}

function parseUserProfile(value: unknown): UserProfile {
  if (
    !isRecord(value) ||
    typeof value.id !== "string" ||
    typeof value.email !== "string" ||
    typeof value.first_name !== "string" ||
    typeof value.last_name !== "string" ||
    typeof value.full_name !== "string" ||
    typeof value.phone_number !== "string" ||
    typeof value.country_code !== "string" ||
    typeof value.company_website !== "string" ||
    typeof value.marketing_consent !== "boolean"
  ) {
    throw invalidResponse();
  }
  return {
    id: value.id,
    email: value.email,
    first_name: value.first_name,
    last_name: value.last_name,
    full_name: value.full_name,
    phone_number: value.phone_number,
    country_code: value.country_code,
    company_website: value.company_website,
    marketing_consent: value.marketing_consent,
    email_verified: Boolean(value.email_verified),
    phone_verified: Boolean(value.phone_verified),
    status: typeof value.status === "string" ? value.status : "active",
    created_at:
      typeof value.created_at === "string" ? value.created_at : "",
    recent_auth_valid_until:
      typeof value.recent_auth_valid_until === "string"
        ? value.recent_auth_valid_until
        : null,
  };
}

async function ensureCsrfToken(
  token: AuthTokenResponse,
): Promise<AuthTokenResponse> {
  if (token.csrf_token) return token;
  const csrf = await bootstrapCsrf();
  return { ...token, csrf_token: csrf.csrf_token };
}

// ---------------------------------------------------------------------------
// Registration
// ---------------------------------------------------------------------------

export async function checkRegistrationEmail(
  email: string,
): Promise<{ eligible: boolean; message?: string }> {
  const response = await request<unknown>("post", "/auth/register/check-email", {
    data: { email },
  });
  if (!isRecord(response) || typeof response.eligible !== "boolean") {
    throw invalidResponse();
  }
  return {
    eligible: response.eligible,
    message:
      typeof response.message === "string" ? response.message : undefined,
  };
}

export async function startRegistration(
  payload: RegistrationRequest,
): Promise<OtpChallengeResponse> {
  const res = await request<unknown>("post", "/auth/register/start", {
    data: payload,
  });
  return parseOtpChallenge(res);
}

export async function resumeRegistration(): Promise<RegistrationResume> {
  const result = await request<unknown>("get", "/auth/register/resume");
  if (
    !isRecord(result) ||
    (result.step !== "email-code" &&
      result.step !== "phone" &&
      result.step !== "phone-code") ||
    typeof result.email !== "string" ||
    typeof result.first_name !== "string" ||
    typeof result.last_name !== "string" ||
    typeof result.country_code !== "string" ||
    typeof result.company_website !== "string" ||
    typeof result.marketing_consent !== "boolean" ||
    typeof result.email_verified !== "boolean" ||
    typeof result.phone_verified !== "boolean"
  ) {
    throw invalidResponse();
  }
  return {
    step: result.step,
    email: result.email,
    first_name: result.first_name,
    last_name: result.last_name,
    country_code: result.country_code,
    company_website: result.company_website,
    marketing_consent: result.marketing_consent,
    email_verified: result.email_verified,
    phone_number:
      typeof result.phone_number === "string" ? result.phone_number : null,
    phone_verified: result.phone_verified,
    email_challenge_id:
      typeof result.email_challenge_id === "string"
        ? result.email_challenge_id
        : null,
    phone_challenge_id:
      typeof result.phone_challenge_id === "string"
        ? result.phone_challenge_id
        : null,
    resend_available_in:
      typeof result.resend_available_in === "number"
        ? result.resend_available_in
        : 0,
  };
}

export async function verifyRegistrationEmailOtp(
  challengeId: string,
  code: string,
): Promise<{ email_verified: boolean }> {
  const res = await request<unknown>("post", "/auth/register/verify-email", {
    data: { challenge_id: challengeId, code },
  });
  if (!isRecord(res) || typeof res.email_verified !== "boolean") {
    throw invalidResponse();
  }
  return { email_verified: res.email_verified };
}

export async function updateRegistrationDetails(
  payload: RegistrationUpdateDetailsRequest,
): Promise<{ email_verified: boolean }> {
  const res = await request<unknown>("put", "/auth/register/details", {
    data: payload,
  });
  if (!isRecord(res) || typeof res.email_verified !== "boolean") {
    throw invalidResponse();
  }
  return { email_verified: res.email_verified };
}

export async function changeRegistrationEmail(
  email: string,
): Promise<OtpChallengeResponse> {
  const res = await request<unknown>("post", "/auth/register/change-email", {
    data: { email },
  });
  return parseOtpChallenge(res);
}

export async function requestRegistrationPhoneOtp(
  countryCode: string,
  phoneNumber: string,
): Promise<OtpChallengeResponse> {
  const res = await request<unknown>("post", "/auth/register/phone", {
    data: { country_code: countryCode, phone_number: phoneNumber },
  });
  return parseOtpChallenge(res);
}

export async function changeRegistrationPhone(
  countryCode: string,
  phoneNumber: string,
): Promise<OtpChallengeResponse> {
  const res = await request<unknown>("post", "/auth/register/change-phone", {
    data: { country_code: countryCode, phone_number: phoneNumber },
  });
  return parseOtpChallenge(res);
}

export async function resendRegistrationOtp(
  channel: OtpChannel,
): Promise<OtpChallengeResponse> {
  const res = await request<unknown>("post", "/auth/register/resend", {
    data: { channel },
  });
  return parseOtpChallenge(res);
}

export function verifyRegistrationPhoneOtp(
  challengeId: string,
  code: string,
): Promise<AuthTokenResponse> {
  return request<unknown>("post", "/auth/register/verify-phone", {
    data: { challenge_id: challengeId, code },
  })
    .then(parseAuthTokenResponse)
    .then(ensureCsrfToken);
}

// ---------------------------------------------------------------------------
// Login & Sessions
// ---------------------------------------------------------------------------

export async function requestLoginOtp(
  channel: OtpChannel,
  value: string,
  countryCode?: string,
): Promise<OtpChallengeResponse> {
  const payload =
    channel === "email"
      ? { channel, email: value }
      : { channel, phone_number: value, country_code: countryCode };
  const res = await request<unknown>("post", "/auth/login/request-otp", {
    data: payload,
  });
  return parseOtpChallenge(res);
}

export function verifyLoginOtp(
  challengeId: string,
  code: string,
): Promise<AuthTokenResponse> {
  return request<unknown>("post", "/auth/login/verify-otp", {
    data: { challenge_id: challengeId, code },
  })
    .then(parseAuthTokenResponse)
    .then(ensureCsrfToken);
}

export function getCurrentUser(accessToken: string): Promise<UserProfile> {
  return request<unknown>("get", "/auth/me", {
    headers: { Authorization: `Bearer ${accessToken}` },
  }).then(parseUserProfile);
}

export function updateProfile(
  accessToken: string,
  payload: RegistrationUpdateDetailsRequest,
): Promise<UserProfile> {
  return request<unknown>("put", "/auth/me", {
    data: payload,
    headers: { Authorization: `Bearer ${accessToken}` },
  }).then(parseUserProfile);
}

export function bootstrapCsrf(): Promise<{ csrf_token: string }> {
  return request<unknown>("post", "/auth/csrf").then((value) => {
    if (!isRecord(value) || typeof value.csrf_token !== "string") {
      throw invalidResponse();
    }
    return { csrf_token: value.csrf_token };
  });
}

export function refreshSession(csrfToken: string): Promise<AuthTokenResponse> {
  return request<unknown>("post", "/auth/refresh", {
    headers: { "X-CSRF-Token": csrfToken },
  })
    .then(parseAuthTokenResponse)
    .then(ensureCsrfToken);
}

export function logoutSession(
  accessToken: string,
  csrfToken: string,
): Promise<void> {
  return request<void>("post", "/auth/logout", {
    headers: {
      Authorization: `Bearer ${accessToken}`,
      "X-CSRF-Token": csrfToken,
    },
  });
}

export function logoutAllSessions(
  accessToken: string,
  csrfToken: string,
): Promise<void> {
  return request<void>("post", "/auth/logout-all", {
    headers: {
      Authorization: `Bearer ${accessToken}`,
      "X-CSRF-Token": csrfToken,
    },
  });
}

export function listSessions(accessToken: string): Promise<SessionItem[]> {
  return request<SessionItem[]>("get", "/auth/sessions", {
    headers: { Authorization: `Bearer ${accessToken}` },
  });
}

export function revokeSession(
  accessToken: string,
  sessionId: string,
): Promise<void> {
  return request<void>("post", `/auth/sessions/${sessionId}/revoke`, {
    headers: { Authorization: `Bearer ${accessToken}` },
  });
}

export function listLoginHistory(
  accessToken: string,
): Promise<LoginHistoryItem[]> {
  return request<LoginHistoryItem[]>("get", "/auth/login-history", {
    headers: { Authorization: `Bearer ${accessToken}` },
  });
}

export async function requestStepUpOtp(
  accessToken: string,
  channel: OtpChannel,
): Promise<OtpChallengeResponse> {
  const res = await request<unknown>("post", "/auth/step-up/request-otp", {
    data: { channel },
    headers: { Authorization: `Bearer ${accessToken}` },
  });
  return parseOtpChallenge(res);
}

export async function verifyStepUpOtp(
  accessToken: string,
  challengeId: string,
  code: string,
): Promise<{ recent_auth_valid_until: string }> {
  const res = await request<unknown>("post", "/auth/step-up/verify-otp", {
    data: { challenge_id: challengeId, code },
    headers: { Authorization: `Bearer ${accessToken}` },
  });
  if (
    !isRecord(res) ||
    typeof res.recent_auth_valid_until !== "string"
  ) {
    throw invalidResponse();
  }
  return { recent_auth_valid_until: res.recent_auth_valid_until };
}

export async function requestContactChange(
  accessToken: string,
  payload:
    | { channel: "email"; new_email: string }
    | { channel: "phone"; country_code: string; new_phone_number: string },
): Promise<ContactChangeChallengeResponse> {
  const res = await request<unknown>("post", "/auth/contact-change/request", {
    data: payload,
    headers: { Authorization: `Bearer ${accessToken}` },
  });
  if (
    !isRecord(res) ||
    res.status !== "accepted" ||
    typeof res.request_id !== "string" ||
    typeof res.challenge_id !== "string" ||
    (res.channel !== "email" && res.channel !== "phone") ||
    typeof res.expires_in !== "number" ||
    typeof res.resend_available_in !== "number"
  ) {
    throw invalidResponse();
  }
  return {
    status: "accepted",
    request_id: res.request_id,
    challenge_id: res.challenge_id,
    channel: res.channel,
    expires_in: res.expires_in,
    resend_available_in: res.resend_available_in,
  };
}

export function verifyContactChange(
  accessToken: string,
  requestId: string,
  challengeId: string,
  code: string,
): Promise<UserProfile> {
  return request<unknown>("post", "/auth/contact-change/verify", {
    data: { request_id: requestId, challenge_id: challengeId, code },
    headers: { Authorization: `Bearer ${accessToken}` },
  }).then(parseUserProfile);
}

export function toAuthUser(profile: UserProfile): AuthUser {
  return {
    id: profile.id,
    email: profile.email,
    firstName: profile.first_name,
    lastName: profile.last_name,
    displayName: profile.full_name,
    phoneNumber: profile.phone_number,
    countryCode: profile.country_code,
    companyWebsite: profile.company_website,
    marketingConsent: profile.marketing_consent,
    recentAuthValidUntil: profile.recent_auth_valid_until,
    onboardingStatus: "completed",
  };
}

export function isUnauthorized(error: unknown): boolean {
  return (
    (error instanceof ApiError && error.status === 401) ||
    (error instanceof AxiosError && error.response?.status === 401)
  );
}
