import React, { useEffect, useState } from "react";
import {
  AlertCircle,
  Clock,
  Eye,
  EyeOff,
  FileCheck2,
  Languages,
  Lock,
  LogIn,
  ShieldCheck,
} from "lucide-react";
import {
  resolvePostLoginDestination,
  useAuth,
} from "../auth/AuthContext";
import { SessionLoadingScreen } from "../auth/RequireAuth";
import { useRouter } from "../router";

export const LoginPage: React.FC = () => {
  const { navigate } = useRouter();
  const {
    status,
    auth,
    sessionNotice,
    connectionError,
    intendedPath,
    clearSessionNotice,
    signIn,
    refreshIdentity,
    signOut,
  } = useAuth();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  useEffect(() => {
    if (status === "authenticated" && auth) {
      const target = resolvePostLoginDestination(intendedPath, auth.user.role);
      navigate(target, { replace: true });
    }
  }, [status, auth, intendedPath, navigate]);

  if (status === "checking" && !submitting) {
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

  if (status === "authenticated" && auth) {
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
                  Authenticated session security and role-based workflows across
                  Translators, Reviewers, PMs, and Administrators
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

          <div className="login-security-note">
            <ShieldCheck size={14} style={{ color: "var(--cyan-700)", flexShrink: 0 }} />
            <span>
              Protected by revocable server-validated Bearer sessions. Contact your workspace
              administrator for account provisioning or password resets.
            </span>
          </div>
        </main>
      </div>
    </div>
  );
};
