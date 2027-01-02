import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  authClient,
  bootstrapCsrf,
  changeRegistrationEmail,
  changeRegistrationPhone,
  checkRegistrationEmail,
  getCurrentUser,
  logoutAllSessions,
  logoutSession,
  refreshSession,
  requestLoginOtp,
  requestRegistrationPhoneOtp,
  resendRegistrationOtp,
  resumeRegistration,
  startRegistration,
  updateRegistrationDetails,
  verifyLoginOtp,
  verifyRegistrationEmailOtp,
  verifyRegistrationPhoneOtp,
} from "@/features/auth/auth-api";

beforeEach(() => {
  vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", "http://localhost:8000/api/v1");
  vi.restoreAllMocks();
});

describe("authentication API client", () => {
  it("checks email eligibility and starts registration", async () => {
    const post = vi
      .spyOn(authClient, "post")
      .mockResolvedValueOnce({ data: { eligible: true } } as never)
      .mockResolvedValueOnce({
        data: {
          status: "accepted",
          challenge_id: "email-ch-1",
          channel: "email",
          expires_in: 300,
          resend_available_in: 60,
        },
      } as never);

    await expect(checkRegistrationEmail("casey@example.org")).resolves.toEqual({
      eligible: true,
      message: undefined,
    });

    const challenge = await startRegistration({
      email: "casey@example.org",
      first_name: "Casey",
      last_name: "Customer",
      country_code: "GB",
      company_website: "https://example.org",
      marketing_consent: false,
      terms_accepted: true,
    });
    expect(challenge.challenge_id).toBe("email-ch-1");
    expect(authClient.defaults.withCredentials).toBe(true);
    expect(post).toHaveBeenLastCalledWith(
      "/auth/register/start",
      expect.objectContaining({
        email: "casey@example.org",
        terms_accepted: true,
      }),
      expect.objectContaining({ baseURL: "http://localhost:8000/api/v1" }),
    );
  });

  it("supports registration resume, detail edit, email/phone changes, and completion", async () => {
    vi.spyOn(authClient, "get").mockResolvedValueOnce({
      data: {
        step: "phone",
        email: "casey@example.org",
        first_name: "Casey",
        last_name: "Customer",
        country_code: "IN",
        company_website: "https://example.org",
        marketing_consent: false,
        email_verified: true,
        phone_number: null,
        phone_verified: false,
        email_challenge_id: null,
        phone_challenge_id: null,
        resend_available_in: 0,
      },
    } as never);
    const draft = await resumeRegistration();
    expect(draft.step).toBe("phone");

    const put = vi
      .spyOn(authClient, "put")
      .mockResolvedValueOnce({ data: { email_verified: true } } as never);
    await expect(
      updateRegistrationDetails({
        first_name: "Casey",
        last_name: "Updated",
        country_code: "IN",
        company_website: "https://example.org",
        marketing_consent: true,
      }),
    ).resolves.toEqual({ email_verified: true });
    expect(put).toHaveBeenCalledWith(
      "/auth/register/details",
      expect.any(Object),
      expect.any(Object),
    );

    const post = vi
      .spyOn(authClient, "post")
      .mockResolvedValueOnce({
        data: { email_verified: true },
      } as never)
      .mockResolvedValueOnce({
        data: {
          status: "accepted",
          challenge_id: "email-ch-2",
          channel: "email",
          expires_in: 300,
          resend_available_in: 60,
        },
      } as never)
      .mockResolvedValueOnce({
        data: {
          status: "accepted",
          challenge_id: "phone-ch-1",
          channel: "phone",
          expires_in: 300,
          resend_available_in: 60,
        },
      } as never)
      .mockResolvedValueOnce({
        data: {
          status: "accepted",
          challenge_id: "phone-ch-2",
          channel: "phone",
          expires_in: 300,
          resend_available_in: 60,
        },
      } as never)
      .mockResolvedValueOnce({
        data: {
          status: "accepted",
          challenge_id: "phone-ch-2",
          channel: "phone",
          expires_in: 300,
          resend_available_in: 60,
        },
      } as never)
      .mockResolvedValueOnce({
        data: {
          access_token: "access-1",
          token_type: "Bearer",
          expires_in: 600,
          csrf_token: "csrf-1",
        },
      } as never);

    await verifyRegistrationEmailOtp("email-ch-1", "123456");
    await changeRegistrationEmail("new@example.org");
    await requestRegistrationPhoneOtp("IN", "9876543210");
    await changeRegistrationPhone("IN", "9876543211");
    await resendRegistrationOtp("phone");
    const tokens = await verifyRegistrationPhoneOtp("phone-ch-2", "654321");
    expect(tokens.access_token).toBe("access-1");
    expect(post).toHaveBeenCalledTimes(6);
  });

  it("handles login, refresh, profile, logout, and backend error messages", async () => {
    const post = vi
      .spyOn(authClient, "post")
      .mockResolvedValueOnce({
        data: {
          status: "accepted",
          challenge_id: "login-ch-1",
          channel: "phone",
          expires_in: 300,
          resend_available_in: 60,
        },
      } as never)
      .mockResolvedValueOnce({
        data: {
          access_token: "access-2",
          token_type: "Bearer",
          expires_in: 600,
          csrf_token: "csrf-2",
        },
      } as never)
      .mockResolvedValueOnce({ data: { csrf_token: "csrf-3" } } as never)
      .mockResolvedValueOnce({
        data: {
          access_token: "access-3",
          token_type: "Bearer",
          expires_in: 600,
          csrf_token: "csrf-4",
        },
      } as never)
      .mockResolvedValueOnce({ data: undefined } as never)
      .mockResolvedValueOnce({ data: undefined } as never);

    const loginCh = await requestLoginOtp("phone", "+919876543210");
    expect(loginCh.challenge_id).toBe("login-ch-1");
    const loginTokens = await verifyLoginOtp("login-ch-1", "123456");
    expect(loginTokens.access_token).toBe("access-2");
    await expect(bootstrapCsrf()).resolves.toEqual({ csrf_token: "csrf-3" });
    await expect(refreshSession("csrf-3")).resolves.toMatchObject({
      access_token: "access-3",
    });
    await logoutSession("access-3", "csrf-4");
    await logoutAllSessions("access-3", "csrf-4");
    expect(post).toHaveBeenCalledTimes(6);

    vi.spyOn(authClient, "get").mockResolvedValueOnce({
      data: {
        id: "u1",
        email: "u1@example.com",
        first_name: "U",
        last_name: "One",
        full_name: "U One",
        phone_number: "+919876543210",
        country_code: "IN",
        company_website: "https://example.com",
        marketing_consent: false,
        email_verified: true,
        phone_verified: true,
        status: "active",
        created_at: "2026-12-31T00:00:00Z",
        recent_auth_valid_until: null,
      },
    } as never);
    const me = await getCurrentUser("access-3");
    expect(me.full_name).toBe("U One");

    vi.spyOn(authClient, "post").mockRejectedValueOnce({
      isAxiosError: true,
      message: "Request failed",
      response: {
        status: 409,
        data: {
          detail: "This email already exists. Use another email or log in.",
        },
      },
    });
    await expect(checkRegistrationEmail("dup@example.com")).rejects.toThrow(
      "This email already exists. Use another email or log in.",
    );
  });
});
