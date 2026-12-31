"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { ShieldCheck } from "lucide-react";
import {
  listLoginHistory,
  listSessions,
  requestContactChange,
  requestStepUpOtp,
  revokeSession,
  updateProfile,
  verifyContactChange,
  verifyStepUpOtp,
  type LoginHistoryItem,
  type OtpChannel,
  type SessionItem,
} from "./auth-api";
import { useAppDispatch, useAppSelector } from "@/lib/redux/hooks";
import {
  signOutAllDevices,
  updateAuthUserFromProfile,
} from "@/lib/redux/auth-slice";

const countries = [
  { code: "IN", dialCode: "+91", name: "India" },
  { code: "US", dialCode: "+1", name: "United States" },
  { code: "GB", dialCode: "+44", name: "United Kingdom" },
  { code: "CA", dialCode: "+1", name: "Canada" },
  { code: "AU", dialCode: "+61", name: "Australia" },
  { code: "SG", dialCode: "+65", name: "Singapore" },
  { code: "AE", dialCode: "+971", name: "United Arab Emirates" },
];

export function AccountSecurityPanel({
  onNotify,
}: {
  onNotify: (message: string) => void;
}) {
  const dispatch = useAppDispatch();
  const { accessToken, user } = useAppSelector((state) => state.auth);
  const [firstName, setFirstName] = useState(user?.firstName ?? "");
  const [lastName, setLastName] = useState(user?.lastName ?? "");
  const [countryCode, setCountryCode] = useState(user?.countryCode ?? "IN");
  const [companyWebsite, setCompanyWebsite] = useState(
    user?.companyWebsite ?? "",
  );
  const [marketingConsent, setMarketingConsent] = useState(
    user?.marketingConsent ?? false,
  );
  const [sessions, setSessions] = useState<SessionItem[]>([]);
  const [history, setHistory] = useState<LoginHistoryItem[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Step-up & contact change state
  const [stepUpChallengeId, setStepUpChallengeId] = useState<string | null>(
    null,
  );
  const [stepUpChannel, setStepUpChannel] = useState<OtpChannel>("email");
  const [stepUpCode, setStepUpCode] = useState("");
  const [recentAuthUntil, setRecentAuthUntil] = useState<string | null>(
    user?.recentAuthValidUntil ?? null,
  );

  const [changeChannel, setChangeChannel] = useState<OtpChannel>("email");
  const [newEmail, setNewEmail] = useState("");
  const [newPhone, setNewPhone] = useState("");
  const [changeRequestId, setChangeRequestId] = useState<string | null>(null);
  const [changeChallengeId, setChangeChallengeId] = useState<string | null>(
    null,
  );
  const [changeCode, setChangeCode] = useState("");

  const loadSecurityData = useCallback(async () => {
    if (!accessToken) return;
    try {
      const [s, h] = await Promise.all([
        listSessions(accessToken),
        listLoginHistory(accessToken),
      ]);
      setSessions(s);
      setHistory(h);
    } catch {
      // Non-fatal in preview
    }
  }, [accessToken]);

  useEffect(() => {
    if (!accessToken) return;
    let active = true;
    void Promise.all([
      listSessions(accessToken),
      listLoginHistory(accessToken),
    ])
      .then(([s, h]) => {
        if (!active) return;
        setSessions(s);
        setHistory(h);
      })
      .catch(() => {
        // Non-fatal in preview
      });
    return () => {
      active = false;
    };
  }, [accessToken]);

  if (!user || !accessToken) return null;

  const hasRecentAuth =
    recentAuthUntil !== null && new Date(recentAuthUntil) > new Date();

  async function handleSaveProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!accessToken || busy) return;
    setBusy(true);
    setError(null);
    try {
      const updated = await updateProfile(accessToken, {
        first_name: firstName.trim(),
        last_name: lastName.trim(),
        country_code: countryCode,
        company_website: companyWebsite.trim(),
        marketing_consent: marketingConsent,
      });
      dispatch(updateAuthUserFromProfile(updated));
      onNotify("Profile details updated.");
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Could not update profile.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleRequestStepUp(channel: OtpChannel) {
    if (!accessToken || busy) return;
    setBusy(true);
    setError(null);
    try {
      const res = await requestStepUpOtp(accessToken, channel);
      setStepUpChannel(channel);
      setStepUpChallengeId(res.challenge_id);
      setStepUpCode("");
      onNotify(`Verification code sent to your current ${channel}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not send code.");
    } finally {
      setBusy(false);
    }
  }

  async function handleVerifyStepUp(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!accessToken || !stepUpChallengeId || busy) return;
    setBusy(true);
    setError(null);
    try {
      const res = await verifyStepUpOtp(
        accessToken,
        stepUpChallengeId,
        stepUpCode.trim(),
      );
      setRecentAuthUntil(res.recent_auth_valid_until);
      setStepUpChallengeId(null);
      setStepUpCode("");
      onNotify("Identity confirmed for sensitive account changes.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Invalid verification code.");
    } finally {
      setBusy(false);
    }
  }

  async function handleRequestContactChange(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!accessToken || busy) return;
    setBusy(true);
    setError(null);
    try {
      const res =
        changeChannel === "email"
          ? await requestContactChange(accessToken, {
              channel: "email",
              new_email: newEmail.trim(),
            })
          : await requestContactChange(accessToken, {
              channel: "phone",
              country_code: countryCode,
              new_phone_number: newPhone.replace(/\D/g, ""),
            });
      setChangeRequestId(res.request_id);
      setChangeChallengeId(res.challenge_id);
      setChangeCode("");
      onNotify(`Verification code sent to your new ${changeChannel}.`);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Could not request contact change.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleVerifyContactChange(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!accessToken || !changeRequestId || !changeChallengeId || busy) return;
    setBusy(true);
    setError(null);
    try {
      const updated = await verifyContactChange(
        accessToken,
        changeRequestId,
        changeChallengeId,
        changeCode.trim(),
      );
      dispatch(updateAuthUserFromProfile(updated));
      setChangeRequestId(null);
      setChangeChallengeId(null);
      setChangeCode("");
      setNewEmail("");
      setNewPhone("");
      onNotify("Verified contact updated. Other active sessions were signed out.");
      void loadSecurityData();
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Could not verify new contact.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleRevokeSession(sessionId: string) {
    if (!accessToken || busy) return;
    setBusy(true);
    setError(null);
    try {
      await revokeSession(accessToken, sessionId);
      onNotify("Session signed out.");
      await loadSecurityData();
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Could not revoke session.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <div style={{ display: "grid", gap: "20px", maxWidth: "840px" }}>
      <div className="workspace-card" style={{ padding: "24px" }}>
        <p className="auth-eyebrow">ACCOUNT PROFILE</p>
        <h2 style={{ margin: "4px 0 12px" }}>Personal &amp; company details</h2>
        <p style={{ margin: "0 0 16px", color: "#475467", fontSize: "14px" }}>
          Verified email: <strong>{user.email}</strong> · Verified mobile:{" "}
          <strong>{user.phoneNumber}</strong>
        </p>
        {error && (
          <p className="auth-error" role="alert">
            {error}
          </p>
        )}
        <form className="auth-form" onSubmit={handleSaveProfile}>
          <div className="registration-form__row">
            <div>
              <label htmlFor="profile-first-name">First name</label>
              <input
                id="profile-first-name"
                onChange={(e) => setFirstName(e.target.value)}
                required
                value={firstName}
              />
            </div>
            <div>
              <label htmlFor="profile-last-name">Last name</label>
              <input
                id="profile-last-name"
                onChange={(e) => setLastName(e.target.value)}
                required
                value={lastName}
              />
            </div>
          </div>
          <label htmlFor="profile-country">Country</label>
          <select
            id="profile-country"
            onChange={(e) => setCountryCode(e.target.value)}
            value={countryCode}
          >
            {countries.map((c) => (
              <option key={c.code} value={c.code}>
                {c.name}
              </option>
            ))}
          </select>
          <label htmlFor="profile-website">Company website</label>
          <input
            id="profile-website"
            onChange={(e) => setCompanyWebsite(e.target.value)}
            required
            type="url"
            value={companyWebsite}
          />
          <label className="auth-checkbox">
            <input
              checked={marketingConsent}
              onChange={(e) => setMarketingConsent(e.target.checked)}
              type="checkbox"
            />
            <span>Receive product updates by email</span>
          </label>
          <button
            className="auth-button auth-button--primary"
            disabled={busy}
            type="submit"
          >
            {busy ? "Saving…" : "Save profile"}
          </button>
        </form>
      </div>

      <div className="workspace-card" style={{ padding: "24px" }}>
        <p className="auth-eyebrow">CONTACT SECURITY</p>
        <h2 style={{ margin: "4px 0 12px" }}>Change verified email or mobile</h2>
        {!hasRecentAuth ? (
          <div>
            <p style={{ margin: "0 0 12px", color: "#475467", fontSize: "14px" }}>
              Confirm your identity with a one-time code before changing your
              verified email or mobile number.
            </p>
            {stepUpChallengeId ? (
              <form className="auth-form" onSubmit={handleVerifyStepUp}>
                <label htmlFor="step-up-code">
                  6-digit {stepUpChannel} code
                </label>
                <input
                  id="step-up-code"
                  inputMode="numeric"
                  maxLength={6}
                  onChange={(e) =>
                    setStepUpCode(e.target.value.replace(/\D/g, "").slice(0, 6))
                  }
                  required
                  value={stepUpCode}
                />
                <button
                  className="auth-button auth-button--primary"
                  disabled={busy || stepUpCode.length !== 6}
                  type="submit"
                >
                  Confirm identity
                </button>
              </form>
            ) : (
              <div style={{ display: "flex", gap: "12px", flexWrap: "wrap" }}>
                <button
                  className="auth-button auth-button--primary"
                  disabled={busy}
                  onClick={() => void handleRequestStepUp("email")}
                  type="button"
                >
                  Verify via current email
                </button>
                <button
                  className="auth-button"
                  disabled={busy}
                  onClick={() => void handleRequestStepUp("phone")}
                  type="button"
                >
                  Verify via current mobile
                </button>
              </div>
            )}
          </div>
        ) : changeChallengeId ? (
          <form className="auth-form" onSubmit={handleVerifyContactChange}>
            <label htmlFor="contact-change-code">
              6-digit code sent to new {changeChannel}
            </label>
            <input
              id="contact-change-code"
              inputMode="numeric"
              maxLength={6}
              onChange={(e) =>
                setChangeCode(e.target.value.replace(/\D/g, "").slice(0, 6))
              }
              required
              value={changeCode}
            />
            <button
              className="auth-button auth-button--primary"
              disabled={busy || changeCode.length !== 6}
              type="submit"
            >
              Verify and update {changeChannel}
            </button>
          </form>
        ) : (
          <form className="auth-form" onSubmit={handleRequestContactChange}>
            <label htmlFor="change-channel">Contact to change</label>
            <select
              id="change-channel"
              onChange={(e) => setChangeChannel(e.target.value as OtpChannel)}
              value={changeChannel}
            >
              <option value="email">Email address</option>
              <option value="phone">Mobile number</option>
            </select>
            {changeChannel === "email" ? (
              <>
                <label htmlFor="new-email">New email address</label>
                <input
                  id="new-email"
                  onChange={(e) => setNewEmail(e.target.value)}
                  placeholder="new@company.com"
                  required
                  type="email"
                  value={newEmail}
                />
              </>
            ) : (
              <>
                <label htmlFor="new-phone">New mobile number</label>
                <input
                  id="new-phone"
                  onChange={(e) => setNewPhone(e.target.value)}
                  placeholder="9876543210"
                  required
                  type="tel"
                  value={newPhone}
                />
              </>
            )}
            <button
              className="auth-button auth-button--primary"
              disabled={busy}
              type="submit"
            >
              Send verification code
            </button>
          </form>
        )}
      </div>

      <div className="workspace-card" style={{ padding: "24px" }}>
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            gap: "12px",
            flexWrap: "wrap",
          }}
        >
          <div>
            <p className="auth-eyebrow">ACTIVE SESSIONS</p>
            <h2 style={{ margin: "4px 0 8px" }}>Devices &amp; sign-in history</h2>
          </div>
          <button
            className="auth-button"
            disabled={busy}
            onClick={() => void dispatch(signOutAllDevices())}
            type="button"
          >
            Sign out all devices
          </button>
        </div>
        <ul style={{ listStyle: "none", padding: 0, margin: "12px 0", display: "grid", gap: "8px" }}>
          {sessions.map((s) => (
            <li
              key={s.id}
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                padding: "10px 12px",
                border: "1px solid #e4e7ec",
                borderRadius: "8px",
              }}
            >
              <span>
                <ShieldCheck
                  aria-hidden="true"
                  size={15}
                  style={{ display: "inline", marginRight: "6px" }}
                />
                <strong>{s.device_label}</strong>
                {s.is_current ? " (Current session)" : ""}
              </span>
              {!s.is_current && (
                <button
                  className="auth-text-button"
                  disabled={busy}
                  onClick={() => void handleRevokeSession(s.id)}
                  type="button"
                >
                  Revoke
                </button>
              )}
            </li>
          ))}
        </ul>
        {history.length > 0 && (
          <>
            <h3 style={{ fontSize: "14px", margin: "16px 0 8px" }}>
              Recent activity
            </h3>
            <ul style={{ listStyle: "none", padding: 0, margin: 0, display: "grid", gap: "6px", fontSize: "13px", color: "#475467" }}>
              {history.slice(0, 8).map((item) => (
                <li key={item.id}>
                  <strong>{item.event_type}</strong> · {item.outcome}
                  {item.channel ? ` (${item.channel})` : ""} ·{" "}
                  {item.device_label ?? "Browser"}
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
    </div>
  );
}
