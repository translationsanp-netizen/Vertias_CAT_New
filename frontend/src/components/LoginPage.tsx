import React, { useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowLeft,
  Clock,
  Eye,
  EyeOff,
  FileCheck2,
  KeyRound,
  Languages,
  Lock,
  LogIn,
  ShieldCheck,
} from "lucide-react";
import { api } from "../api/client";
import {
  resolvePostLoginDestination,
  useAuth,
} from "../auth/AuthContext";
import { SessionLoadingScreen } from "../auth/RequireAuth";
import { useRouter } from "../router";
import type { SsoAvailabilityDto } from "../types/cat";
import { ApiClientError } from "../types/cat";
import type { MfaEnrollmentStartResponse } from "../types/cat";
import {
  LocalMfaQrSetupPanel,
  OneTimeRecoveryCodesPanel,
} from "./MfaQrAndRecoveryCard";

export const LoginPage: React.FC = () => {
  const { navigate } = useRouter();
  const {
    status,
    auth,
    sessionNotice,
    connectionError,
    intendedPath,
    pendingMfaChallenge,
    clearSessionNotice,
    signIn,
    completeMfaSignIn,
    commitPreSessionEnrollment,
    cancelPendingMfaChallenge,
    refreshIdentity,
    signOut,
    beginSsoSignIn,
    redeemSsoHandoff,
    ssoError,
    clearSsoError,
  } = useAuth();
  const { searchParams } = useRouter();

  /* ── Federated sign-in (Phase 24) ─────────────────────────────────────────
     Two halves, and the split matters:

     `sso=complete` is what the callback redirect carries after a **successful** authorization. It is a marker,
     not a credential: the one-shot handoff is an `HttpOnly` cookie scoped to the API's SSO routes, which this
     page cannot read, cannot log and cannot put back into a URL. `POST /api/v1/auth/sso/handoff` redeems it once
     and answers with the ordinary login payload — which is why neither the handoff nor the session token is ever
     in a URL.

     `sso_error` is what it carries after a refusal. The platform does not disclose the reason (it is on the
     security ledger); this maps the code to words a person can act on. */
  const ssoComplete = searchParams.get("sso") === "complete";
  const ssoErrorCode = searchParams.get("sso_error");
  const returnPathFromCallback = searchParams.get("return_path");

  const [organisationSlug, setOrganisationSlug] = useState("");
  const [ssoAvailability, setSsoAvailability] = useState<SsoAvailabilityDto | null>(null);
  const [ssoBusy, setSsoBusy] = useState(false);
  const [handoffBusy, setHandoffBusy] = useState(ssoComplete);
  // The handoff is single-use, so a second attempt in the same mount must not burn it. React 18's strict mode
  // double-invokes effects in development; the ref makes that harmless. A reload is a genuine second attempt and
  // is refused by the API with 410, which is the honest answer: that sign-in is spent.
  const redeemedRef = useRef(false);

  useEffect(() => {
    if (!ssoComplete) return;
    if (redeemedRef.current) return;
    redeemedRef.current = true;
    setHandoffBusy(true);
    void redeemSsoHandoff().finally(() => setHandoffBusy(false));
  }, [ssoComplete, redeemSsoHandoff]);

  useEffect(() => {
    if (!ssoErrorCode) return;
    clearSsoError();
  }, [ssoErrorCode, clearSsoError]);

  const handleSsoStart = async (event: React.FormEvent) => {
    event.preventDefault();
    const slug = organisationSlug.trim().toLowerCase();
    if (!slug) {
      setErrorMessage("Enter your organisation's workspace slug to use single sign-on.");
      return;
    }
    setSsoBusy(true);
    setErrorMessage(null);
    try {
      await beginSsoSignIn(slug, returnPathFromCallback);
    } finally {
      setSsoBusy(false);
    }
  };

  // Availability is advisory and discloses almost nothing: whether SSO exists for a slug, and a display name.
  useEffect(() => {
    const slug = organisationSlug.trim().toLowerCase();
    if (!slug) {
      setSsoAvailability(null);
      return;
    }
    const timer = window.setTimeout(async () => {
      try {
        setSsoAvailability(await api.getSsoAvailability(slug));
      } catch {
        setSsoAvailability(null);
      }
    }, 250);
    return () => window.clearTimeout(timer);
  }, [organisationSlug]);

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  // Ephemeral React-only MFA verification & enrollment state (never written to localStorage)
  const [mfaMode, setMfaMode] = useState<"totp" | "recovery">("totp");
  const [mfaCode, setMfaCode] = useState("");
  const [enrollSetup, setEnrollSetup] = useState<MfaEnrollmentStartResponse | null>(null);
  const [enrollCode, setEnrollCode] = useState("");
  const [postEnrollSession, setPostEnrollSession] = useState<{
    recoveryCodes: string[];
    accessToken: string;
    expiresAt?: string | null;
  } | null>(null);
  const [challengeRemainingSec, setChallengeRemainingSec] = useState<number | null>(null);

  useEffect(() => {
    if (!pendingMfaChallenge || postEnrollSession) {
      setChallengeRemainingSec(null);
      return;
    }
    const parsedExpMs = Date.parse(pendingMfaChallenge.expiresAt);
    const targetExpMs = Number.isNaN(parsedExpMs)
      ? Date.now() + pendingMfaChallenge.expiresInSeconds * 1000
      : parsedExpMs;

    const tick = () => {
      const remSec = Math.ceil((targetExpMs - Date.now()) / 1000);
      if (remSec <= 0) {
        setChallengeRemainingSec(0);
        setEnrollSetup(null);
        setEnrollCode("");
        setMfaCode("");
        cancelPendingMfaChallenge();
        setErrorMessage(
          "Your 5-minute MFA verification challenge has expired. Please sign in again."
        );
        return false;
      }
      setChallengeRemainingSec(remSec);
      return true;
    };

    if (!tick()) return;
    const intervalId = window.setInterval(() => {
      if (!tick()) {
        window.clearInterval(intervalId);
      }
    }, 1000);
    return () => {
      window.clearInterval(intervalId);
    };
  }, [pendingMfaChallenge, postEnrollSession, cancelPendingMfaChallenge]);

  const formattedCountdown =
    challengeRemainingSec !== null
      ? `${String(Math.floor(challengeRemainingSec / 60)).padStart(2, "0")}:${String(
          challengeRemainingSec % 60
        ).padStart(2, "0")}`
      : null;

  useEffect(() => {
    if (status === "authenticated" && auth && !postEnrollSession) {
      const target = resolvePostLoginDestination(intendedPath, auth.user.role);
      navigate(target, { replace: true });
    }
  }, [status, auth, intendedPath, navigate, postEnrollSession]);

  // Clear ephemeral MFA inputs whenever challenge resets
  useEffect(() => {
    if (!pendingMfaChallenge && !postEnrollSession) {
      setMfaMode("totp");
      setMfaCode("");
      setEnrollSetup(null);
      setEnrollCode("");
    }
  }, [pendingMfaChallenge, postEnrollSession]);

  if (status === "checking" && !submitting && !postEnrollSession) {
    return (
      <SessionLoadingScreen
        connectionError={connectionError}
        onRetry={() => {
          void refreshIdentity();
        }}
        onResetToLogin={() => {
          void signOut();
        }}
      />
    );
  }

  if (status === "authenticated" && auth && !postEnrollSession) {
    return <SessionLoadingScreen message="Opening your workspace…" />;
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmedEmail = email.trim();
    if (!trimmedEmail || !password) {
      setErrorMessage("Please enter both your email address and password.");
      return;
    }

    setSubmitting(true);
    setErrorMessage(null);
    clearSessionNotice();
    try {
      await signIn(trimmedEmail, password);
      setPassword("");
    } catch (err) {
      setErrorMessage(
        err instanceof Error
          ? err.message
          : "Authentication failed. Please verify your credentials and try again."
      );
    } finally {
      setSubmitting(false);
    }
  };

  const handleMfaChallengeSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const clean = mfaCode.trim();
    if (!clean) {
      setErrorMessage(
        mfaMode === "totp"
          ? "Please enter the 6-digit code from your authenticator app."
          : "Please enter a single-use recovery code."
      );
      return;
    }
    setSubmitting(true);
    setErrorMessage(null);
    try {
      await completeMfaSignIn(clean);
      setMfaCode("");
    } catch (err) {
      setErrorMessage(
        err instanceof Error
          ? err.message
          : "Invalid verification code. Please try again."
      );
    } finally {
      setSubmitting(false);
    }
  };

  const handleStartMandatoryEnrollment = async () => {
    if (!pendingMfaChallenge) return;
    setSubmitting(true);
    setErrorMessage(null);
    try {
      const setup = await api.startMfaEnrollment({
        challenge_token: pendingMfaChallenge.challengeToken,
      });
      setEnrollSetup(setup);
      setEnrollCode("");
    } catch (err) {
      if (err instanceof ApiClientError && err.errorCode === "MFA_CHALLENGE_INVALID") {
        cancelPendingMfaChallenge();
        setErrorMessage(
          "Your enrollment session expired. Please sign in with your password again."
        );
      } else {
        setErrorMessage(
          err instanceof Error
            ? err.message
            : "Could not start authenticator setup. Please try again."
        );
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleConfirmMandatoryEnrollment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!pendingMfaChallenge || enrollCode.length !== 6) return;
    setSubmitting(true);
    setErrorMessage(null);
    try {
      const confirmed = await api.confirmMfaEnrollment({
        challenge_token: pendingMfaChallenge.challengeToken,
        code: enrollCode,
      });
      // Immediately scrub TOTP secret & otpauth URI from memory
      setEnrollSetup(null);
      setEnrollCode("");
      if (confirmed.access_token) {
        setPostEnrollSession({
          recoveryCodes: confirmed.recovery_codes,
          accessToken: confirmed.access_token,
          expiresAt: confirmed.expires_at ?? null,
        });
      }
    } catch (err) {
      if (err instanceof ApiClientError && err.errorCode === "MFA_CHALLENGE_INVALID") {
        setEnrollSetup(null);
        setEnrollCode("");
        cancelPendingMfaChallenge();
        setErrorMessage(
          "Your enrollment challenge expired or exceeded its attempt limit. Please sign in again."
        );
      } else {
        setErrorMessage(
          err instanceof Error
            ? err.message
            : "Invalid 6-digit authenticator code. Please verify and try again."
        );
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleCancelChallenge = () => {
    setErrorMessage(null);
    setMfaCode("");
    setEnrollSetup(null);
    setEnrollCode("");
    cancelPendingMfaChallenge();
  };

  return (
    <div className="login-viewport" data-testid="login-page">
      <div className="login-shell">
        {/* Institutional Platform Identity Column (Desktop) */}
        <aside className="login-institutional-aside" aria-label="Platform overview">
          <div>
            <div className="login-aside-brand">
              <span className="login-brand-mark">TMU</span>
              <div>
                <div style={{ fontWeight: 700, fontSize: 15, color: "#ffffff" }}>
                  TMU CAT Studio
                </div>
                <div style={{ fontSize: 11.5, color: "#94a3b8" }}>
                  Translation Management Unit
                </div>
              </div>
            </div>

            <h2 className="login-aside-headline">
              Enterprise Document Translation &amp; Localization Workspace
            </h2>
            <p className="login-aside-copy">
              Authoritative OOXML document preservation, bilingual Translation Memory,
              controlled terminology, and role-governed linguistic quality assurance.
            </p>

            <ul className="login-capability-list">
              <li className="login-capability-item">
                <span className="login-capability-dot" aria-hidden="true">
                  <FileCheck2 size={12} />
                </span>
                <span>
                  Lossless Microsoft Word (<code>.docx</code>) structure, inline tag gates,
                  and SHA-256 verified artifacts
                </span>
              </li>
              <li className="login-capability-item">
                <span className="login-capability-dot" aria-hidden="true">
                  <Languages size={12} />
                </span>
                <span>
                  Native bidirectional Dari (<code>fa-AF</code>), Pashto (<code>ps-AF</code>),
                  and multilingual CAT editing
                </span>
              </li>
              <li className="login-capability-item">
                <span className="login-capability-dot" aria-hidden="true">
                  <ShieldCheck size={12} />
                </span>
                <span>
                  Authenticated session security, RFC 6238 Multi-Factor Authentication, and
                  role-based workflows
                </span>
              </li>
            </ul>
          </div>

          <div className="login-aside-footer">
            <span>Isolated Enterprise Workspace</span>
            <span>OOXML · XLIFF · TMX · TBX</span>
          </div>
        </aside>

        {/* Sign-In Form Panel */}
        <main className="login-form-panel">
          <div className="login-mobile-brand">
            <span className="login-brand-mark">TMU</span>
            <div>
              <div style={{ fontWeight: 700, fontSize: 15, color: "var(--navy-900)" }}>
                TMU CAT Studio
              </div>
              <div style={{ fontSize: 11.5, color: "var(--text-secondary)" }}>
                Enterprise Localization Platform
              </div>
            </div>
          </div>

          <div className="login-eyebrow">
            <Lock size={11} /> Authenticated Workspace Access
          </div>

          {postEnrollSession ? (
            <div data-testid="login-mfa-post-enroll-recovery">
              <h1 className="login-title">Multi-Factor Authentication Enabled</h1>
              <p className="login-subtitle">
                Save your 10 single-use recovery codes before opening your workspace.
              </p>
              <OneTimeRecoveryCodesPanel
                codes={postEnrollSession.recoveryCodes}
                acknowledgeLabel="I Have Saved My Recovery Codes — Continue to Workspace"
                onAcknowledge={() => {
                  const { accessToken, expiresAt } = postEnrollSession;
                  setPostEnrollSession(null);
                  void commitPreSessionEnrollment(accessToken, expiresAt);
                }}
              />
            </div>
          ) : pendingMfaChallenge?.mfaEnrollmentRequired ? (
            <div data-testid="login-mfa-mandatory-enroll-step">
              <h1 className="login-title">Set Up Required Multi-Factor Authentication</h1>
              <p className="login-subtitle">
                Your organization requires RFC 6238 Multi-Factor Authentication (MFA) for your
                role before an active workspace session can be issued.
              </p>
              {formattedCountdown && (
                <div
                  data-testid="login-mfa-countdown"
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 6,
                    fontSize: 12,
                    color: "var(--text-muted)",
                    marginBottom: 12,
                  }}
                >
                  <Clock size={13} />
                  <span>Challenge expires in {formattedCountdown}</span>
                </div>
              )}

              {errorMessage && (
                <div
                  className="banner banner-error"
                  role="alert"
                  data-testid="login-error-banner"
                  style={{ marginBottom: 16 }}
                >
                  <AlertCircle size={15} style={{ flexShrink: 0, marginTop: 1 }} />
                  <span>{errorMessage}</span>
                </div>
              )}

              {!enrollSetup ? (
                <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                  <button
                    type="button"
                    className="login-submit-btn"
                    data-testid="login-start-mandatory-mfa-btn"
                    disabled={submitting}
                    onClick={() => void handleStartMandatoryEnrollment()}
                  >
                    <ShieldCheck size={15} />
                    <span>
                      {submitting
                        ? "Preparing Authenticator Setup…"
                        : "Generate Authenticator QR & Setup Key"}
                    </span>
                  </button>
                  <button
                    type="button"
                    className="btn"
                    onClick={handleCancelChallenge}
                    disabled={submitting}
                  >
                    <ArrowLeft size={14} /> Use a Different Account
                  </button>
                </div>
              ) : (
                <LocalMfaQrSetupPanel
                  otpauthUri={enrollSetup.otpauth_uri}
                  secret={enrollSetup.secret}
                  accountName={enrollSetup.account_name}
                  issuer={enrollSetup.issuer}
                  code={enrollCode}
                  onCodeChange={(v) => {
                    setEnrollCode(v);
                    if (errorMessage) setErrorMessage(null);
                  }}
                  onConfirm={handleConfirmMandatoryEnrollment}
                  onCancel={handleCancelChallenge}
                  busy={submitting}
                  submitLabel="Confirm MFA & Sign In"
                />
              )}
            </div>
          ) : pendingMfaChallenge ? (
            <div data-testid="login-mfa-challenge-step">
              <h1 className="login-title">Two-Step Verification</h1>
              <p className="login-subtitle">
                {mfaMode === "totp"
                  ? "Enter the current 6-digit verification code from your authenticator app."
                  : "Enter one of your unused single-use recovery codes (XXXX-XXXX-XXXX)."}
              </p>
              {formattedCountdown && (
                <div
                  data-testid="login-mfa-countdown"
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 6,
                    fontSize: 12,
                    color: "var(--text-muted)",
                    marginBottom: 12,
                  }}
                >
                  <Clock size={13} />
                  <span>Challenge expires in {formattedCountdown}</span>
                </div>
              )}

              {errorMessage && (
                <div
                  className="banner banner-error"
                  role="alert"
                  data-testid="login-error-banner"
                  style={{ marginBottom: 16 }}
                >
                  <AlertCircle size={15} style={{ flexShrink: 0, marginTop: 1 }} />
                  <span>{errorMessage}</span>
                </div>
              )}

              <form onSubmit={handleMfaChallengeSubmit} noValidate>
                <div className="login-field-group">
                  <label className="field-label" htmlFor="login-mfa-code">
                    {mfaMode === "totp" ? "Authenticator 6-Digit Code" : "Single-Use Recovery Code"}
                  </label>
                  <input
                    id="login-mfa-code"
                    data-testid="login-mfa-code-input"
                    type="text"
                    inputMode={mfaMode === "totp" ? "numeric" : "text"}
                    autoComplete="one-time-code"
                    maxLength={mfaMode === "totp" ? 6 : 24}
                    className="login-input"
                    style={{
                      fontFamily: "monospace",
                      letterSpacing: mfaMode === "totp" ? "0.2em" : "0.08em",
                    }}
                    placeholder={mfaMode === "totp" ? "000000" : "XXXX-XXXX-XXXX"}
                    autoFocus
                    value={mfaCode}
                    onChange={(e) => {
                      const raw = e.target.value;
                      setMfaCode(
                        mfaMode === "totp"
                          ? raw.replace(/\D+/g, "").slice(0, 6)
                          : raw.toUpperCase()
                      );
                      if (errorMessage) setErrorMessage(null);
                    }}
                    disabled={submitting}
                    required
                  />
                </div>

                <button
                  type="submit"
                  className="login-submit-btn"
                  data-testid="login-mfa-submit-btn"
                  disabled={submitting}
                  aria-busy={submitting}
                >
                  {submitting ? (
                    <>
                      <span className="auth-spinner light" aria-hidden="true" />
                      <span>Verifying…</span>
                    </>
                  ) : (
                    <>
                      <ShieldCheck size={15} />
                      <span>Verify &amp; Open Workspace</span>
                    </>
                  )}
                </button>
              </form>

              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  marginTop: 14,
                  gap: 8,
                  flexWrap: "wrap",
                }}
              >
                <button
                  type="button"
                  className="btn btn-xs"
                  data-testid="login-mfa-toggle-recovery-btn"
                  onClick={() => {
                    setMfaMode((prev) => (prev === "totp" ? "recovery" : "totp"));
                    setMfaCode("");
                    setErrorMessage(null);
                  }}
                  disabled={submitting}
                >
                  <KeyRound size={12} />{" "}
                  {mfaMode === "totp"
                    ? "Use a recovery code instead"
                    : "Use 6-digit authenticator code"}
                </button>
                <button
                  type="button"
                  className="btn btn-xs"
                  data-testid="login-mfa-cancel-btn"
                  onClick={handleCancelChallenge}
                  disabled={submitting}
                >
                  <ArrowLeft size={12} /> Different account
                </button>
              </div>
            </div>
          ) : (
            <>
              <h1 className="login-title">Sign in to TMU CAT Studio</h1>
              <p className="login-subtitle">
                Enter your authorized workspace credentials to access projects, translation
                memories, and document workflows.
              </p>

              {sessionNotice && !errorMessage && (
                <div
                  className="banner banner-warning"
                  role="status"
                  data-testid="session-expired-banner"
                  style={{ marginBottom: 16 }}
                >
                  <Clock size={15} style={{ flexShrink: 0, marginTop: 1 }} />
                  <span>{sessionNotice}</span>
                </div>
              )}

              {errorMessage && (
                <div
                  className="banner banner-error"
                  role="alert"
                  data-testid="login-error-banner"
                  style={{ marginBottom: 16 }}
                >
                  <AlertCircle size={15} style={{ flexShrink: 0, marginTop: 1 }} />
                  <span>{errorMessage}</span>
                </div>
              )}

              {/* ── Federated sign-in ─────────────────────────────────────────────
                  Shown above the password form because for an SSO-enforced tenant it is the *only* way in, and
                  an administrator who has to scroll past a password box to find it will conclude it is missing.
                  The password form stays visible: `admin` and `platform_admin` are break-glass by design, and a
                  tenant must be repairable while its identity provider is down. */}
              <form onSubmit={handleSsoStart} noValidate data-testid="sso-form">
                <div className="login-field-group">
                  <label className="field-label" htmlFor="login-organisation">
                    Organisation workspace slug
                  </label>
                  <div className="password-field-wrapper">
                    <input
                      id="login-organisation"
                      name="organisation"
                      className="login-input"
                      placeholder="your-organisation"
                      autoComplete="organization"
                      value={organisationSlug}
                      onChange={(e) => {
                        setOrganisationSlug(e.target.value);
                        if (errorMessage) setErrorMessage(null);
                      }}
                      disabled={ssoBusy || handoffBusy}
                      data-testid="sso-organisation-input"
                    />
                  </div>
                  {ssoAvailability?.available && (
                    <div className="kpi-meta" data-testid="sso-availability">
                      {ssoAvailability.display_name
                        ? `Continue with ${ssoAvailability.display_name}`
                        : "This workspace uses single sign-on. Enter the workspace slug to continue."}
                    </div>
                  )}
                </div>
                <button
                  type="submit"
                  className="login-submit-btn"
                  data-testid="sso-submit-btn"
                  disabled={ssoBusy || handoffBusy || !organisationSlug.trim()}
                  aria-busy={ssoBusy}
                >
                  {ssoBusy ? (
                    <>
                      <span className="auth-spinner light" aria-hidden="true" />
                      <span>Redirecting…</span>
                    </>
                  ) : (
                    <>
                      <ShieldCheck size={15} />
                      <span>Sign in with your organisation</span>
                    </>
                  )}
                </button>
                <p className="kpi-meta" data-testid="sso-breakglass-note">
                  Administrators can always still sign in with a password while single sign-on is unavailable.
                </p>
              </form>

              <div className="login-divider" role="separator" aria-label="or">
                <span>or sign in with a password</span>
              </div>

              {handoffBusy && (
                <div className="banner banner-info" role="status" data-testid="sso-completing">
                  <span className="auth-spinner" aria-hidden="true" />
                  <span>Completing single sign-on…</span>
                </div>
              )}

              {(ssoError || ssoErrorCode) && (
                <div
                  className="banner banner-error"
                  role="alert"
                  data-testid="sso-error-banner"
                >
                  <AlertCircle size={15} style={{ flexShrink: 0, marginTop: 1 }} />
                  <span>
                    {ssoError ||
                      "Single sign-on did not complete. Please try again, or sign in with your password."}
                  </span>
                </div>
              )}

              <form onSubmit={handleSubmit} noValidate>
                <div className="login-field-group">
                  <label className="field-label" htmlFor="login-email">
                    Email Address
                  </label>
                  <input
                    id="login-email"
                    name="email"
                    type="email"
                    className="login-input"
                    placeholder="name@organisation.org"
                    autoComplete="username"
                    autoFocus
                    value={email}
                    onChange={(e) => {
                      setEmail(e.target.value);
                      if (errorMessage) setErrorMessage(null);
                    }}
                    disabled={submitting}
                    required
                  />
                </div>

                <div className="login-field-group">
                  <label className="field-label" htmlFor="login-password">
                    Password
                  </label>
                  <div className="password-field-wrapper">
                    <input
                      id="login-password"
                      name="password"
                      type={showPassword ? "text" : "password"}
                      className="login-input"
                      placeholder="Enter your password"
                      autoComplete="current-password"
                      value={password}
                      onChange={(e) => {
                        setPassword(e.target.value);
                        if (errorMessage) setErrorMessage(null);
                      }}
                      disabled={submitting}
                      required
                    />
                    <button
                      type="button"
                      className="password-toggle-btn"
                      data-testid="toggle-password-visibility"
                      aria-label={showPassword ? "Hide password" : "Show password"}
                      aria-pressed={showPassword}
                      onClick={() => setShowPassword((prev) => !prev)}
                      tabIndex={0}
                    >
                      {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
                    </button>
                  </div>
                </div>

                <button
                  type="submit"
                  className="login-submit-btn"
                  data-testid="login-submit-btn"
                  disabled={submitting}
                  aria-busy={submitting}
                >
                  {submitting ? (
                    <>
                      <span className="auth-spinner light" aria-hidden="true" />
                      <span>Signing in…</span>
                    </>
                  ) : (
                    <>
                      <LogIn size={15} />
                      <span>Sign In to Workspace</span>
                    </>
                  )}
                </button>
              </form>
            </>
          )}

          <div className="login-security-note">
            <ShieldCheck size={14} style={{ color: "var(--cyan-700)", flexShrink: 0 }} />
            <span>
              Protected by revocable server-validated Bearer sessions and RFC 6238 Multi-Factor
              Authentication. Contact your workspace administrator for account provisioning or
              recovery assistance.
            </span>
          </div>
        </main>
      </div>
    </div>
  );
};
