"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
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
import {
  changeRegistrationEmail,
  changeRegistrationPhone,
  checkRegistrationEmail,
  isUnauthorized,
  requestRegistrationPhoneOtp,
  resendRegistrationOtp,
  resumeRegistration,
  startRegistration,
  updateRegistrationDetails,
  verifyRegistrationEmailOtp,
  verifyRegistrationPhoneOtp,
} from "./auth-api";
import { useAppDispatch, useAppSelector } from "@/lib/redux/hooks";
import {
  completeSessionWithToken,
  setAuthFlow,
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
  | "details"
  | "email-code"
  | "phone"
  | "phone-code"
  | "complete";

const registrationSteps = ["Your details", "Verify email", "Verify phone"];

function stepIndex(step: RegistrationStep) {
  if (step === "complete") return registrationSteps.length;
  if (step === "email-code") return 1;
  if (step === "phone" || step === "phone-code") return 2;
  return 0;
}

export function RegistrationWizard() {
  const router = useRouter();
  const dispatch = useAppDispatch();
  const { status, user } = useAppSelector((state) => state.auth);
  const [localError, setLocalError] = useState<string | null>(null);
  const [emailFieldError, setEmailFieldError] = useState<string | null>(null);
  const [phoneFieldError, setPhoneFieldError] = useState<string | null>(null);
  const [localBusy, setLocalBusy] = useState(true);
  const [hasDraft, setHasDraft] = useState(false);
  const [emailVerified, setEmailVerified] = useState(false);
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
  const [editingEmail, setEditingEmail] = useState(false);
  const [newEmail, setNewEmail] = useState("");
  const [editingPhone, setEditingPhone] = useState(false);
  const [resendSeconds, setResendSeconds] = useState(0);
  const [emailChallengeId, setEmailChallengeId] = useState("");
  const [phoneChallengeId, setPhoneChallengeId] = useState("");
  const keepCompletionScreen = useRef(false);

  const selectedCountry =
    countries.find((country) => country.code === countryCode) ?? countries[0];
  const fullPhone = `${selectedCountry.dialCode}${phone.replace(/\D/g, "")}`;
  const isBusy = localBusy || status !== "idle";

  useEffect(() => {
    dispatch(setAuthFlow("register"));
  }, [dispatch]);

  useEffect(() => {
    if (user && !keepCompletionScreen.current) {
      router.replace("/dashboard");
    }
  }, [router, user]);

  useEffect(() => {
    if (resendSeconds <= 0) return;
    const timer = window.setTimeout(
      () => setResendSeconds((seconds) => seconds - 1),
      1000,
    );
    return () => window.clearTimeout(timer);
  }, [resendSeconds]);

  useEffect(() => {
    let active = true;
    void resumeRegistration()
      .then((draft) => {
        if (!active) return;
        setHasDraft(true);
        setEmailVerified(draft.email_verified);
        setCompanyEmail(draft.email);
        setFirstName(draft.first_name);
        setLastName(draft.last_name);
        setCountryCode(draft.country_code);
        setCompanyWebsite(draft.company_website);
        setReceiveUpdates(draft.marketing_consent);
        setAcceptTerms(true);
        const dialCode =
          countries.find((c) => c.code === draft.country_code)?.dialCode ?? "";
        setPhone(
          draft.phone_number && draft.phone_number.startsWith(dialCode)
            ? draft.phone_number.slice(dialCode.length)
            : "",
        );
        if (draft.email_challenge_id) {
          setEmailChallengeId(draft.email_challenge_id);
        }
        if (draft.phone_challenge_id) {
          setPhoneChallengeId(draft.phone_challenge_id);
        }
        setResendSeconds(draft.resend_available_in);
        setStep(draft.step);
      })
      .catch((err) => {
        if (active && !isUnauthorized(err)) {
          setLocalError(
            err instanceof Error
              ? err.message
              : "Could not resume registration.",
          );
        }
      })
      .finally(() => {
        if (active) setLocalBusy(false);
      });
    return () => {
      active = false;
    };
  }, []);

  async function submitDetails(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isBusy || !acceptTerms) return;
    setEmailFieldError(null);
    setLocalError(null);
    setLocalBusy(true);
    try {
      if (hasDraft) {
        const res = await updateRegistrationDetails({
          first_name: firstName.trim(),
          last_name: lastName.trim(),
          country_code: countryCode,
          company_website: companyWebsite.trim(),
          marketing_consent: receiveUpdates,
        });
        setEmailVerified(res.email_verified);
        setCode("");
        if (res.email_verified) {
          setStep("phone");
        } else {
          setStep("email-code");
        }
        return;
      }

      const check = await checkRegistrationEmail(companyEmail.trim());
      if (!check.eligible) {
        setEmailFieldError(
          check.message ??
            "This email already exists. Use another email or log in.",
        );
        return;
      }

      const challenge = await startRegistration({
        email: companyEmail.trim(),
        first_name: firstName.trim(),
        last_name: lastName.trim(),
        country_code: countryCode,
        company_website: companyWebsite.trim(),
        marketing_consent: receiveUpdates,
        terms_accepted: true,
      });
      setHasDraft(true);
      setEmailVerified(false);
      setEmailChallengeId(challenge.challenge_id);
      setCode("");
      setResendSeconds(challenge.resend_available_in);
      setStep("email-code");
    } catch (err) {
      const msg =
        err instanceof Error ? err.message : "Could not start registration.";
      if (msg.toLowerCase().includes("email")) {
        setEmailFieldError(msg);
      } else {
        setLocalError(msg);
      }
    } finally {
      setLocalBusy(false);
    }
  }

  async function submitEmailCode(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isBusy) return;
    setLocalBusy(true);
    setLocalError(null);
    try {
      const res = await verifyRegistrationEmailOtp(
        emailChallengeId,
        code.trim(),
      );
      setEmailVerified(res.email_verified);
      setCode("");
      setStep("phone");
    } catch (err) {
      setLocalError(
        err instanceof Error ? err.message : "Could not verify your email.",
      );
    } finally {
      setLocalBusy(false);
    }
  }

  async function resendEmailCode() {
    if (isBusy || resendSeconds > 0) return;
    setLocalBusy(true);
    setLocalError(null);
    try {
      const ch = await resendRegistrationOtp("email");
      setEmailChallengeId(ch.challenge_id);
      setResendSeconds(ch.resend_available_in);
      setCode("");
    } catch (err) {
      setLocalError(
        err instanceof Error ? err.message : "Could not resend email code.",
      );
    } finally {
      setLocalBusy(false);
    }
  }

  async function submitChangedEmail(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isBusy) return;
    setLocalBusy(true);
    setLocalError(null);
    try {
      const trimmed = newEmail.trim();
      const ch = await changeRegistrationEmail(trimmed);
      setCompanyEmail(trimmed);
      setEmailVerified(false);
      setEmailChallengeId(ch.challenge_id);
      setResendSeconds(ch.resend_available_in);
      setEditingEmail(false);
      setNewEmail("");
      setCode("");
    } catch (err) {
      setLocalError(
        err instanceof Error ? err.message : "Could not update email address.",
      );
    } finally {
      setLocalBusy(false);
    }
  }

  async function sendPhoneCode() {
    if (isBusy) return;
    setLocalBusy(true);
    setLocalError(null);
    setPhoneFieldError(null);
    try {
      const ch = await requestRegistrationPhoneOtp(
        countryCode,
        phone.replace(/\D/g, ""),
      );
      setPhoneChallengeId(ch.challenge_id);
      setResendSeconds(ch.resend_available_in);
      setCode("");
      setStep("phone-code");
    } catch (err) {
      setPhoneFieldError(
        err instanceof Error ? err.message : "Could not send SMS code.",
      );
    } finally {
      setLocalBusy(false);
    }
  }

  async function resendPhoneCode() {
    if (isBusy || resendSeconds > 0) return;
    setLocalBusy(true);
    setLocalError(null);
    try {
      const ch = await resendRegistrationOtp("phone");
      setPhoneChallengeId(ch.challenge_id);
      setResendSeconds(ch.resend_available_in);
      setCode("");
    } catch (err) {
      setLocalError(
        err instanceof Error ? err.message : "Could not resend SMS code.",
      );
    } finally {
      setLocalBusy(false);
    }
  }

  async function submitChangedPhone(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isBusy) return;
    setLocalBusy(true);
    setLocalError(null);
    setPhoneFieldError(null);
    try {
      const ch = await changeRegistrationPhone(
        countryCode,
        phone.replace(/\D/g, ""),
      );
      setPhoneChallengeId(ch.challenge_id);
      setResendSeconds(ch.resend_available_in);
      setEditingPhone(false);
      setCode("");
    } catch (err) {
      setLocalError(
        err instanceof Error ? err.message : "Could not change mobile number.",
      );
    } finally {
      setLocalBusy(false);
    }
  }

  async function submitPhoneCode(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isBusy) return;
    setLocalBusy(true);
    setLocalError(null);
    try {
      const token = await verifyRegistrationPhoneOtp(
        phoneChallengeId,
        code.trim(),
      );
      keepCompletionScreen.current = true;
      await dispatch(completeSessionWithToken(token)).unwrap();
      setStep("complete");
    } catch (err) {
      keepCompletionScreen.current = false;
      setLocalError(
        err instanceof Error ? err.message : "Could not verify mobile number.",
      );
    } finally {
      setLocalBusy(false);
    }
  }

  const activeStepIndex = stepIndex(step);

  return (
    <main className="auth-page">
      <div className="auth-layout">
        <aside className="auth-intro">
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

          <div className="auth-intro__copy">
            <p className="auth-eyebrow">NEW WORKSPACE</p>
            <h1>Set up your account in three quick steps.</h1>
            <p>
              Verify your company email and mobile number to activate your
              passwordless account.
            </p>
            <ol aria-label="Registration steps" className="registration-steps">
              {registrationSteps.map((label, index) => {
                const done = index < activeStepIndex;
                const current = index === activeStepIndex;
                return (
                  <li
                    className={
                      done
                        ? "is-done"
                        : current
                          ? "is-current"
                          : undefined
                    }
                    key={label}
                  >
                    <span>
                      {done ? <Check aria-hidden="true" size={14} /> : index + 1}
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

          {step === "details" && (
            <>
              <p className="auth-eyebrow">SIGN UP FOR FREE</p>
              <h2 id="registration-heading">
                {hasDraft ? "Update your details" : "Create your account"}
              </h2>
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
                  disabled={hasDraft}
                  id="company-email"
                  onChange={(event) => {
                    setCompanyEmail(event.target.value);
                    setEmailFieldError(null);
                  }}
                  placeholder="name@company.com"
                  required
                  type="email"
                  value={companyEmail}
                />
                {emailFieldError && (
                  <p className="auth-error" role="alert">
                    {emailFieldError} <Link href="/login">Log in</Link>
                  </p>
                )}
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
                {localError && (
                  <p className="auth-error" role="alert">
                    {localError}
                  </p>
                )}
                <button
                  className="auth-button auth-button--primary"
                  disabled={isBusy || !acceptTerms}
                  type="submit"
                >
                  {isBusy
                    ? "Saving…"
                    : hasDraft
                      ? emailVerified
                        ? "Save and continue to mobile"
                        : "Save and continue to verification"
                      : "Sign up"}
                  <ArrowRight aria-hidden="true" size={17} />
                </button>
              </form>
              {!hasDraft && (
                <>
                  <div aria-hidden="true" className="auth-divider">
                    <span>or continue with</span>
                  </div>
                  <GoogleSignInButton />
                </>
              )}
            </>
          )}

          {step === "email-code" && (
            <>
              <p className="auth-eyebrow">EMAIL VERIFICATION</p>
              <h2 id="registration-heading">Verify your company email</h2>
              <p className="auth-card__description">
                Enter the six-digit code sent to{" "}
                <strong>{companyEmail}</strong>.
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
                {localError && (
                  <p className="auth-error" role="alert">
                    {localError}
                  </p>
                )}
                <button
                  className="auth-button auth-button--primary"
                  disabled={isBusy || code.length !== 6}
                  type="submit"
                >
                  {isBusy ? "Verifying…" : "Verify email"}
                  <ArrowRight aria-hidden="true" size={17} />
                </button>
              </form>
              <button
                className="auth-text-button"
                disabled={isBusy || resendSeconds > 0}
                onClick={() => void resendEmailCode()}
                type="button"
              >
                {resendSeconds > 0
                  ? `Resend in ${resendSeconds}s`
                  : "Resend email code"}
              </button>
              {editingEmail ? (
                <form className="auth-form" onSubmit={submitChangedEmail}>
                  <label htmlFor="change-company-email">
                    Correct company email
                  </label>
                  <input
                    autoComplete="email"
                    id="change-company-email"
                    onChange={(event) => setNewEmail(event.target.value)}
                    placeholder="name@company.com"
                    required
                    type="email"
                    value={newEmail}
                  />
                  <button
                    className="auth-button auth-button--primary"
                    disabled={isBusy || !newEmail.trim()}
                    type="submit"
                  >
                    Send code to corrected email
                  </button>
                  <button
                    className="auth-text-button"
                    onClick={() => setEditingEmail(false)}
                    type="button"
                  >
                    Cancel
                  </button>
                </form>
              ) : (
                <div style={{ display: "flex", gap: "16px", flexWrap: "wrap" }}>
                  <button
                    className="auth-text-button"
                    onClick={() => {
                      setNewEmail(companyEmail);
                      setEditingEmail(true);
                    }}
                    type="button"
                  >
                    Change email
                  </button>
                  <button
                    className="auth-text-button"
                    onClick={() => setStep("details")}
                    type="button"
                  >
                    Edit registration details
                  </button>
                </div>
              )}
            </>
          )}

          {step === "phone" && (
            <>
              <p className="auth-eyebrow">PHONE VERIFICATION</p>
              <h2 id="registration-heading">Enter your mobile number</h2>
              <p className="auth-card__description">
                Your email ({companyEmail}) is verified. We’ll send a one-time
                SMS code to verify your mobile number.
              </p>
              <label htmlFor="phone-number">Mobile number</label>
              <div className="phone-number-field">
                <select
                  aria-label="Country calling code"
                  onChange={(event) => setCountryCode(event.target.value)}
                  value={countryCode}
                >
                  {countries.map((country) => (
                    <option key={country.code} value={country.code}>
                      {country.dialCode} ({country.code})
                    </option>
                  ))}
                </select>
                <input
                  autoComplete="tel-national"
                  id="phone-number"
                  inputMode="tel"
                  onChange={(event) => {
                    setPhone(event.target.value.replace(/[^\d\s()-]/g, ""));
                    setPhoneFieldError(null);
                  }}
                  placeholder="Enter mobile number"
                  required
                  type="tel"
                  value={phone}
                />
              </div>
              {phoneFieldError && (
                <p className="auth-error" role="alert">
                  {phoneFieldError}
                </p>
              )}
              {localError && (
                <p className="auth-error" role="alert">
                  {localError}
                </p>
              )}
              <button
                className="auth-button auth-button--primary"
                disabled={isBusy || phone.replace(/\D/g, "").length < 6}
                onClick={() => void sendPhoneCode()}
                type="button"
              >
                {isBusy ? "Requesting code…" : "Send phone verification code"}
                <ArrowRight aria-hidden="true" size={17} />
              </button>
              <button
                className="auth-text-button"
                onClick={() => setStep("details")}
                type="button"
              >
                Edit registration details
              </button>
            </>
          )}

          {step === "phone-code" && (
            <>
              <p className="auth-eyebrow">PHONE VERIFICATION</p>
              <h2 id="registration-heading">Enter your phone code</h2>
              <p className="auth-card__description">
                Enter the six-digit code sent to <strong>{fullPhone}</strong>.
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
                {localError && (
                  <p className="auth-error" role="alert">
                    {localError}
                  </p>
                )}
                <button
                  className="auth-button auth-button--primary"
                  disabled={isBusy || code.length !== 6}
                  type="submit"
                >
                  {isBusy ? "Verifying…" : "Verify phone"}
                  <ArrowRight aria-hidden="true" size={17} />
                </button>
              </form>
              <button
                className="auth-text-button"
                disabled={isBusy || resendSeconds > 0}
                onClick={() => void resendPhoneCode()}
                type="button"
              >
                {resendSeconds > 0
                  ? `Resend in ${resendSeconds}s`
                  : "Resend code"}
              </button>
              {editingPhone ? (
                <form className="auth-form" onSubmit={submitChangedPhone}>
                  <label htmlFor="change-phone-number">
                    Correct mobile number
                  </label>
                  <div className="phone-number-field">
                    <select
                      aria-label="Country calling code"
                      onChange={(event) => setCountryCode(event.target.value)}
                      value={countryCode}
                    >
                      {countries.map((country) => (
                        <option key={country.code} value={country.code}>
                          {country.dialCode} ({country.code})
                        </option>
                      ))}
                    </select>
                    <input
                      autoComplete="tel-national"
                      id="change-phone-number"
                      inputMode="tel"
                      onChange={(event) =>
                        setPhone(event.target.value.replace(/[^\d\s()-]/g, ""))
                      }
                      required
                      type="tel"
                      value={phone}
                    />
                  </div>
                  <button
                    className="auth-button auth-button--primary"
                    disabled={isBusy || phone.replace(/\D/g, "").length < 6}
                    type="submit"
                  >
                    Send code to corrected mobile
                  </button>
                  <button
                    className="auth-text-button"
                    onClick={() => setEditingPhone(false)}
                    type="button"
                  >
                    Cancel
                  </button>
                </form>
              ) : (
                <button
                  className="auth-text-button"
                  onClick={() => setEditingPhone(true)}
                  type="button"
                >
                  Change mobile number
                </button>
              )}
            </>
          )}

          {step === "complete" && (
            <div className="auth-success" role="status">
              <span className="auth-success__icon">
                <ShieldCheck aria-hidden="true" size={23} />
              </span>
              <p className="auth-eyebrow">VERIFICATION COMPLETE</p>
              <h2 id="registration-heading">Account created successfully</h2>
              <p>
                Your email and mobile number are verified. Your OPV AI Connect
                account is ready.
              </p>
              <p>{user?.email ?? companyEmail}</p>
              <button
                className="auth-button auth-button--primary"
                onClick={() => {
                  keepCompletionScreen.current = false;
                  router.replace("/dashboard");
                }}
                type="button"
              >
                Continue to dashboard
                <ArrowRight aria-hidden="true" size={17} />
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
