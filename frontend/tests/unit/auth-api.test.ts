import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  authClient,
  bootstrapCsrf,
  getCurrentUser,
  logoutSession,
  requestLoginOtp,
  requestRegistrationOtp,
  requestRegistrationPhoneOtp,
  refreshSession,
  verifyLoginOtp,
  verifyRegistrationOtp,
} from "@/features/auth/auth-api";
import { ApiError } from "@/lib/api/errors";

beforeEach(() => {
  vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", "http://localhost:8000/api/v1");
  vi.restoreAllMocks();
});

describe("authentication API client", () => {
  it("submits backend registration fields with credentialed Axios requests", async () => {
    const post = vi.spyOn(authClient, "post").mockResolvedValue({
      data: { status: "accepted", challenge_id: "opaque-email-id" },
    } as never);

    await expect(
      requestRegistrationOtp({
        email: "casey@example.org",
        first_name: "Casey",
        last_name: "Customer",
        country_code: "GB",
        company_website: "https://example.org",
        marketing_consent: false,
        terms_accepted: true,
      }),
    ).resolves.toBe("opaque-email-id");

    expect(authClient.defaults.withCredentials).toBe(true);
    expect(post).toHaveBeenCalledWith(
      "/auth/register/request-otp",
      expect.objectContaining({
        email: "casey@example.org",
        terms_accepted: true,
      }),
      expect.objectContaining({
        baseURL: "http://localhost:8000/api/v1",
      }),
    );
  });

  it("sends phone verification requests and tokens with the registration bearer", async () => {
    const post = vi.spyOn(authClient, "post").mockResolvedValue({
      data: { status: "accepted", challenge_id: "opaque-phone-id" },
    } as never);

    await requestRegistrationPhoneOtp(
      "registration-token",
      "GB",
      "+447700900123",
    );
    expect(post).toHaveBeenCalledWith(
      "/auth/register/request-otp",
      {
        channel: "phone",
        country_code: "GB",
        phone_number: "+447700900123",
      },
      expect.objectContaining({
        headers: { Authorization: "Bearer registration-token" },
      }),
    );

    post.mockResolvedValueOnce({
      data: {
        access_token: "next-token",
        token_type: "Bearer",
        expires_in: 600,
        onboarding_status: "pending_onboarding",
        csrf_token: "csrf-value",
      },
    } as never);
    await verifyRegistrationOtp(
      "opaque-phone-id",
      "012345",
      "registration-token",
    );
    expect(post).toHaveBeenLastCalledWith(
      "/auth/register/verify-otp",
      { challenge_id: "opaque-phone-id", code: "012345" },
      expect.objectContaining({
        headers: { Authorization: "Bearer registration-token" },
      }),
    );
  });

  it("uses the channel-discriminated phone login request contract", async () => {
    const post = vi.spyOn(authClient, "post").mockResolvedValue({
      data: { status: "accepted", challenge_id: "opaque-login-id" },
    } as never);

    await requestLoginOtp("phone", "+447700900123");
    expect(post).toHaveBeenCalledWith(
      "/auth/login/request-otp",
      { channel: "phone", phone_number: "+447700900123" },
      expect.any(Object),
    );
  });

  it("surfaces the backend error envelope instead of hiding the message", async () => {
    const post = vi.spyOn(authClient, "post").mockRejectedValue({
      isAxiosError: true,
      message: "Request failed",
      response: {
        status: 422,
        data: {
          error: {
            message: "Invalid mobile number for country",
          },
        },
      },
    });

    await expect(requestLoginOtp("phone", "invalid")).rejects.toMatchObject({
      name: "ApiError",
      message: "Invalid mobile number for country",
      status: 422,
    } satisfies Partial<ApiError>);
    expect(post).toHaveBeenCalledOnce();
  });

  it("uses the cookie and CSRF contract for session recovery and logout", async () => {
    const post = vi.spyOn(authClient, "post").mockResolvedValue({
      data: { csrf_token: "csrf-cookie-value" },
    } as never);
    const get = vi.spyOn(authClient, "get").mockResolvedValue({
      data: {
        id: "user-1",
        email: "member@example.org",
        full_name: "Member One",
        phone_number: null,
        onboarding_status: "completed",
      },
    } as never);

    await bootstrapCsrf();
    expect(post).toHaveBeenLastCalledWith(
      "/auth/csrf",
      undefined,
      expect.objectContaining({ baseURL: "http://localhost:8000/api/v1" }),
    );

    post.mockResolvedValueOnce({
      data: {
        access_token: "refreshed-token",
        token_type: "Bearer",
        expires_in: 600,
        onboarding_status: "completed",
        csrf_token: "rotated-csrf",
      },
    } as never);
    await refreshSession("csrf-cookie-value");
    expect(post).toHaveBeenLastCalledWith(
      "/auth/refresh",
      undefined,
      expect.objectContaining({
        headers: { "X-CSRF-Token": "csrf-cookie-value" },
      }),
    );

    await getCurrentUser("refreshed-token");
    expect(get).toHaveBeenCalledWith(
      "/auth/me",
      expect.objectContaining({
        headers: { Authorization: "Bearer refreshed-token" },
      }),
    );

    await logoutSession("refreshed-token", "rotated-csrf");
    expect(post).toHaveBeenLastCalledWith(
      "/auth/logout",
      undefined,
      expect.objectContaining({
        headers: {
          Authorization: "Bearer refreshed-token",
          "X-CSRF-Token": "rotated-csrf",
        },
      }),
    );
    expect(authClient.defaults.withCredentials).toBe(true);
  });

  it("rejects malformed OTP and token responses", async () => {
    const post = vi.spyOn(authClient, "post").mockResolvedValue({
      data: { status: "accepted", challenge_id: null },
    } as never);
    await expect(
      requestRegistrationOtp({
        email: "member@example.org",
        first_name: "Member",
        last_name: "One",
        country_code: "GB",
        company_website: "https://example.org",
        marketing_consent: false,
        terms_accepted: true,
      }),
    ).rejects.toMatchObject({
      kind: "invalid_response",
    });

    post.mockResolvedValueOnce({
      data: { access_token: "", token_type: "Bearer" },
    } as never);
    await expect(verifyLoginOtp("opaque-id", "123456")).rejects.toMatchObject({
      kind: "invalid_response",
    });
  });

  it("preserves accepted login requests without a challenge to avoid account disclosure", async () => {
    const post = vi.spyOn(authClient, "post").mockResolvedValue({
      data: { status: "accepted", challenge_id: null },
    } as never);

    await expect(
      requestLoginOtp("email", "unknown@example.org"),
    ).resolves.toBeNull();
    expect(post).toHaveBeenCalledWith(
      "/auth/login/request-otp",
      { channel: "email", email: "unknown@example.org" },
      expect.any(Object),
    );
  });
});
