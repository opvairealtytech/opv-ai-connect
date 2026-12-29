"use client";

import { useEffect, useState, type FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  ArrowLeft,
  ArrowRight,
  Check,
  Network,
  ShieldCheck,
} from "lucide-react";
import { GoogleSignInButton } from "./google-sign-in-button";
import { useAppDispatch, useAppSelector } from "@/lib/redux/hooks";
import {
  requestRegistrationOtp,
  requestRegistrationPhoneOtp,
  setAuthFlow,
  signOut,
  verifyRegistrationEmailOtp,
  verifyRegistrationPhoneOtp,
} from "@/lib/redux/auth-slice";
import "./auth.css";

const countries = [
  { code: "IN", dialCode: "+91", name: "India" },
  { code: "US", dialCode: "+1", name: "United States" },
  { code: "GB", dialCode: "+44", name: "United Kingdom" },
  { code: "CA", dialCode: "+1", name: "Canada" },
  { code: "AU", dialCode: "+61", name: "Australia" },
  { code: "SG", dialCode: "+65", name: "Singapore" },
  { code: "AE", dialCode: "+971", name: "United Arab Emirates" },
];

type RegistrationStep =
  "details" | "email-code" | "phone" | "phone-code" | "pending";

const registrationSteps = ["Your details", "Verify email", "Verify phone"];

function stepIndex(step: RegistrationStep) {
  if (step === "email-code") return 1;
  if (step === "phone" || step === "phone-code" || step === "pending") return 2;
  return 0;
}

export function RegistrationWizard() {
  const router = useRouter();
  const dispatch = useAppDispatch();
  const { error, status, user } = useAppSelector((state) => state.auth);
  const [step, setStep] = useState<RegistrationStep>("details");
  const [companyEmail, setCompanyEmail] = useState("");
  const [firstName, setFirstName] = useState("");
  const [lastName, setLastName] = useState("");
  const [countryCode, setCountryCode] = useState("IN");
  const [companyWebsite, setCompanyWebsite] = useState("");
  const [phone, setPhone] = useState("");
  const [receiveUpdates, setReceiveUpdates] = useState(false);
  const [acceptTerms, setAcceptTerms] = useState(false);
  const [code, setCode] = useState("");
  const selectedCountry =
    countries.find((country) => country.code === countryCode) ?? countries[0];
  const fullPhone = `${selectedCountry.dialCode}${phone.replace(/\D/g, "")}`;
  const isBusy = status !== "idle";
  const currentStep =
    user && user.onboardingStatus !== "completed" ? "pending" : step;

  useEffect(() => {
    dispatch(setAuthFlow("register"));
  }, [dispatch]);

  useEffect(() => {
    if (user?.onboardingStatus === "completed") router.replace("/dashboard");
  }, [router, user]);

  async function submitDetails(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const result = await dispatch(
      requestRegistrationOtp({
        email: companyEmail.trim(),
        first_name: firstName.trim(),
        last_name: lastName.trim(),
        country_code: countryCode,
        company_website: companyWebsite.trim(),
        phone_number: fullPhone,
        marketing_consent: receiveUpdates,
        terms_accepted: true,
      }),
    );
    if (requestRegistrationOtp.fulfilled.match(result)) {
      setCode("");
      setStep("email-code");
    }
  }

  async function submitEmailCode(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const result = await dispatch(verifyRegistrationEmailOtp(code.trim()));
    if (verifyRegistrationEmailOtp.fulfilled.match(result)) {
      setCode("");
      setStep("phone");
    }
  }

  async function sendPhoneCode() {
    const result = await dispatch(requestRegistrationPhoneOtp());
    if (requestRegistrationPhoneOtp.fulfilled.match(result)) {
      setCode("");
      setStep("phone-code");
    }
  }

  async function submitPhoneCode(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const result = await dispatch(verifyRegistrationPhoneOtp(code.trim()));
    if (verifyRegistrationPhoneOtp.fulfilled.match(result)) setStep("pending");
  }

  return (
    <main className="auth-page">
      <div className="auth-layout">
        <aside className="auth-intro registration-intro">
          <Link
            aria-label="OPV AI Connect home"
            className="auth-brand"
            href="/"
          >
            <span className="auth-brand__mark">
              <Network aria-hidden="true" size={19} />
            </span>
            <span>
              <strong>OPV AI</strong>
              <small>CONNECT</small>
            </span>
          </Link>

          <div className="registration-intro__content">
            <p className="auth-eyebrow">CREATE YOUR WORKSPACE</p>
            <h1>Let’s get your account ready.</h1>
            <ol aria-label="Registration steps" className="registration-steps">
              {registrationSteps.map((label, index) => {
                const activeStep = stepIndex(currentStep);
                const isComplete = index < activeStep;
                const isCurrent = index === activeStep;
                return (
                  <li
                    aria-current={isCurrent ? "step" : undefined}
                    className={
                      isComplete
                        ? "registration-steps__item registration-steps__item--complete"
                        : isCurrent
                          ? "registration-steps__item registration-steps__item--active"
                          : "registration-steps__item"
                    }
                    key={label}
                  >
                    <span className="registration-steps__marker">
                      {isComplete ? (
                        <Check aria-hidden="true" size={13} />
                      ) : (
                        index + 1
                      )}
                    </span>
                    <span>{label}</span>
                  </li>
                );
              })}
            </ol>
          </div>

          <div className="auth-intro__note">
            <ShieldCheck aria-hidden="true" size={19} />
            <span>
              <strong>Secure account verification</strong>
              <small>We verify your email and mobile number.</small>
            </span>
          </div>
        </aside>

        <section
          aria-labelledby="registration-heading"
          className="auth-card registration-card"
        >
          <Link className="auth-back" href="/">
            <ArrowLeft aria-hidden="true" size={15} /> Back to home
          </Link>

          {currentStep === "details" && (
            <>
              <p className="auth-eyebrow">SIGN UP FOR FREE</p>
              <h2 id="registration-heading">Create your account</h2>
              <p className="auth-card__description">
                Already have an account? <Link href="/login">Log in</Link>
              </p>
              <form
                className="auth-form registration-form"
                onSubmit={submitDetails}
              >
                <label htmlFor="company-email">Company email</label>
                <input
                  autoComplete="email"
                  id="company-email"
                  onChange={(event) => setCompanyEmail(event.target.value)}
                  placeholder="name@company.com"
                  required
                  type="email"
                  value={companyEmail}
                />
                <div className="registration-form__row">
                  <div>
                    <label htmlFor="first-name">First name</label>
                    <input
                      autoComplete="given-name"
                      id="first-name"
                      onChange={(event) => setFirstName(event.target.value)}
                      required
                      value={firstName}
                    />
                  </div>
                  <div>
                    <label htmlFor="last-name">Last name</label>
                    <input
                      autoComplete="family-name"
                      id="last-name"
                      onChange={(event) => setLastName(event.target.value)}
                      required
                      value={lastName}
                    />
                  </div>
                </div>
                <label htmlFor="country">Country</label>
                <select
                  id="country"
                  onChange={(event) => setCountryCode(event.target.value)}
                  value={countryCode}
                >
                  {countries.map((country) => (
                    <option key={country.code} value={country.code}>
                      {country.name}
                    </option>
                  ))}
                </select>
                <label htmlFor="company-website">Company website</label>
                <input
                  autoComplete="url"
                  id="company-website"
                  onChange={(event) => setCompanyWebsite(event.target.value)}
                  placeholder="https://company.com"
                  required
                  type="url"
                  value={companyWebsite}
                />
                <label htmlFor="phone-number">Mobile number</label>
                <div className="phone-number-field">
                  <select
                    aria-label="Country calling code"
                    id="phone-country"
                    onChange={(event) => setCountryCode(event.target.value)}
                    value={countryCode}
                  >
                    {countries.map((country) => (
                      <option key={country.code} value={country.code}>
                        {country.dialCode}
                      </option>
                    ))}
                  </select>
                  <input
                    autoComplete="tel-national"
                    id="phone-number"
                    onChange={(event) => setPhone(event.target.value)}
                    placeholder="Enter phone number"
                    required
                    type="tel"
                    value={phone}
                  />
                </div>
                <label className="auth-checkbox">
                  <input
                    checked={receiveUpdates}
                    onChange={(event) =>
                      setReceiveUpdates(event.target.checked)
                    }
                    type="checkbox"
                  />
                  <span>
                    I’d like to receive product news and updates by email.
                  </span>
                </label>
                <label className="auth-checkbox">
                  <input
                    checked={acceptTerms}
                    onChange={(event) => setAcceptTerms(event.target.checked)}
                    required
                    type="checkbox"
                  />
                  <span>
                    I agree to the OPV AI Connect Terms and Conditions and
                    Privacy Notice.
                  </span>
                </label>
                {error && (
                  <p className="auth-error" role="alert">
                    {error}
                  </p>
                )}
                <button
                  className="auth-button auth-button--primary"
                  disabled={isBusy || !acceptTerms}
                  type="submit"
                >
                  {isBusy ? "Requesting verification…" : "Continue"}
                  <ArrowRight aria-hidden="true" size={17} />
                </button>
              </form>
              <div aria-hidden="true" className="auth-divider">
                <span>or continue with</span>
              </div>
              <GoogleSignInButton />
            </>
          )}

          {currentStep === "email-code" && (
            <>
              <p className="auth-eyebrow">EMAIL VERIFICATION</p>
              <h2 id="registration-heading">Verify your company email</h2>
              <p className="auth-card__description">
                Enter the six-digit code sent to {companyEmail}.
              </p>
              <form className="auth-form" onSubmit={submitEmailCode}>
                <label htmlFor="email-verification-code">
                  6-digit verification code
                </label>
                <input
                  autoComplete="one-time-code"
                  autoFocus
                  id="email-verification-code"
                  inputMode="numeric"
                  maxLength={6}
                  onChange={(event) =>
                    setCode(event.target.value.replace(/\D/g, "").slice(0, 6))
                  }
                  pattern="[0-9]{6}"
                  placeholder="Enter code"
                  required
                  value={code}
                />
                {error && (
                  <p className="auth-error" role="alert">
                    {error}
                  </p>
                )}
                <button
                  className="auth-button auth-button--primary"
                  disabled={isBusy}
                  type="submit"
                >
                  {isBusy ? "Verifying…" : "Verify email"}
                  <ArrowRight aria-hidden="true" size={17} />
                </button>
              </form>
              <button
                className="auth-text-button"
                onClick={() => setStep("details")}
                type="button"
              >
                Change registration details
              </button>
            </>
          )}

          {currentStep === "phone" && (
            <>
              <p className="auth-eyebrow">PHONE VERIFICATION</p>
              <h2 id="registration-heading">Verify your mobile number</h2>
              <p className="auth-card__description">
                We’ll send a one-time code to {fullPhone}. Your email has been
                verified.
              </p>
              {error && (
                <p className="auth-error" role="alert">
                  {error}
                </p>
              )}
              <button
                className="auth-button auth-button--primary"
                disabled={isBusy}
                onClick={() => void sendPhoneCode()}
                type="button"
              >
                {isBusy ? "Requesting code…" : "Send phone verification code"}
                <ArrowRight aria-hidden="true" size={17} />
              </button>
            </>
          )}

          {currentStep === "phone-code" && (
            <>
              <p className="auth-eyebrow">PHONE VERIFICATION</p>
              <h2 id="registration-heading">Enter your phone code</h2>
              <p className="auth-card__description">
                Enter the six-digit code sent to {fullPhone}.
              </p>
              <form className="auth-form" onSubmit={submitPhoneCode}>
                <label htmlFor="phone-verification-code">
                  6-digit verification code
                </label>
                <input
                  autoComplete="one-time-code"
                  autoFocus
                  id="phone-verification-code"
                  inputMode="numeric"
                  maxLength={6}
                  onChange={(event) =>
                    setCode(event.target.value.replace(/\D/g, "").slice(0, 6))
                  }
                  pattern="[0-9]{6}"
                  placeholder="Enter code"
                  required
                  value={code}
                />
                {error && (
                  <p className="auth-error" role="alert">
                    {error}
                  </p>
                )}
                <button
                  className="auth-button auth-button--primary"
                  disabled={isBusy}
                  type="submit"
                >
                  {isBusy ? "Verifying…" : "Verify phone"}
                  <ArrowRight aria-hidden="true" size={17} />
                </button>
              </form>
              <button
                className="auth-text-button"
                disabled={isBusy}
                onClick={() => void sendPhoneCode()}
                type="button"
              >
                Resend code
              </button>
            </>
          )}

          {currentStep === "pending" && (
            <div className="auth-success" role="status">
              <span className="auth-success__icon">
                <ShieldCheck aria-hidden="true" size={23} />
              </span>
              <p className="auth-eyebrow">VERIFICATION COMPLETE</p>
              <h2 id="registration-heading">
                Your workspace is being prepared
              </h2>
              <p>
                Your email and phone are verified. Dashboard access will be
                available after your organization completes onboarding.
              </p>
              <p>{user?.email ?? companyEmail}</p>
              {error && (
                <p className="auth-error" role="alert">
                  {error}
                </p>
              )}
              <button
                className="auth-button auth-button--primary"
                disabled={isBusy}
                onClick={async () => {
                  const result = await dispatch(signOut());
                  if (signOut.fulfilled.match(result)) {
                    router.replace("/login");
                  }
                }}
                type="button"
              >
                {isBusy ? "Signing out…" : "Sign out"}
              </button>
            </div>
          )}

          <p className="auth-card__footnote">
            <ShieldCheck aria-hidden="true" size={14} />
            Your account is protected by one-time verification codes
          </p>
        </section>
      </div>
    </main>
  );
}
