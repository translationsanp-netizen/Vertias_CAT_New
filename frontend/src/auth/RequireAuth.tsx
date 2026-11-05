import React, { useEffect } from "react";
import { AlertTriangle, ArrowLeft, LogOut, RefreshCw, ShieldAlert } from "lucide-react";
import { clearStoredSession } from "../api/client";
import { useRouter } from "../router";
import { formatUserRoleLabel } from "../types/cat";
import type { UserRole } from "../types/cat";
import { getDefaultRouteForRole, useAuth } from "./AuthContext";

export const SessionLoadingScreen: React.FC<{
  message?: string;
  connectionError?: string | null;
  onRetry?: () => void;
  onResetToLogin?: () => void;
}> = ({
  message = "Validating authenticated workspace session…",
  connectionError = null,
  onRetry,
  onResetToLogin,
}) => {
  return (
    <div
      className="auth-loading-screen"
      data-testid="auth-loading-screen"
      role="status"
      aria-live="polite"
    >
      <div className="auth-loading-card">
        <div className="login-brand-mark" aria-hidden="true">
          TMU
        </div>
        <div style={{ fontWeight: 700, fontSize: 15, color: "var(--navy-900)" }}>
          TMU CAT Studio
        </div>

        {connectionError ? (
          <>
            <div
              className="banner banner-error"
              role="alert"
              style={{ margin: "4px 0", textAlign: "left", width: "100%" }}
            >
              <AlertTriangle size={15} style={{ flexShrink: 0, marginTop: 1 }} />
              <span>{connectionError}</span>
            </div>
            <div style={{ display: "flex", gap: 8, width: "100%", justifyContent: "center" }}>
              {onRetry && (
                <button type="button" className="btn btn-primary" onClick={onRetry}>
                  <RefreshCw size={14} /> Retry Verification
                </button>
              )}
              {onResetToLogin && (
                <button type="button" className="btn" onClick={onResetToLogin}>
                  <LogOut size={14} /> Return to Sign In
                </button>
              )}
            </div>
          </>
        ) : (
          <div
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 10,
              fontSize: 13,
              color: "var(--text-secondary)",
            }}
          >
            <span className="auth-spinner" aria-hidden="true" />
            <span>{message}</span>
          </div>
        )}
      </div>
    </div>
  );
};

interface RequireAuthProps {
  allowedRoles?: UserRole[];
  children: React.ReactNode;
}

export const RequireAuth: React.FC<RequireAuthProps> = ({ allowedRoles, children }) => {
  const { pathname, search, navigate } = useRouter();
  const {
    status,
    auth,
    connectionError,
    setIntendedPath,
    refreshIdentity,
    signOut,
  } = useAuth();

  useEffect(() => {
    if (status === "unauthenticated") {
      if (pathname !== "/login" && !pathname.startsWith("/login/")) {
        setIntendedPath(`${pathname}${search}`);
      }
      navigate("/login", { replace: true });
    }
  }, [status, pathname, search, setIntendedPath, navigate]);

  if (status === "checking") {
    return (
      <SessionLoadingScreen
        connectionError={connectionError}
        onRetry={() => {
          void refreshIdentity();
        }}
        onResetToLogin={() => {
          clearStoredSession();
          void signOut();
        }}
      />
    );
  }

  if (status !== "authenticated" || !auth) {
    return <SessionLoadingScreen message="Redirecting to sign in…" />;
  }

  const roleSatisfied =
    !allowedRoles ||
    allowedRoles.includes(auth.user.role) ||
    (auth.user.role === "platform_admin" && allowedRoles.includes("admin"));

  if (!roleSatisfied && allowedRoles) {
    return (
      <div className="page-container" data-testid="role-access-restricted">
        <div
          className="card"
          style={{
            maxWidth: 560,
            margin: "36px auto",
            borderTop: "3px solid var(--warning)",
          }}
        >
          <div className="card-header">
            <h1
              className="card-title"
              style={{ display: "flex", alignItems: "center", gap: 8 }}
            >
              <ShieldAlert size={16} style={{ color: "var(--warning)" }} />
              Role Access Restricted
            </h1>
          </div>
          <div className="card-body">
            <p style={{ marginTop: 0, color: "var(--text-secondary)", lineHeight: 1.55 }}>
              Your account is authenticated as{" "}
              <strong>{formatUserRoleLabel(auth.user.role)}</strong> ({auth.user.email}), which
              does not include permissions for this governance module.
            </p>
            <p style={{ color: "var(--text-secondary)", fontSize: 12.5, marginBottom: 16 }}>
              Required role:{" "}
              <strong>{allowedRoles.map(formatUserRoleLabel).join(" or ")}</strong>.
            </p>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => navigate(getDefaultRouteForRole(auth.user.role))}
            >
              <ArrowLeft size={14} />{" "}
              {auth.user.role === "client"
                ? "Return to Client Handover Portal"
                : "Return to Operational Dashboard"}
            </button>
          </div>
        </div>
      </div>
    );
  }

  return <>{children}</>;
};
