import React from "react";
import { AuthProvider, useAuth } from "./auth/AuthContext";
import { RequireAuth } from "./auth/RequireAuth";
import { CatEditorView } from "./components/CatEditorView";
import { DashboardView, MyWorkView } from "./components/DashboardAndMyWork";
import {
  ClientHandoverView,
  DeliveryManagementView,
} from "./components/DeliveryAndHandoverViews";
import { DocumentPreviewView } from "./components/DocumentPreviewView";
import { EnterpriseShell } from "./components/EnterpriseShell";
import {
  AdminView,
  QaCenterView,
  ReportsView,
  SettingsView,
} from "./components/GovernanceAndAdminViews";
import { ReportingWorkspaceView } from "./components/ReportingWorkspaceView";
import { ReportSubscriptionsView } from "./components/ReportSubscriptionsView";
import { IdentityFederationView } from "./components/IdentityFederationView";
import { ApiPlatformView } from "./components/ApiPlatformView";
import {
  TermbaseManagementView,
  TmManagementView,
} from "./components/LinguisticResourcesViews";
import { LoginPage } from "./components/LoginPage";
import {
  ProjectDetailView,
  ProjectsListView,
} from "./components/ProjectsAndWorkspace";
import { ReviewerWorkspaceView } from "./components/ReviewerWorkspaceView";
import {
  ProjectWorkflowView,
  WorkflowInstanceView,
  WorkflowOperationsView,
  WorkflowTemplatesView,
} from "./components/WorkflowOrchestrationViews";
import {
  BusinessCalendarsView,
  SlaEscalationsView,
} from "./components/SlaGovernanceViews";
import {
  NotificationCenterView,
  NotificationDeliveryOperationsView,
  NotificationPreferencesView,
} from "./components/NotificationDeliveryViews";
import { OperationsSchedulingView } from "./components/OperationsSchedulingView";
import { LinguisticQualityView } from "./components/LinguisticQualityViews";
import { matchPath, RouterProvider, useRouter } from "./router";

const ProtectedWorkspaceShell: React.FC = () => {
  const { pathname } = useRouter();
  const { auth, actors, refreshIdentity, signOut } = useAuth();

  if (!auth) {
    return null;
  }

  const currentRole = auth.user.role;

  const editorMatch = matchPath(
    "/projects/:projectId/documents/:documentId/editor",
    pathname
  );
  const previewMatch = matchPath(
    "/projects/:projectId/documents/:documentId/preview",
    pathname
  );
  const projectDetailMatch = matchPath("/projects/:projectId", pathname);
  const projectWorkflowMatch = matchPath("/projects/:projectId/workflow", pathname);
  const workflowInstanceMatch = matchPath("/workflows/instances/:instanceId", pathname);

  let breadcrumbs: Array<{ label: string; to?: string }> = [
    currentRole === "client"
      ? { label: "Client Portal", to: "/handover" }
      : { label: "Workspace", to: "/dashboard" },
  ];
  let noScrollViewport = false;
  let content: React.ReactNode;

  if (pathname === "/handover" || pathname.startsWith("/handover/")) {
    breadcrumbs = [
      currentRole === "client"
        ? { label: "Client Portal", to: "/handover" }
        : { label: "Governance", to: "/deliveries" },
      { label: "Client Handover & Deliverables" },
    ];
    content = (
      <RequireAuth allowedRoles={["client", "admin", "pm"]}>
        <ClientHandoverView
          currentRole={currentRole}
          userDisplayName={auth.user.display_name}
        />
      </RequireAuth>
    );
  } else if (pathname === "/settings") {
    breadcrumbs = [
      currentRole === "client"
        ? { label: "Client Portal", to: "/handover" }
        : { label: "Governance", to: "/settings" },
      { label: "Settings" },
    ];
    content = <SettingsView auth={auth} onProfileSaved={refreshIdentity} />;
  } else if (currentRole === "client") {
    if (pathname === "/" || pathname === "" || pathname === "/dashboard") {
      breadcrumbs = [
        { label: "Client Portal", to: "/handover" },
        { label: "Client Handover & Deliverables" },
      ];
      content = (
        <ClientHandoverView
          currentRole={currentRole}
          userDisplayName={auth.user.display_name}
        />
      );
    } else {
      breadcrumbs = [
        { label: "Client Portal", to: "/handover" },
        { label: "Access Restricted" },
      ];
      content = (
        <RequireAuth allowedRoles={["admin", "pm", "reviewer", "translator"]}>
          <div />
        </RequireAuth>
      );
    }
  } else if (pathname === "/deliveries" || pathname.startsWith("/deliveries/")) {
    breadcrumbs = [
      { label: "Workspace", to: "/dashboard" },
      { label: "Delivery Management" },
    ];
    content = (
      <RequireAuth allowedRoles={["admin", "pm"]}>
        <DeliveryManagementView currentRole={currentRole} />
      </RequireAuth>
    );
  } else if (editorMatch) {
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
          auth.user.editor_preferences?.auto_propagate_repetitions ?? true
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
  } else if (projectWorkflowMatch) {
    breadcrumbs = [
      { label: "Projects", to: "/projects" },
      { label: "Project Workspace", to: `/projects/${projectWorkflowMatch.projectId}` },
      { label: "Project Workflow" },
    ];
    content = (
      <RequireAuth allowedRoles={["admin", "pm", "reviewer", "translator"]}>
        <ProjectWorkflowView
          projectId={projectWorkflowMatch.projectId}
          currentRole={currentRole}
        />
      </RequireAuth>
    );
  } else if (workflowInstanceMatch) {
    breadcrumbs = [
      { label: "Workspace", to: "/dashboard" },
      { label: "Workflow Operations", to: "/workflows" },
      { label: "Workflow Instance" },
    ];
    content = (
      <RequireAuth allowedRoles={["admin", "pm", "reviewer", "translator"]}>
        <WorkflowInstanceView
          instanceId={workflowInstanceMatch.instanceId}
          currentRole={currentRole}
        />
      </RequireAuth>
    );
  } else if (pathname === "/workflows/calendars") {
    breadcrumbs = [
      { label: "Workflow Operations", to: "/workflows" },
      { label: "Business Calendars" },
    ];
    content = (
      <RequireAuth allowedRoles={["admin", "pm"]}>
        <BusinessCalendarsView />
      </RequireAuth>
    );
  } else if (pathname === "/workflows/escalations") {
    breadcrumbs = [
      { label: "Workflow Operations", to: "/workflows" },
      { label: "SLA Escalations" },
    ];
    content = (
      <RequireAuth allowedRoles={["admin", "pm"]}>
        <SlaEscalationsView currentRole={currentRole} />
      </RequireAuth>
    );
  } else if (pathname === "/workflows/templates") {
    breadcrumbs = [
      { label: "Workflow Operations", to: "/workflows" },
      { label: "Process Templates" },
    ];
    content = (
      <RequireAuth allowedRoles={["admin", "pm"]}>
        <WorkflowTemplatesView currentRole={currentRole} />
      </RequireAuth>
    );
  } else if (pathname === "/workflows") {
    breadcrumbs = [{ label: "Governance", to: "/workflows" }, { label: "Workflow Operations" }];
    content = (
      <RequireAuth allowedRoles={["admin", "pm"]}>
        <WorkflowOperationsView currentRole={currentRole} />
      </RequireAuth>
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
  } else if (pathname === "/reviews") {
    breadcrumbs = [
      { label: "Workspace", to: "/dashboard" },
      { label: "Reviewer Workspace & Governance" },
    ];
    content = (
      <RequireAuth allowedRoles={["admin", "pm", "reviewer"]}>
        <ReviewerWorkspaceView currentRole={currentRole} />
      </RequireAuth>
    );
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
  } else if (pathname === "/quality") {
    breadcrumbs = [
      { label: "Governance", to: "/quality" },
      { label: "Linguistic Quality (MQM)" },
    ];
    content = (
      <RequireAuth allowedRoles={["admin", "pm", "reviewer", "translator"]}>
        <LinguisticQualityView currentRole={currentRole} />
      </RequireAuth>
    );
  } else if (pathname === "/reports") {
    breadcrumbs = [
      { label: "Governance", to: "/reports" },
      { label: "Enterprise reporting" },
    ];
    content = (
      <RequireAuth allowedRoles={["admin", "pm"]}>
        <ReportingWorkspaceView />
      </RequireAuth>
    );
  } else if (pathname === "/reports/subscriptions") {
    // Phase 23 — the subscription workspace. The guard is the *same* rule as `/reports` (admin/pm); a new
    // feature must not widen an existing access rule. What a given admin or PM may actually change inside
    // is decided by the service layer and reflected by the API catalogue, never by this route guard.
    breadcrumbs = [
      { label: "Governance", to: "/reports" },
      { label: "Scheduled reporting" },
    ];
    content = (
      <RequireAuth allowedRoles={["admin", "pm"]}>
        <ReportSubscriptionsView currentRole={currentRole} />
      </RequireAuth>
    );
  } else if (pathname === "/reports/summary") {
    breadcrumbs = [{ label: "Governance", to: "/reports" }, { label: "Operational reports" }];
    content = (
      <RequireAuth allowedRoles={["admin", "pm"]}>
        <ReportsView />
      </RequireAuth>
    );
  } else if (pathname === "/notifications") {
    breadcrumbs = [
      { label: "Workspace", to: "/dashboard" },
      { label: "Notification Centre" },
    ];
    content = (
      <RequireAuth allowedRoles={["admin", "pm", "reviewer", "translator"]}>
        <NotificationCenterView />
      </RequireAuth>
    );
  } else if (pathname === "/settings/notifications") {
    breadcrumbs = [
      { label: "Workspace", to: "/dashboard" },
      { label: "Settings", to: "/settings" },
      { label: "Notification Preferences" },
    ];
    content = (
      <RequireAuth allowedRoles={["admin", "pm", "reviewer", "translator"]}>
        <NotificationPreferencesView />
      </RequireAuth>
    );
  } else if (pathname === "/admin/notification-delivery") {
    breadcrumbs = [
      { label: "Governance", to: "/admin" },
      { label: "Notification Delivery Operations" },
    ];
    content = (
      <RequireAuth allowedRoles={["admin", "pm"]}>
        <NotificationDeliveryOperationsView currentRole={currentRole} />
      </RequireAuth>
    );
  } else if (pathname === "/admin/identity") {
    // Phase 24 — federated sign-in and directory provisioning. The guard is `admin` only, which is *narrower*
    // than `/admin`'s (admin + pm): deciding how everyone in a tenant authenticates is not a project
    // manager's decision, and the API enforces the same set (IDENTITY_ADMIN_ROLES).
    breadcrumbs = [
      { label: "Governance", to: "/admin" },
      { label: "Identity federation" },
    ];
    content = (
      <RequireAuth allowedRoles={["admin"]}>
        <IdentityFederationView currentRole={currentRole} />
      </RequireAuth>
    );
  } else if (pathname === "/admin/api-platform") {
    // Phase 25 — API credentials and webhook subscriptions. `admin` only: issuing a machine credential that can
    // reach the tenant's data is at least as sensitive as changing a role, and the API enforces the same set
    // (`ORG_ADMIN_ROLES`), so hiding the navigation entry is belt-and-braces rather than the control itself.
    breadcrumbs = [
      { label: "Governance", to: "/admin" },
      { label: "API platform" },
    ];
    content = (
      <RequireAuth allowedRoles={["admin"]}>
        <ApiPlatformView currentRole={currentRole} />
      </RequireAuth>
    );
  } else if (pathname === "/admin/operations-scheduling") {
    breadcrumbs = [
      { label: "Governance", to: "/admin" },
      { label: "Operations Scheduling" },
    ];
    content = (
      <RequireAuth allowedRoles={["admin", "pm"]}>
        <OperationsSchedulingView currentRole={currentRole} />
      </RequireAuth>
    );
  } else if (pathname === "/admin" || pathname.startsWith("/admin/")) {
    breadcrumbs = [
      { label: "Governance", to: "/admin" },
      { label: "Enterprise Administration" },
    ];
    content = (
      <RequireAuth allowedRoles={["admin", "pm"]}>
        <AdminView currentRole={currentRole} />
      </RequireAuth>
    );
  } else {
    breadcrumbs = [{ label: "Workspace" }, { label: "Operational Dashboard" }];
    content = <DashboardView currentUser={auth.user} />;
  }

  return (
    <EnterpriseShell
      auth={auth}
      onSignOut={signOut}
      breadcrumbs={breadcrumbs}
      noScrollViewport={noScrollViewport}
    >
      {content}
    </EnterpriseShell>
  );
};

const AppRoutes: React.FC = () => {
  const { pathname } = useRouter();

  if (pathname === "/login" || pathname.startsWith("/login/")) {
    return <LoginPage />;
  }

  return (
    <RequireAuth>
      <ProtectedWorkspaceShell />
    </RequireAuth>
  );
};

export function App() {
  return (
    <RouterProvider>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </RouterProvider>
  );
}

export default App;
