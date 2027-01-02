import {
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { Provider } from "react-redux";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AuthScreen } from "@/features/auth/auth-screen";
import { RegistrationWizard } from "@/features/auth/registration-wizard";
import { PrototypeDashboard } from "@/features/dashboard/prototype-dashboard";
import { makeStore } from "@/lib/redux/store";
import { setSession } from "@/lib/redux/auth-slice";

const { replace } = vi.hoisted(() => ({ replace: vi.fn() }));
const authApi = vi.hoisted(() => ({
  bootstrapCsrf: vi.fn(),
  changeRegistrationEmail: vi.fn(),
  changeRegistrationPhone: vi.fn(),
  checkRegistrationEmail: vi.fn(),
  getCurrentUser: vi.fn(),
  isUnauthorized: vi.fn(() => true),
  listLoginHistory: vi.fn(async () => []),
  listSessions: vi.fn(async () => []),
  logoutAllSessions: vi.fn(),
  logoutSession: vi.fn(),
  refreshSession: vi.fn(),
  requestLoginOtp: vi.fn(),
  requestRegistrationPhoneOtp: vi.fn(),
  resendRegistrationOtp: vi.fn(),
  resumeRegistration: vi.fn(),
  startRegistration: vi.fn(),
  toAuthUser: vi.fn(
    (user: {
      id: string;
      email: string;
      first_name: string;
      last_name: string;
      full_name: string;
      phone_number: string;
      country_code: string;
      company_website: string;
      marketing_consent: boolean;
      recent_auth_valid_until: string | null;
    }) => ({
      id: user.id,
      email: user.email,
      firstName: user.first_name,
      lastName: user.last_name,
      displayName: user.full_name,
      phoneNumber: user.phone_number,
      countryCode: user.country_code,
      companyWebsite: user.company_website,
      marketingConsent: user.marketing_consent,
      recentAuthValidUntil: user.recent_auth_valid_until,
      onboardingStatus: "completed" as const,
    }),
  ),
  updateRegistrationDetails: vi.fn(),
  verifyLoginOtp: vi.fn(),
  verifyRegistrationEmailOtp: vi.fn(),
  verifyRegistrationPhoneOtp: vi.fn(),
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace }),
}));

vi.mock("@/features/auth/auth-api", () => authApi);

function makeAuthenticatedStore() {
  const store = makeStore();
  store.dispatch(
    setSession({
      id: "user-1",
      email: "member@example.com",
      firstName: "Demo",
      lastName: "Member",
      displayName: "Demo Member",
      phoneNumber: "+919876543210",
      countryCode: "IN",
      companyWebsite: "https://example.com",
      marketingConsent: false,
      recentAuthValidUntil: null,
      onboardingStatus: "completed",
    }),
  );
  return store;
}

describe("authentication UI flows", () => {
  beforeEach(() => {
    replace.mockClear();
    vi.clearAllMocks();
    authApi.resumeRegistration.mockRejectedValue({ response: { status: 401 } });
    authApi.checkRegistrationEmail.mockResolvedValue({ eligible: true });
  });

  it("completes 5-step registration and activates session", async () => {
    authApi.startRegistration.mockResolvedValue({
      status: "accepted",
      challenge_id: "email-ch-1",
      channel: "email",
      expires_in: 300,
      resend_available_in: 60,
    });
    authApi.verifyRegistrationEmailOtp.mockResolvedValue({
      email_verified: true,
    });
    authApi.requestRegistrationPhoneOtp.mockResolvedValue({
      status: "accepted",
      challenge_id: "phone-ch-1",
      channel: "phone",
      expires_in: 300,
      resend_available_in: 60,
    });
    authApi.verifyRegistrationPhoneOtp.mockResolvedValue({
      access_token: "access-token-1",
      token_type: "Bearer",
      expires_in: 600,
      csrf_token: "csrf-1",
    });
    authApi.getCurrentUser.mockResolvedValue({
      id: "user-1",
      email: "aditi@example.com",
      first_name: "Aditi",
      last_name: "Sharma",
      full_name: "Aditi Sharma",
      phone_number: "+919876543210",
      country_code: "IN",
      company_website: "https://example.com",
      marketing_consent: false,
      email_verified: true,
      phone_verified: true,
      status: "active",
      created_at: "2026-12-31T00:00:00Z",
      recent_auth_valid_until: null,
    });

    const store = makeStore();
    render(
      <Provider store={store}>
        <RegistrationWizard />
      </Provider>,
    );

    await waitFor(() =>
      expect(screen.getByLabelText("Company email")).toBeEnabled(),
    );

    fireEvent.change(screen.getByLabelText("Company email"), {
      target: { value: "aditi@example.com" },
    });
    fireEvent.change(screen.getByLabelText("First name"), {
      target: { value: "Aditi" },
    });
    fireEvent.change(screen.getByLabelText("Last name"), {
      target: { value: "Sharma" },
    });
    fireEvent.change(screen.getByLabelText("Company website"), {
      target: { value: "https://example.com" },
    });
    fireEvent.click(
      screen.getByLabelText(/I agree to the OPV AI Connect Terms/),
    );
    fireEvent.click(screen.getByRole("button", { name: /Sign up/i }));

    await waitFor(() =>
      expect(screen.getByText("Verify your company email")).toBeInTheDocument(),
    );

    fireEvent.change(screen.getByLabelText("6-digit verification code"), {
      target: { value: "123456" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Verify email/i }));

    await waitFor(() =>
      expect(screen.getByText("Enter your mobile number")).toBeInTheDocument(),
    );

    fireEvent.change(screen.getByLabelText("Mobile number"), {
      target: { value: "9876543210" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: /Send phone verification code/i }),
    );

    await waitFor(() =>
      expect(screen.getByText("Enter your phone code")).toBeInTheDocument(),
    );

    fireEvent.change(screen.getByLabelText("6-digit verification code"), {
      target: { value: "654321" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Verify phone/i }));

    await waitFor(() =>
      expect(
        screen.getByText("Account created successfully"),
      ).toBeInTheDocument(),
    );
    expect(store.getState().auth.user?.email).toBe("aditi@example.com");
  });

  it("logs in with passwordless OTP and redirects to dashboard", async () => {
    authApi.requestLoginOtp.mockResolvedValue({
      status: "accepted",
      challenge_id: "login-ch-1",
      channel: "email",
      expires_in: 300,
      resend_available_in: 60,
    });
    authApi.verifyLoginOtp.mockResolvedValue({
      access_token: "access-token-2",
      token_type: "Bearer",
      expires_in: 600,
      csrf_token: "csrf-2",
    });
    authApi.getCurrentUser.mockResolvedValue({
      id: "user-1",
      email: "aditi@example.com",
      first_name: "Aditi",
      last_name: "Sharma",
      full_name: "Aditi Sharma",
      phone_number: "+919876543210",
      country_code: "IN",
      company_website: "https://example.com",
      marketing_consent: false,
      email_verified: true,
      phone_verified: true,
      status: "active",
      created_at: "2026-12-31T00:00:00Z",
      recent_auth_valid_until: null,
    });

    const store = makeStore();
    render(
      <Provider store={store}>
        <AuthScreen />
      </Provider>,
    );

    fireEvent.change(screen.getByLabelText("Email address"), {
      target: { value: "aditi@example.com" },
    });
    fireEvent.click(screen.getByRole("button", { name: /^Continue$/i }));

    await waitFor(() =>
      expect(
        screen.getByText("Enter your verification code"),
      ).toBeInTheDocument(),
    );

    fireEvent.change(screen.getByLabelText("6-digit code"), {
      target: { value: "112233" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: /Verify and continue/i }),
    );

    await waitFor(() => expect(replace).toHaveBeenCalledWith("/dashboard"));
  });

  it("gates dashboard when unauthenticated and renders Account & Security when signed in", () => {
    const emptyStore = makeStore();
    const { unmount } = render(
      <Provider store={emptyStore}>
        <PrototypeDashboard />
      </Provider>,
    );
    expect(
      screen.getByText("Sign in to open your workspace"),
    ).toBeInTheDocument();
    unmount();

    const authedStore = makeAuthenticatedStore();
    render(
      <Provider store={authedStore}>
        <PrototypeDashboard />
      </Provider>,
    );
    expect(screen.getByText("Demo Member")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /Account & Security/i }),
    ).toBeInTheDocument();
  });
});
