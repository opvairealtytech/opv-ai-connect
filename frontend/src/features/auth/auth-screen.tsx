"use client";

import { useEffect, useState, type FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft, ArrowRight, Network, ShieldCheck } from "lucide-react";
import { GoogleSignInButton } from "./google-sign-in-button";
import { useAppDispatch, useAppSelector } from "@/lib/redux/hooks";
import {
  requestLoginOtp,
  setAuthFlow,
  signOut,
  verifyLoginOtp,
} from "@/lib/redux/auth-slice";
import type { OtpChannel } from "./auth-api";
import "./auth.css";

export function AuthScreen() {
  const router = useRouter();
  const dispatch = useAppDispatch();
  const { channel, error, phase, status, user } = useAppSelector(
    (state) => state.auth,
  );
  const [selectedChannel, setSelectedChannel] = useState<OtpChannel>("email");
  const [contact, setContact] = useState("");
  const [code, setCode] = useState("");
  const isBusy = status !== "idle";

  useEffect(() => {
    dispatch(setAuthFlow("login"));
  }, [dispatch]);

  useEffect(() => {
    if (user?.onboardingStatus === "completed") router.replace("/dashboard");
  }, [router, user]);

  async function submitContact(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await dispatch(
      requestLoginOtp({
        channel: selectedChannel,
        value: contact.trim(),
      }),
    );
  }

  async function submitCode(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const result = await dispatch(verifyLoginOtp(code.trim()));
    if (verifyLoginOtp.fulfilled.match(result)) {
      if (result.payload.user.onboardingStatus === "completed") {
        router.replace("/dashboard");
      }
    }
  }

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
            <p className="auth-eyebrow">ONE CONNECTED WORKSPACE</p>
            <h1>Conversations, teams and workflows together.</h1>
            <p>
              A unified workspace for managing customer communication across
              your organization.
            </p>
          </div>

          <div className="auth-intro__note">
            <ShieldCheck aria-hidden="true" size={19} />
            <span>
              <strong>Passwordless sign-in</strong>
              <small>A one-time code verifies your account.</small>
            </span>
          </div>
        </aside>

        <section aria-labelledby="auth-heading" className="auth-card">
          <Link className="auth-back" href="/">
            <ArrowLeft aria-hidden="true" size={15} /> Back to home
          </Link>

          {user && user.onboardingStatus !== "completed" ? (
            <div className="auth-success" role="status">
              <span className="auth-success__icon">
                <ShieldCheck aria-hidden="true" size={23} />
              </span>
              <p className="auth-eyebrow">ACCOUNT VERIFIED</p>
              <h2 id="auth-heading">Workspace setup is pending</h2>
              <p>
                Your email and phone are verified. Dashboard access will be
                available after your organization completes onboarding.
              </p>
              <p>{user.email}</p>
              {error && (
                <p className="auth-error" role="alert">
                  {error}
                </p>
              )}
              <button
                className="auth-button auth-button--primary"
                disabled={isBusy}
                onClick={() => void dispatch(signOut())}
                type="button"
              >
                {isBusy ? "Signing out…" : "Sign out"}
              </button>
            </div>
          ) : phase === "code" ? (
            <>
              <p className="auth-eyebrow">VERIFY YOUR ACCOUNT</p>
              <h2 id="auth-heading">Enter your verification code</h2>
              <p className="auth-card__description">
                If an eligible account exists, a code has been sent to your{" "}
                {channel === "email" ? "email" : "phone"}.
              </p>

              <form className="auth-form" onSubmit={submitCode}>
                <label htmlFor="verification-code">6-digit code</label>
                <input
                  autoComplete="one-time-code"
                  autoFocus
                  id="verification-code"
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
                  {status === "verifying"
                    ? "Verifying…"
                    : "Verify and continue"}
                  <ArrowRight aria-hidden="true" size={17} />
                </button>
              </form>

              <button
                className="auth-text-button"
                onClick={() => {
                  setCode("");
                  dispatch(setAuthFlow("login"));
                }}
                type="button"
              >
                Use a different contact
              </button>
            </>
          ) : (
            <>
              <p className="auth-eyebrow">WELCOME BACK</p>
              <h2 id="auth-heading">Sign in to your account</h2>
              <p className="auth-card__description">
                Choose where to receive your one-time verification code.
              </p>

              <form className="auth-form" onSubmit={submitContact}>
                <label htmlFor="login-channel">Send code to</label>
                <select
                  id="login-channel"
                  onChange={(event) =>
                    setSelectedChannel(event.target.value as OtpChannel)
                  }
                  value={selectedChannel}
                >
                  <option value="email">Email</option>
                  <option value="phone">Phone</option>
                </select>
                <label htmlFor="contact">
                  {selectedChannel === "email"
                    ? "Email address"
                    : "Phone number"}
                </label>
                <input
                  autoComplete={selectedChannel === "email" ? "email" : "tel"}
                  id="contact"
                  onChange={(event) => setContact(event.target.value)}
                  placeholder={
                    selectedChannel === "email"
                      ? "you@company.com"
                      : "+447700900123"
                  }
                  required
                  type={selectedChannel === "email" ? "email" : "tel"}
                  value={contact}
                />
                {selectedChannel === "phone" && (
                  <p className="auth-field-hint">
                    Enter the number in international format, including its
                    country calling code.
                  </p>
                )}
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
                  {status === "requesting" ? "Requesting code…" : "Continue"}
                  <ArrowRight aria-hidden="true" size={17} />
                </button>
              </form>

              <div aria-hidden="true" className="auth-divider">
                <span>or continue with</span>
              </div>
              <GoogleSignInButton />

              <p className="auth-switch">
                New to OPV AI Connect?{" "}
                <Link href="/register">Create account</Link>
              </p>
            </>
          )}

          <p className="auth-card__footnote">
            <ShieldCheck aria-hidden="true" size={14} />
            Secure passwordless authentication
          </p>
        </section>
      </div>
    </main>
  );
}
