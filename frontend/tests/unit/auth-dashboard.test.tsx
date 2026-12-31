import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { Provider } from "react-redux";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AuthScreen } from "@/features/auth/auth-screen";
import { RegistrationWizard } from "@/features/auth/registration-wizard";
import { PrototypeDashboard } from "@/features/dashboard/prototype-dashboard";
import { makeStore } from "@/lib/redux/store";
import { restoreSession, setSession } from "@/lib/redux/auth-slice";

const { replace } = vi.hoisted(() => ({ replace: vi.fn() }));
const authApi = vi.hoisted(() => ({
  checkRegistrationEmail: vi.fn(),
  bootstrapCsrf: vi.fn(),
  getCurrentUser: vi.fn(),
  isUnauthorized: vi.fn(),
  logoutSession: vi.fn(),
  refreshSession: vi.fn(),
  requestLoginOtp: vi.fn(),
  requestRegistrationOtp: vi.fn(),
  requestRegistrationPhoneOtp: vi.fn(),
  toAuthUser: vi.fn(
    (user: {
      id: string;
      email: string;
      full_name: string;
      phone_number: string | null;
      onboarding_status: string;
    }) => ({
      id: user.id,
      email: user.email,
      displayName: user.full_name,
      phoneNumber: user.phone_number,
      onboardingStatus: user.onboarding_status,
    }),
  ),
  verifyLoginOtp: vi.fn(),
  verifyRegistrationOtp: vi.fn(),
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace }),
}));

vi.mock("@/features/auth/auth-api", () => authApi);

function makeAuthenticatedStore(onboardingStatus = "completed") {
  const store = makeStore();
  store.dispatch(
    setSession({
      id: "user-1",
      email: "member@example.com",
      displayName: "Demo Member",
      phoneNumber: "+447700900123",
      onboardingStatus,
    }),
  );
  return store;
}

describe("backend authentication", () => {
  beforeEach(() => {
    replace.mockClear();
    vi.clearAllMocks();
    authApi.checkRegistrationEmail.mockResolvedValue(true);
  });

  it("registers with backend fields, verifies both codes, and preserves onboarding gate", async () => {
    authApi.requestRegistrationOtp.mockResolvedValue("email-challenge");
    authApi.verifyRegistrationOtp
      .mockResolvedValueOnce({
        access_token: "registration-token",
        token_type: "Bearer",
        expires_in: 600,
        onboarding_status: "pending_phone_verification",
        csrf_token: "csrf-email",
      })
      .mockResolvedValueOnce({
        access_token: "registration-token-2",
        token_type: "Bearer",
        expires_in: 600,
        onboarding_status: "pending_onboarding",
        csrf_token: "csrf-phone",
      });
    authApi.requestRegistrationPhoneOtp.mockResolvedValue("phone-challenge");
    authApi.getCurrentUser.mockResolvedValue({
      id: "user-1",
      email: "aditi@example.com",
      full_name: "Aditi Sharma",
      phone_number: "+919876543210",
      onboarding_status: "pending_onboarding",
    });

    const store = makeStore();
    render(
      <Provider store={store}>
        <RegistrationWizard />
      </Provider>,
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
    fireEvent.click(screen.getByRole("button", { name: "Sign up" }));

    expect(
      await screen.findByRole("heading", {
        name: "Verify your company email",
      }),
    ).toBeInTheDocument();
    expect(authApi.requestRegistrationOtp).toHaveBeenCalledWith({
      email: "aditi@example.com",
      first_name: "Aditi",
      last_name: "Sharma",
      country_code: "IN",
      company_website: "https://example.com",
      marketing_consent: false,
      terms_accepted: true,
    });

    fireEvent.change(screen.getByLabelText("6-digit verification code"), {
      target: { value: "123456" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Verify email" }));
    await waitFor(() => {
      expect(authApi.verifyRegistrationOtp).toHaveBeenCalledWith(
        "email-challenge",
        "123456",
      );
    });
    expect(
      await screen.findByRole("heading", { name: "Enter your mobile number" }),
    ).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Mobile number"), {
      target: { value: "9876543210" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Send phone verification code" }),
    );
    expect(authApi.requestRegistrationPhoneOtp).toHaveBeenCalledWith(
      "registration-token",
      "IN",
      "+919876543210",
    );
    expect(
      await screen.findByRole("heading", { name: "Enter your phone code" }),
    ).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("6-digit verification code"), {
      target: { value: "654321" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Verify phone" }));

    expect(
      await screen.findByRole("heading", {
        name: "Your workspace is being prepared",
      }),
    ).toBeInTheDocument();
    expect(store.getState().auth.user?.onboardingStatus).toBe(
      "pending_onboarding",
    );
    expect(replace).not.toHaveBeenCalled();
    expect(authApi.verifyRegistrationOtp).toHaveBeenNthCalledWith(
      2,
      "phone-challenge",
      "654321",
      "registration-token",
    );
  });

  it("logs in with a challenge and redirects only completed users", async () => {
    authApi.requestLoginOtp.mockResolvedValue("login-challenge");
    authApi.verifyLoginOtp.mockResolvedValue({
      access_token: "access-token",
      token_type: "Bearer",
      expires_in: 600,
      onboarding_status: "completed",
      csrf_token: "csrf-token",
    });
    authApi.getCurrentUser.mockResolvedValue({
      id: "user-1",
      email: "member@example.com",
      full_name: "Member One",
      phone_number: null,
      onboarding_status: "completed",
    });
    render(
      <Provider store={makeStore()}>
        <AuthScreen />
      </Provider>,
    );

    fireEvent.change(screen.getByLabelText("Email address"), {
      target: { value: "member@example.com" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(
      await screen.findByRole("heading", {
        name: "Enter your verification code",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/If an eligible account exists, a code has been sent/),
    ).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("6-digit code"), {
      target: { value: "123456" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Verify and continue" }),
    );

    await waitFor(() => expect(replace).toHaveBeenCalledWith("/dashboard"));
    expect(authApi.requestLoginOtp).toHaveBeenCalledWith(
      "email",
      "member@example.com",
    );
  });

  it("keeps accepted login responses private when no challenge is returned", async () => {
    authApi.requestLoginOtp.mockResolvedValue(null);
    const store = makeStore();
    render(
      <Provider store={store}>
        <AuthScreen />
      </Provider>,
    );

    fireEvent.change(screen.getByLabelText("Email address"), {
      target: { value: "unknown@example.org" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(
      await screen.findByRole("heading", {
        name: "Enter your verification code",
      }),
    ).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("6-digit code"), {
      target: { value: "123456" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Verify and continue" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The code could not be verified. Check it and try again.",
    );
    expect(authApi.verifyLoginOtp).not.toHaveBeenCalled();
    expect(store.getState().auth.user).toBeNull();
  });

  it("restores a cookie session once and reloads the current user", async () => {
    authApi.bootstrapCsrf.mockResolvedValue({ csrf_token: "csrf-cookie" });
    authApi.refreshSession.mockResolvedValue({
      access_token: "refreshed-access",
      token_type: "Bearer",
      expires_in: 600,
      onboarding_status: "completed",
      csrf_token: "rotated-csrf",
    });
    authApi.getCurrentUser.mockResolvedValue({
      id: "user-2",
      email: "member@example.org",
      full_name: "Member One",
      phone_number: null,
      onboarding_status: "completed",
    });
    const store = makeStore();

    await Promise.all([
      store.dispatch(restoreSession()),
      store.dispatch(restoreSession()),
    ]);

    expect(authApi.bootstrapCsrf).toHaveBeenCalledOnce();
    expect(authApi.refreshSession).toHaveBeenCalledWith("csrf-cookie");
    expect(authApi.getCurrentUser).toHaveBeenCalledWith("refreshed-access");
    expect(store.getState().auth.user?.onboardingStatus).toBe("completed");
    expect(store.getState().auth.accessToken).toBe("refreshed-access");
  });

  it("keeps Google sign-in visible but does not claim it is connected", () => {
    render(
      <Provider store={makeStore()}>
        <AuthScreen />
      </Provider>,
    );
    expect(
      screen.getByRole("button", { name: /continue with google/i }),
    ).toBeDisabled();
  });

  it("shows a clear workspace overview only for a completed account", async () => {
    const store = makeStore();
    const { rerender } = render(
      <Provider store={store}>
        <PrototypeDashboard />
      </Provider>,
    );

    expect(
      screen.getByRole("heading", {
        name: "Sign in to open your workspace",
      }),
    ).toBeInTheDocument();
    expect(screen.queryByText("Reception assistant")).not.toBeInTheDocument();

    store.dispatch(
      setSession({
        id: "user-1",
        email: "member@example.com",
        displayName: "Demo Member",
        phoneNumber: null,
        onboardingStatus: "completed",
      }),
    );

    rerender(
      <Provider store={store}>
        <PrototypeDashboard />
      </Provider>,
    );
    await waitFor(() => {
      expect(
        screen.getByRole("heading", { name: "Connect your first channel" }),
      ).toBeInTheDocument();
    });
    expect(
      screen.queryByRole("heading", { name: "Welcome, Demo Member" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Shortcuts to important actions" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Pricing/ })).toBeInTheDocument();
  });

  it("blocks dashboard previews for accounts pending onboarding", () => {
    render(
      <Provider store={makeAuthenticatedStore("pending_onboarding")}>
        <PrototypeDashboard />
      </Provider>,
    );
    expect(
      screen.getByRole("heading", { name: "Workspace setup is pending" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("navigation", { name: "Workspace navigation" }),
    ).not.toBeInTheDocument();
  });

  it("shows the five channels in the directory and guides WhatsApp setup", () => {
    const store = makeAuthenticatedStore();

    render(
      <Provider store={store}>
        <PrototypeDashboard />
      </Provider>,
    );

    const navigation = within(
      screen.getByRole("navigation", { name: "Workspace navigation" }),
    );
    expect(
      navigation.getByRole("button", { name: "Channels" }),
    ).toBeInTheDocument();

    fireEvent.click(navigation.getByRole("button", { name: "Channels" }));
    for (const channel of [
      "SMS",
      "WhatsApp",
      "Email",
      "AI Agents",
      "Cloud Telephone",
    ]) {
      expect(
        screen.getByRole("button", { name: new RegExp(channel) }),
      ).toBeInTheDocument();
    }

    fireEvent.click(screen.getByRole("button", { name: /WhatsApp/ }));
    expect(
      screen.getByRole("heading", {
        name: "What would you like to do with WhatsApp?",
      }),
    ).toBeInTheDocument();
    fireEvent.click(
      screen.getByRole("button", { name: /Marketing and campaigns/ }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Next" }));

    expect(
      screen.getByRole("heading", { name: "What you need before you start" }),
    ).toBeInTheDocument();
    expect(screen.getByText("A business sender")).toBeInTheDocument();
    expect(screen.getByText("Approved message templates")).toBeInTheDocument();
    expect(screen.getByText("Customer opt-in")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Get set up" }));
    expect(
      screen.getByRole("heading", { name: "Channels" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(
      "WhatsApp setup guide added.",
    );
    expect(screen.getByText("Setup started")).toBeInTheDocument();
  });

  it("provides numbers, compliance, broadcast, templates, and guide previews", () => {
    const store = makeAuthenticatedStore();

    render(
      <Provider store={store}>
        <PrototypeDashboard />
      </Provider>,
    );

    const navigation = within(
      screen.getByRole("navigation", { name: "Workspace navigation" }),
    );

    fireEvent.click(navigation.getByRole("button", { name: "Numbers" }));
    expect(
      screen.getByRole("heading", { name: "Numbers" }),
    ).toBeInTheDocument();
    expect(screen.getByText("No numbers added yet")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Buy number" }));
    expect(screen.getByRole("status")).toHaveTextContent(
      "Number purchasing is not connected",
    );

    fireEvent.click(navigation.getByRole("button", { name: "My requests" }));
    expect(
      screen.getByRole("heading", { name: "My requests" }),
    ).toBeInTheDocument();
    expect(screen.getByText("No requests yet")).toBeInTheDocument();

    fireEvent.click(
      navigation.getByRole("button", { name: "Tools and Compliance" }),
    );
    expect(
      screen.getByRole("heading", { name: "Tools and Compliance" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Use these as preparation guides"),
    ).toBeInTheDocument();

    fireEvent.click(navigation.getByRole("button", { name: "Broadcasts" }));
    expect(
      screen.getByRole("heading", { name: "All broadcasts" }),
    ).toBeInTheDocument();
    fireEvent.change(
      screen.getByRole("combobox", { name: "Filter broadcasts by status" }),
      { target: { value: "Draft" } },
    );
    expect(
      screen.getByText("No broadcasts match these filters"),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));

    fireEvent.click(navigation.getByRole("button", { name: "Templates" }));
    expect(
      screen.getByRole("heading", { name: "Templates" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "No templates yet" }),
    ).toBeInTheDocument();

    fireEvent.click(navigation.getByRole("button", { name: "Guide" }));
    expect(
      screen.getByRole("heading", {
        name: "Getting started as a business user",
      }),
    ).toBeInTheDocument();
    fireEvent.click(
      screen.getAllByRole("button", { name: "Mark reviewed" })[0],
    );
    expect(screen.getByText("1/4 reviewed")).toBeInTheDocument();
  });

  it("opens the analysis dashboard and its related pages", () => {
    const store = makeAuthenticatedStore();

    render(
      <Provider store={store}>
        <PrototypeDashboard />
      </Provider>,
    );

    const navigation = within(
      screen.getByRole("navigation", { name: "Workspace navigation" }),
    );
    fireEvent.click(navigation.getByRole("button", { name: "Dashboard" }));
    expect(
      screen.getByRole("heading", { name: "Analysis dashboard" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Your channel activity will show up here"),
    ).toBeInTheDocument();

    fireEvent.click(navigation.getByRole("button", { name: "Reports" }));
    expect(
      screen.getByRole("heading", { name: "Reports" }),
    ).toBeInTheDocument();
  });
});
