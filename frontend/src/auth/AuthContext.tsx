import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  api,
  AUTH_SESSION_EXPIRED_EVENT,
  clearStoredSession,
  consumeExpiredSessionDetection,
  getStoredSessionExpiresAt,
  getStoredSessionToken,
  SESSION_STORAGE_KEY,
  setStoredSessionToken,
} from "../api/client";
import { useRouter } from "../router";
import { ApiClientError, isOrgManagerRole } from "../types/cat";
import type { ActorSummary, AuthMeResponse, UserRole } from "../types/cat";

export type AuthStatus = "checking" | "authenticated" | "unauthenticated";

export interface PendingMfaChallengeState {
  status: "mfa_required" | "mfa_enrollment_required";
  challengeToken: string;
  mfaEnrollmentRequired: boolean;
  expiresAt: string;
  expiresInSeconds: number;
  methods: string[];
}

export interface AuthContextValue {
  status: AuthStatus;
  auth: AuthMeResponse | null;
  actors: ActorSummary[];
  sessionNotice: string | null;
  connectionError: string | null;
  intendedPath: string | null;
  pendingMfaChallenge: PendingMfaChallengeState | null;
  setIntendedPath: (path: string | null) => void;
  clearSessionNotice: () => void;
  signIn: (email: string, password: string) => Promise<AuthMeResponse | null>;
  beginSsoSignIn: (organisationSlug: string, returnPath?: string | null) => Promise<boolean>;
  redeemSsoHandoff: () => Promise<AuthMeResponse | null>;
  ssoError: string | null;
  clearSsoError: () => void;
  completeMfaSignIn: (code: string) => Promise<AuthMeResponse>;
  commitPreSessionEnrollment: (
    accessToken: string,
    expiresAt?: string | null
  ) => Promise<AuthMeResponse>;
  cancelPendingMfaChallenge: () => void;
  signOut: () => Promise<void>;
  refreshIdentity: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function getDefaultRouteForRole(role: UserRole): string {
  if (role === "client") {
    return "/handover";
  }
  return "/dashboard";
}

export function canRoleAccessPath(pathname: string, role: UserRole): boolean {
  if (role === "client") {
    return (
      pathname === "/handover" ||
      pathname.startsWith("/handover/") ||
      pathname === "/settings"
    );
  }
  if (
    pathname === "/admin" ||
    pathname.startsWith("/admin/") ||
    pathname === "/handover" ||
    pathname.startsWith("/handover/") ||
    pathname === "/deliveries" ||
    pathname.startsWith("/deliveries/") ||
    pathname === "/reports" ||
    pathname.startsWith("/reports/")
  ) {
    return isOrgManagerRole(role);
  }
  if (pathname === "/reviews" || pathname.startsWith("/reviews/")) {
    return isOrgManagerRole(role) || role === "reviewer";
  }
  return true;
}

export function resolvePostLoginDestination(
  intendedPath: string | null,
  role: UserRole
): string {
  const fallback = getDefaultRouteForRole(role);
  if (!intendedPath) return fallback;
  const trimmed = intendedPath.trim();
  if (
    !trimmed.startsWith("/") ||
    trimmed.startsWith("//") ||
    trimmed === "/login" ||
    trimmed.startsWith("/login?")
  ) {
    return fallback;
  }
  const pathOnly = trimmed.split("?")[0] || "/dashboard";
  if (!canRoleAccessPath(pathOnly, role)) {
    return fallback;
  }
  return trimmed;
}

export function formatSafeAuthError(err: unknown): string {
  if (err instanceof ApiClientError) {
    if (err.status === 401 || err.status === 403 || err.status === 429) {
      return "Invalid email address or password. Please verify your credentials and try again.";
    }
    if (err.status === 400 || err.status === 422) {
      return "Please enter a valid workspace email address and password.";
    }
    return "Unable to reach the authentication service. Please try again in a moment.";
  }
  return "Unable to complete sign-in right now. Please check your connection and try again.";
}

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { pathname, search, navigate } = useRouter();
  const [status, setStatus] = useState<AuthStatus>("checking");
  const [auth, setAuth] = useState<AuthMeResponse | null>(null);
  const [actors, setActors] = useState<ActorSummary[]>([]);
  const [sessionNotice, setSessionNotice] = useState<string | null>(null);
  const [connectionError, setConnectionError] = useState<string | null>(null);
  const [intendedPath, setIntendedPath] = useState<string | null>(null);
  const [pendingMfaChallenge, setPendingMfaChallenge] =
    useState<PendingMfaChallengeState | null>(null);
  //: Why a federated sign-in was refused. The backend deliberately does not say: the *reason* is on the
  //: security ledger, and the redirect carries only a code. This is the one place a code becomes words.
  const [ssoError, setSsoError] = useState<string | null>(null);

  const locationRef = useRef({ pathname, search });
  locationRef.current = { pathname, search };

  const loadAuthenticatedIdentity = useCallback(async (): Promise<AuthMeResponse> => {
    const me = await api.getAuthMe();
    if (!me?.user?.id || me.auth_method !== "session") {
      throw new ApiClientError(401, {}, "Valid authenticated session required.");
    }
    const actorRes =
      me.user.role === "client"
        ? { dev_quick_switch_enabled: false, items: [] as ActorSummary[] }
        : await api
            .listActors()
            .catch(() => ({ dev_quick_switch_enabled: false, items: [] as ActorSummary[] }));
    setAuth(me);
    setActors(actorRes.items);
    setConnectionError(null);
    setStatus("authenticated");
    return me;
  }, []);

  const refreshIdentity = useCallback(async (): Promise<void> => {
    const token = getStoredSessionToken();
    if (!token) {
      const wasLocallyExpired = consumeExpiredSessionDetection();
      setAuth(null);
      setActors([]);
      setConnectionError(null);
      if (wasLocallyExpired) {
        setSessionNotice("Your session has expired. Please sign in again.");
      }
      setStatus("unauthenticated");
      return;
    }

    setStatus((prev) => (prev === "authenticated" ? prev : "checking"));
    try {
      await loadAuthenticatedIdentity();
    } catch (err) {
      if (err instanceof ApiClientError && (err.status === 401 || err.status === 403)) {
        clearStoredSession();
        setAuth(null);
        setActors([]);
        setConnectionError(null);
        if (
          err.errorCode === "MFA_ENROLLMENT_REQUIRED" ||
          err.errorCode === "MFA_REQUIRED"
        ) {
          setSessionNotice(
            "Your organization requires Multi-Factor Authentication (MFA) for your role. Please sign in to verify or enroll your authenticator."
          );
        } else {
          setSessionNotice(
            err.status === 403
              ? "Your account has been deactivated by an administrator."
              : "Your session has expired or is no longer valid. Please sign in again."
          );
        }
        setStatus("unauthenticated");
      } else {
        setAuth(null);
        setActors([]);
        setConnectionError(
          "Unable to verify your workspace session with the TMU CAT Studio service. Please retry or sign in again."
        );
        setStatus("checking");
      }
    }
  }, [loadAuthenticatedIdentity]);

  useEffect(() => {
    void refreshIdentity();
  }, [refreshIdentity]);

  useEffect(() => {
    const onSessionExpired = (ev: Event) => {
      const detail = (ev as CustomEvent<{ path?: string; reason?: string }>).detail;
      const currentFull = `${locationRef.current.pathname}${locationRef.current.search}`;
      if (
        locationRef.current.pathname !== "/login" &&
        !locationRef.current.pathname.startsWith("/login/")
      ) {
        setIntendedPath(currentFull);
      }
      clearStoredSession();
      setAuth(null);
      setActors([]);
      setPendingMfaChallenge(null);
      setConnectionError(null);
      if (
        detail?.reason === "MFA_ENROLLMENT_REQUIRED" ||
        detail?.reason === "MFA_REQUIRED"
      ) {
        setSessionNotice(
          "Your organization requires Multi-Factor Authentication (MFA) for your role. Please sign in to verify or enroll your authenticator."
        );
      } else {
        setSessionNotice(
          "Your session has expired or authentication is required. Please sign in again."
        );
      }
      setStatus("unauthenticated");
      navigate("/login", { replace: true });
    };

    const onStorageChange = (event: StorageEvent) => {
      if (event.key === SESSION_STORAGE_KEY || event.key === null) {
        const currentToken = getStoredSessionToken();
        if (!currentToken) {
          clearStoredSession();
          setAuth(null);
          setActors([]);
          setConnectionError(null);
          setStatus("unauthenticated");
          navigate("/login", { replace: true });
        } else {
          void refreshIdentity();
        }
      }
    };

    window.addEventListener(AUTH_SESSION_EXPIRED_EVENT, onSessionExpired);
    window.addEventListener("storage", onStorageChange);
    return () => {
      window.removeEventListener(AUTH_SESSION_EXPIRED_EVENT, onSessionExpired);
      window.removeEventListener("storage", onStorageChange);
    };
  }, [navigate, refreshIdentity]);

  // Proactive client-side expiration watcher (clamped to 32-bit timer max 2_147_483_647 ms)
  useEffect(() => {
    if (status !== "authenticated") return;
    const expiresAt = getStoredSessionExpiresAt();
    if (!expiresAt) return;
    const expiresMs = Date.parse(expiresAt);
    if (Number.isNaN(expiresMs)) return;

    const MAX_TIMEOUT_MS = 2_147_483_647;
    let timerId: number | undefined;

    const scheduleCheck = () => {
      const remaining = expiresMs - Date.now();
      if (remaining <= 0) {
        const currentFull = `${locationRef.current.pathname}${locationRef.current.search}`;
        if (
          locationRef.current.pathname !== "/login" &&
          !locationRef.current.pathname.startsWith("/login/")
        ) {
          setIntendedPath(currentFull);
        }
        clearStoredSession();
        setAuth(null);
        setActors([]);
        setConnectionError(null);
        setSessionNotice("Your session has expired. Please sign in again.");
        setStatus("unauthenticated");
        navigate("/login", { replace: true });
        return;
      }
      timerId = window.setTimeout(scheduleCheck, Math.min(remaining, MAX_TIMEOUT_MS));
    };

    scheduleCheck();
    return () => {
      if (timerId !== undefined) {
        window.clearTimeout(timerId);
      }
    };
  }, [status, auth, navigate]);

  const signIn = useCallback(
    async (email: string, password: string): Promise<AuthMeResponse | null> => {
      try {
        const res = await api.login(email, password);
        if (res.mfa_required) {
          clearStoredSession();
          setAuth(null);
          setActors([]);
          setSessionNotice(null);
          setPendingMfaChallenge({
            status: res.status,
            challengeToken: res.challenge_token,
            mfaEnrollmentRequired: Boolean(res.mfa_enrollment_required),
            expiresAt: res.challenge_expires_at,
            expiresInSeconds: typeof res.expires_in_seconds === "number" ? res.expires_in_seconds : 300,
            methods: res.methods || [],
          });
          setStatus("unauthenticated");
          return null;
        }
        setPendingMfaChallenge(null);
        const me = await loadAuthenticatedIdentity();
        setSessionNotice(null);
        const target = resolvePostLoginDestination(intendedPath, me.user.role);
        setIntendedPath(null);
        navigate(target, { replace: true });
        return me;
      } catch (err) {
        clearStoredSession();
        setAuth(null);
        setActors([]);
        setPendingMfaChallenge(null);
        setStatus("unauthenticated");
        throw new Error(formatSafeAuthError(err));
      }
    },
    [intendedPath, loadAuthenticatedIdentity, navigate]
  );

  const completeMfaSignIn = useCallback(
    async (code: string): Promise<AuthMeResponse> => {
      if (!pendingMfaChallenge) {
        throw new Error("MFA challenge has expired. Please enter your password again.");
      }
      try {
        await api.completeMfaLogin(pendingMfaChallenge.challengeToken, code);
        setPendingMfaChallenge(null);
        const me = await loadAuthenticatedIdentity();
        setSessionNotice(null);
        const target = resolvePostLoginDestination(intendedPath, me.user.role);
        setIntendedPath(null);
        navigate(target, { replace: true });
        return me;
      } catch (err) {
        clearStoredSession();
        setAuth(null);
        setActors([]);
        setStatus("unauthenticated");
        if (err instanceof ApiClientError) {
          if (err.errorCode === "MFA_CHALLENGE_INVALID") {
            setPendingMfaChallenge(null);
            throw new Error(
              "Your MFA verification challenge expired or exceeded its attempt limit. Please sign in again."
            );
          }
          if (err.status === 429) {
            throw new Error(
              "Too many verification attempts. Please wait a moment and try again."
            );
          }
          throw new Error(
            err.message ||
              "Invalid verification code. Enter a current 6-digit authenticator code or unused recovery code."
          );
        }
        throw new Error("Unable to verify your authentication code. Please try again.");
      }
    },
    [intendedPath, loadAuthenticatedIdentity, navigate, pendingMfaChallenge]
  );

  const commitPreSessionEnrollment = useCallback(
    async (
      accessToken: string,
      expiresAt?: string | null
    ): Promise<AuthMeResponse> => {
      setStoredSessionToken(accessToken, expiresAt);
      setPendingMfaChallenge(null);
      const me = await loadAuthenticatedIdentity();
      setSessionNotice(null);
      const target = resolvePostLoginDestination(intendedPath, me.user.role);
      setIntendedPath(null);
      navigate(target, { replace: true });
      return me;
    },
    [intendedPath, loadAuthenticatedIdentity, navigate]
  );

  /**
   * Start a federated sign-in.
   *
   * The API returns a provider URL; the browser is sent there. Nothing about the authorization state, the PKCE
   * verifier or the client secret is handled here — the platform holds those, and the browser's only job is to
   * carry a cookie the API set and come back.
   */
  const beginSsoSignIn = useCallback(
    async (organisationSlug: string, returnPath?: string | null): Promise<boolean> => {
      setSsoError(null);
      try {
        const start = await api.startSso({
          organisation_slug: organisationSlug,
          return_path: returnPath || intendedPath || null,
        });
        // A full navigation, not a router push: the identity provider is a different origin.
        window.location.assign(start.authorization_url);
        return true;
      } catch (err) {
        setSsoError(
          err instanceof ApiClientError
            ? err.message
            : "Single sign-on could not be started. Please try again, or sign in with your password."
        );
        return false;
      }
    },
    [intendedPath]
  );

  /**
   * Redeem the one-shot handoff the callback left as a cookie.
   *
   * This is the reason no session token ever appears in a URL: the callback redirects with a non-secret marker,
   * the handoff itself is an `HttpOnly` cookie scoped to the API's SSO routes, and this exchange turns it into
   * the ordinary login payload in a response body. Nothing is passed in — there is no value for this code to
   * mishandle, and none for a log to capture. It is called once, on mount, by the page the callback redirected to.
   */
  const redeemSsoHandoff = useCallback(
    async (): Promise<AuthMeResponse | null> => {
      setSsoError(null);
      setStatus("checking");
      try {
        const result = await api.redeemSsoHandoff();
        if (result.status === "authenticated" && result.access_token) {
          setStoredSessionToken(result.access_token, result.expires_at ?? null);
          setPendingMfaChallenge(null);
          const me = await loadAuthenticatedIdentity();
          setSessionNotice(null);
          const target = resolvePostLoginDestination(result.return_path || intendedPath, me.user.role);
          setIntendedPath(null);
          navigate(target, { replace: true });
          return me;
        }
        if (result.challenge_token) {
          // The second factor is the ordinary one: same challenge shape, same completion endpoint. Federation
          // answered "who are you"; it did not answer "have you satisfied this organization's second factor".
          setPendingMfaChallenge({
            status: result.status === "mfa_enrollment_required" ? "mfa_enrollment_required" : "mfa_required",
            challengeToken: result.challenge_token,
            mfaEnrollmentRequired: Boolean(result.mfa_enrollment_required),
            expiresAt: result.challenge_expires_at || "",
            expiresInSeconds: result.expires_in_seconds ?? 0,
            methods: result.methods ?? [],
          });
          setStatus("unauthenticated");
          return null;
        }
        setSsoError("Single sign-on did not complete. Please try again.");
        setStatus("unauthenticated");
        return null;
      } catch (err) {
        // 410 means the handoff was already redeemed or expired — the common case is a page reload after a
        // successful sign-in, which must read as "sign in again", not as an error storm.
        setSsoError(
          err instanceof ApiClientError && err.status === 410
            ? "That single sign-on link has already been used. Please sign in again."
            : err instanceof ApiClientError
              ? err.message
              : "Single sign-on could not be completed. Please sign in again."
        );
        setStatus("unauthenticated");
        return null;
      }
    },
    [intendedPath, loadAuthenticatedIdentity, navigate]
  );

  const clearSsoError = useCallback(() => {
    setSsoError(null);
  }, []);

  const cancelPendingMfaChallenge = useCallback(() => {
    setPendingMfaChallenge(null);
  }, []);

  const signOut = useCallback(async (): Promise<void> => {
    try {
      await api.logout();
    } finally {
      setAuth(null);
      setActors([]);
      setPendingMfaChallenge(null);
      setIntendedPath(null);
      setSessionNotice(null);
      setConnectionError(null);
      setStatus("unauthenticated");
      navigate("/login", { replace: true });
    }
  }, [navigate]);

  const clearSessionNotice = useCallback(() => {
    setSessionNotice(null);
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      status,
      auth,
      actors,
      sessionNotice,
      connectionError,
      intendedPath,
      pendingMfaChallenge,
      setIntendedPath,
      clearSessionNotice,
      signIn,
      beginSsoSignIn,
      redeemSsoHandoff,
      ssoError,
      clearSsoError,
      completeMfaSignIn,
      commitPreSessionEnrollment,
      cancelPendingMfaChallenge,
      signOut,
      refreshIdentity,
    }),
    [
      status,
      auth,
      actors,
      sessionNotice,
      connectionError,
      intendedPath,
      pendingMfaChallenge,
      clearSessionNotice,
      signIn,
      beginSsoSignIn,
      redeemSsoHandoff,
      ssoError,
      clearSsoError,
      completeMfaSignIn,
      commitPreSessionEnrollment,
      cancelPendingMfaChallenge,
      signOut,
      refreshIdentity,
    ]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
};

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used within an AuthProvider.");
  }
  return ctx;
}
