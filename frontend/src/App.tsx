import React, { useCallback, useEffect, useState } from "react";
import { KeyRound, LogIn } from "lucide-react";
import { api, AUTH_SESSION_EXPIRED_EVENT } from "./api/client";
import { CatEditorView } from "./components/CatEditorView";
import { DashboardView, MyWorkView } from "./components/DashboardAndMyWork";
import { DocumentPreviewView } from "./components/DocumentPreviewView";
import { EnterpriseShell } from "./components/EnterpriseShell";
import {
  AdminView,
  QaCenterView,
  ReportsView,
  SettingsView,
} from "./components/GovernanceAndAdminViews";
import {
  TermbaseManagementView,
  TmManagementView,
} from "./components/LinguisticResourcesViews";
import {
  ProjectDetailView,
  ProjectsListView,
} from "./components/ProjectsAndWorkspace";
import { matchPath, RouterProvider, useRouter } from "./router";
import { ApiClientError } from "./types/cat";
import type { ActorSummary, AuthMeResponse } from "./types/cat";

const AppRoutes: React.FC = () => {
  const { pathname } = useRouter();
  const [auth, setAuth] = useState<AuthMeResponse | null>(null);
  const [actors, setActors] = useState<ActorSummary[]>([]);
  const [requiresLogin, setRequiresLogin] = useState(false);
  const [bootError, setBootError] = useState<string | null>(null);

  // Fullscreen login form state when backend enforces authenticated session
  const [email, setEmail] = useState("translator@tmu.local");
  const [password, setPassword] = useState("TmuCat!2026");
  const [loginErr, setLoginErr] = useState<string | null>(null);

  const refreshIdentity = useCallback(async () => {
    try {
      const [me, actorRes] = await Promise.all([
        api.getAuthMe(),
        api.listActors().catch(() => ({ dev_quick_switch_enabled: false, items: [] })),
      ]);
      setAuth(me);
      setActors(actorRes.items);
      setRequiresLogin(false);
      setBootError(null);
    } catch (err) {
      if (err instanceof ApiClientError && err.status === 401) {
        setRequiresLogin(true);
        setAuth(null);
      } else {
        setBootError(
          err instanceof Error ? err.message : "Could not reach TMU CAT Studio API."
        );
      }
    }
  }, []);

  useEffect(() => {
    void refreshIdentity();
  }, [refreshIdentity]);

  useEffect(() => {
    const onSessionExpired = () => {
      setRequiresLogin(true);
      setAuth(null);
      setLoginErr((prev) => prev || "Session expired or authentication required. Please sign in again.");
    };
    window.addEventListener(AUTH_SESSION_EXPIRED_EVENT, onSessionExpired);
    return () => {
      window.removeEventListener(AUTH_SESSION_EXPIRED_EVENT, onSessionExpired);
    };
  }, []);

  if (requiresLogin) {
    return (
      <div
        style={{
          minHeight: "100vh",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          background: "var(--navy-900)",
          padding: 20,
        }}
      >
        <div className="card" style={{ width: "100%", maxWidth: 420 }}>
          <div className="card-header">
            <h1 className="card-title" style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <KeyRound size={16} /> TMU CAT Studio Sign In
            </h1>
          </div>
          <form
            className="card-body"
            onSubmit={async (e) => {
              e.preventDefault();
              setLoginErr(null);
              try {
                await api.login(email, password);
                await refreshIdentity();
              } catch (err) {
                setLoginErr(err instanceof Error ? err.message : "Sign-in failed.");
              }
            }}
          >
            {loginErr && <div className="banner banner-error">{loginErr}</div>}
            <div style={{ marginBottom: 12 }}>
              <label className="field-label" htmlFor="gate-email">
                Email Address
              </label>
              <input
                id="gate-email"
                type="email"
                className="input"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
            </div>
            <div style={{ marginBottom: 14 }}>
              <label className="field-label" htmlFor="gate-password">
                Password
              </label>
              <input
                id="gate-password"
                type="password"
                className="input"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
            </div>
            <button type="submit" className="btn btn-primary" style={{ width: "100%" }}>
              <LogIn size={14} /> Sign In to Workspace
            </button>
          </form>
        </div>
      </div>
    );
  }

  const currentRole = auth?.user.role || "translator";

  // Match active route
  const editorMatch = matchPath(
    "/projects/:projectId/documents/:documentId/editor",
    pathname
  );
  const previewMatch = matchPath(
    "/projects/:projectId/documents/:documentId/preview",
    pathname
  );
  const projectDetailMatch = matchPath("/projects/:projectId", pathname);

  let breadcrumbs: Array<{ label: string; to?: string }> = [
    { label: "Workspace", to: "/dashboard" },
  ];
  let noScrollViewport = false;
  let content: React.ReactNode;

  if (editorMatch) {
    noScrollViewport = true;
    breadcrumbs = [
      { label: "Projects", to: "/projects" },
      { label: "Project Workspace", to: `/projects/${editorMatch.projectId}` },
      { label: "CAT Translation Editor" },
    ];
    content = (
      <CatEditorView
        projectId={editorMatch.projectId}
        documentId={editorMatch.documentId}
        currentRole={currentRole}
        defaultAutoPropagate={
          auth?.user.editor_preferences?.auto_propagate_repetitions ?? true
        }
      />
    );
  } else if (previewMatch) {
    breadcrumbs = [
      { label: "Projects", to: "/projects" },
      { label: "Project Workspace", to: `/projects/${previewMatch.projectId}` },
      { label: "Document Preview & Comparison" },
    ];
    content = (
      <DocumentPreviewView
        projectId={previewMatch.projectId}
        documentId={previewMatch.documentId}
      />
    );
  } else if (projectDetailMatch) {
    breadcrumbs = [
      { label: "Projects", to: "/projects" },
      { label: "Project Workspace" },
    ];
    content = (
      <ProjectDetailView
        projectId={projectDetailMatch.projectId}
        actors={actors}
        currentRole={currentRole}
      />
    );
  } else if (pathname === "/projects") {
    breadcrumbs = [{ label: "Workspace", to: "/dashboard" }, { label: "Projects" }];
    content = <ProjectsListView actors={actors} currentRole={currentRole} />;
  } else if (pathname === "/my-work") {
    breadcrumbs = [{ label: "Workspace", to: "/dashboard" }, { label: "My Work Queue" }];
    content = <MyWorkView />;
  } else if (pathname === "/resources/tm") {
    breadcrumbs = [
      { label: "Linguistic Assets", to: "/resources/tm" },
      { label: "Translation Memories" },
    ];
    content = <TmManagementView currentRole={currentRole} />;
  } else if (pathname === "/resources/termbases") {
    breadcrumbs = [
      { label: "Linguistic Assets", to: "/resources/termbases" },
      { label: "Termbases" },
    ];
    content = <TermbaseManagementView currentRole={currentRole} />;
  } else if (pathname === "/qa") {
    breadcrumbs = [{ label: "Governance", to: "/qa" }, { label: "Quality Assurance" }];
    content = <QaCenterView />;
  } else if (pathname === "/reports") {
    breadcrumbs = [{ label: "Governance", to: "/reports" }, { label: "Reports" }];
    content = <ReportsView />;
  } else if (pathname === "/settings") {
    breadcrumbs = [{ label: "Governance", to: "/settings" }, { label: "Settings" }];
    content = <SettingsView auth={auth} onProfileSaved={refreshIdentity} />;
  } else if (pathname === "/admin") {
    breadcrumbs = [
      { label: "Governance", to: "/admin" },
      { label: "Enterprise Administration" },
    ];
    content = <AdminView currentRole={currentRole} />;
  } else {
    breadcrumbs = [{ label: "Workspace" }, { label: "Operational Dashboard" }];
    content = <DashboardView />;
  }

  return (
    <EnterpriseShell
      auth={auth}
      actors={actors}
      onAuthChanged={refreshIdentity}
      breadcrumbs={breadcrumbs}
      noScrollViewport={noScrollViewport}
    >
      {bootError && (
        <div className="page-container" style={{ paddingBottom: 0 }}>
          <div className="banner banner-error">{bootError}</div>
        </div>
      )}
      {content}
    </EnterpriseShell>
  );
};

export function App() {
  return (
    <RouterProvider>
      <AppRoutes />
    </RouterProvider>
  );
}

export default App;
