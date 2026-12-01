import React, { useEffect, useRef, useState } from "react";
import {
  BarChart3,
  Bell,
  BellRing,
  BookOpen,
  CalendarClock,
  Briefcase,
  CheckCheck,
  ChevronLeft,
  ChevronRight,
  Database,
  FolderKanban,
  GitBranch,
  KeyRound,
  LayoutDashboard,
  LogOut,
  PackageCheck,
  Search,
  Send,
  Settings,
  ShieldAlert,
  ShieldCheck,
  UserCheck,
  X,
  ClipboardCheck,
  Webhook,
} from "lucide-react";
import { api } from "../api/client";
import { useRouter } from "../router";
import { formatUserRoleLabel } from "../types/cat";
import type {
  AuthMeResponse,
  GlobalSearchResults,
  NotificationItem,
} from "../types/cat";

interface EnterpriseShellProps {
  auth: AuthMeResponse;
  onSignOut: () => Promise<void>;
  breadcrumbs: Array<{ label: string; to?: string }>;
  noScrollViewport?: boolean;
  children: React.ReactNode;
}

const SLA_CONSOLE_PATHS = ["/workflows/escalations", "/workflows/calendars"];

export const EnterpriseShell: React.FC<EnterpriseShellProps> = ({
  auth,
  onSignOut,
  breadcrumbs,
  noScrollViewport = false,
  children,
}) => {
  const { pathname, navigate } = useRouter();
  const [collapsed, setCollapsed] = useState(false);
  const [signingOut, setSigningOut] = useState(false);

  // Global search
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<GlobalSearchResults | null>(null);
  const [searchOpen, setSearchOpen] = useState(false);
  const searchInputRef = useRef<HTMLInputElement | null>(null);

  // Notifications
  const [notifOpen, setNotifOpen] = useState(false);
  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [unreadCount, setUnreadCount] = useState(auth.unread_notifications_count ?? 0);

  useEffect(() => {
    setUnreadCount(auth.unread_notifications_count ?? 0);
  }, [auth.unread_notifications_count]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        searchInputRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  useEffect(() => {
    const trimmed = searchQuery.trim();
    if (!trimmed) {
      setSearchResults(null);
      return;
    }
    const timer = window.setTimeout(async () => {
      try {
        const res = await api.globalSearch(trimmed);
        setSearchResults(res);
        setSearchOpen(true);
      } catch {
        // ignore transient search errors
      }
    }, 180);
    return () => window.clearTimeout(timer);
  }, [searchQuery]);

  const openNotifications = async () => {
    const next = !notifOpen;
    setNotifOpen(next);
    if (next) {
      try {
        const res = await api.listNotifications();
        setNotifications(res.items);
        setUnreadCount(res.unread_count);
      } catch {
        // ignore
      }
    }
  };

  const handleMarkAllRead = async () => {
    await api.markAllNotificationsRead();
    setNotifications((prev) => prev.map((n) => ({ ...n, is_read: true })));
    setUnreadCount(0);
  };

  const handleLogoutClick = async () => {
    if (signingOut) return;
    setSigningOut(true);
    try {
      await onSignOut();
    } finally {
      setSigningOut(false);
    }
  };

  const role = auth.user.role;
  const isClientPortal = role === "client";
  const homePath = isClientPortal ? "/handover" : "/dashboard";
  const canAccessAdmin = role === "platform_admin" || role === "admin" || role === "pm";
  const canReview = canAccessAdmin || role === "reviewer";

  const navGroups = isClientPortal
    ? [
        {
          section: "Client Portal",
          items: [
            { label: "Client Handover", path: "/handover", icon: Send },
            { label: "Settings", path: "/settings", icon: Settings },
          ],
        },
      ]
    : [
        {
          section: "Workspace",
          items: [
            { label: "Dashboard", path: "/dashboard", icon: LayoutDashboard },
            { label: "My Work", path: "/my-work", icon: Briefcase },
            ...(canReview
              ? [{ label: "Reviews", path: "/reviews", icon: CheckCheck }]
              : []),
            { label: "Projects", path: "/projects", icon: FolderKanban },
            { label: "Notifications", path: "/notifications", icon: BellRing },
            ...(canAccessAdmin
              ? [
                  { label: "Workflows", path: "/workflows", icon: GitBranch },
                  { label: "SLA Escalations", path: "/workflows/escalations", icon: BellRing },
                  { label: "Business Calendars", path: "/workflows/calendars", icon: CalendarClock },
                  { label: "Deliveries", path: "/deliveries", icon: PackageCheck },
                ]
              : []),
          ],
        },
        {
          section: "Linguistic Assets",
          items: [
            { label: "Translation Memories", path: "/resources/tm", icon: Database },
            { label: "Termbases", path: "/resources/termbases", icon: BookOpen },
          ],
        },
        {
          section: "Governance",
          items: [
            { label: "Quality Assurance", path: "/qa", icon: ShieldAlert },
            { label: "Linguistic Quality", path: "/quality", icon: ClipboardCheck },
            ...(canAccessAdmin
              ? [
                  { label: "Reports", path: "/reports", icon: BarChart3 },
                  { label: "Operational Reports", path: "/reports/summary", icon: BarChart3 },
                ]
              : []),
            { label: "Settings", path: "/settings", icon: Settings },
            ...(canAccessAdmin
              ? [
                  { label: "Client Handover", path: "/handover", icon: Send },
                  { label: "Administration", path: "/admin", icon: ShieldCheck },
                  {
                    label: "Delivery Operations",
                    path: "/admin/notification-delivery",
                    icon: ShieldCheck,
                  },
                  {
                    label: "Operations Scheduling",
                    path: "/admin/operations-scheduling",
                    icon: CalendarClock,
                  },
                  // Phase 24 — only an org admin (or a platform admin acting as one) sees this entry; a PM can
                  // reach `/admin` but not the federation console, and the API refuses it regardless.
                  ...(role === "admin"
                    ? [
                        {
                          label: "Identity Federation",
                          path: "/admin/identity",
                          icon: KeyRound,
                        },
                        {
                          label: "API Platform",
                          path: "/admin/api-platform",
                          icon: Webhook,
                        },
                      ]
                    : []),
                ]
              : []),
          ],
        },
      ];

  const isNavActive = (targetPath: string) => {
    if (targetPath === "/projects") {
      return pathname === "/projects" || pathname.startsWith("/projects/");
    }
    if (targetPath === "/workflows") {
      // The SLA child consoles have their own entries; keep the parent from lighting up too.
      const isSlaChild = SLA_CONSOLE_PATHS.some(
        (child) => pathname === child || pathname.startsWith(`${child}/`)
      );
      return (
        (pathname === "/workflows" || pathname.startsWith("/workflows/")) && !isSlaChild
      );
    }
    return pathname === targetPath || pathname.startsWith(`${targetPath}/`);
  };

  return (
    <div className="enterprise-shell">
      {/* Primary Deep-Navy Enterprise Navigation */}
      <aside
        className={`enterprise-sidebar ${collapsed ? "collapsed" : ""}`}
        aria-label="Primary Navigation"
      >
        <div className="sidebar-brand">
          <div
            className="brand-identity"
            onClick={() => navigate(homePath)}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => e.key === "Enter" && navigate(homePath)}
          >
            <span className="brand-mark">TMU</span>
            {!collapsed && (
              <div>
                <div className="brand-title">TMU CAT Studio</div>
                <div className="brand-subtitle">
                  {isClientPortal ? "Client Handover Portal" : "Enterprise Localization"}
                </div>
              </div>
            )}
          </div>
          <button
            type="button"
            className="btn btn-xs"
            style={{
              background: "transparent",
              borderColor: "rgba(255,255,255,0.16)",
              color: "#c7d4ea",
              padding: "0 4px",
            }}
            onClick={() => setCollapsed((c) => !c)}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            {collapsed ? <ChevronRight size={14} /> : <ChevronLeft size={14} />}
          </button>
        </div>

        <nav className="sidebar-nav">
          {navGroups.map((group) => (
            <div key={group.section}>
              {!collapsed && <div className="sidebar-section-label">{group.section}</div>}
              {group.items.map((item) => {
                const Icon = item.icon;
                const active = isNavActive(item.path);
                return (
                  <button
                    key={item.path}
                    type="button"
                    className={`nav-item ${active ? "active" : ""}`}
                    onClick={() => navigate(item.path)}
                    title={collapsed ? item.label : undefined}
                  >
                    <Icon size={16} style={{ flexShrink: 0 }} />
                    {!collapsed && <span>{item.label}</span>}
                  </button>
                );
              })}
            </div>
          ))}
        </nav>

        {!collapsed && (
          <div className="sidebar-footer">
            <div
              style={{
                fontSize: 11,
                color: "#8fa2c4",
                display: "flex",
                justifyContent: "space-between",
              }}
            >
              <span>{isClientPortal ? "Client Handover Portal" : "Standalone Workspace"}</span>
              <span>{isClientPortal ? "SHA-256 Verified" : "OOXML · XLIFF · TMX"}</span>
            </div>
          </div>
        )}
      </aside>

      {/* Main Content Column */}
      <div className="enterprise-main-col">
        {/* Clean Enterprise Topbar — Zero DB/Infrastructure Leakage */}
        <header className="enterprise-topbar">
          <div className="topbar-breadcrumbs" aria-label="Breadcrumb">
            {breadcrumbs.map((crumb, idx) => {
              const isLast = idx === breadcrumbs.length - 1;
              return (
                <React.Fragment key={`${crumb.label}-${idx}`}>
                  {idx > 0 && (
                    <ChevronRight
                      size={13}
                      style={{ color: "var(--text-muted)", flexShrink: 0 }}
                    />
                  )}
                  {crumb.to && !isLast ? (
                    <button
                      type="button"
                      className="crumb-link"
                      onClick={() => navigate(crumb.to!)}
                    >
                      {crumb.label}
                    </button>
                  ) : (
                    <span className="crumb-current">{crumb.label}</span>
                  )}
                </React.Fragment>
              );
            })}
          </div>

          <div className="topbar-actions">
            {/* Global Workspace Search (Internal CAT Roles Only) */}
            {!isClientPortal && (
            <div className="global-search-box">
              <Search size={14} className="global-search-icon" />
              <input
                ref={searchInputRef}
                type="search"
                className="global-search-input"
                placeholder="Search projects, files, segments, TM… (Ctrl+K)"
                aria-label="Global workspace search"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                onFocus={() => searchResults && setSearchOpen(true)}
              />
              {searchOpen && searchResults && (
                <div
                  className="popover-dropdown"
                  role="region"
                  aria-label="Search results"
                >
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      padding: "4px 6px",
                    }}
                  >
                    <strong style={{ fontSize: 11.5, color: "var(--text-secondary)" }}>
                      Results for “{searchResults.query}”
                    </strong>
                    <button
                      type="button"
                      className="btn btn-xs"
                      onClick={() => setSearchOpen(false)}
                    >
                      <X size={12} />
                    </button>
                  </div>

                  {searchResults.projects.length === 0 &&
                    searchResults.documents.length === 0 &&
                    searchResults.segments.length === 0 &&
                    searchResults.tm_entries.length === 0 &&
                    searchResults.terms.length === 0 && (
                      <div
                        style={{
                          padding: 12,
                          color: "var(--text-secondary)",
                          fontSize: 12.5,
                        }}
                      >
                        No matching projects, documents, segments, or resources found.
                      </div>
                    )}

                  {searchResults.projects.map((p) => (
                    <button
                      key={p.id}
                      type="button"
                      className="btn"
                      style={{
                        width: "100%",
                        justifyContent: "space-between",
                        marginBottom: 4,
                      }}
                      onClick={() => {
                        setSearchOpen(false);
                        navigate(`/projects/${p.id}`);
                      }}
                    >
                      <span>Project: {p.name}</span>
                      <span className="badge">{p.locale_pair}</span>
                    </button>
                  ))}

                  {searchResults.documents.map((d) => (
                    <button
                      key={d.document_id}
                      type="button"
                      className="btn"
                      style={{
                        width: "100%",
                        justifyContent: "space-between",
                        marginBottom: 4,
                      }}
                      onClick={() => {
                        setSearchOpen(false);
                        navigate(
                          `/projects/${d.project_id}/documents/${d.document_id}/editor`
                        );
                      }}
                    >
                      <span>
                        File: {d.filename} (v{d.version_number})
                      </span>
                      <span className="badge badge-blue">Editor</span>
                    </button>
                  ))}

                  {searchResults.segments.map((s) => (
                    <button
                      key={s.segment_id}
                      type="button"
                      className="btn"
                      style={{
                        width: "100%",
                        justifyContent: "space-between",
                        marginBottom: 4,
                        height: "auto",
                        padding: "6px 8px",
                        textAlign: "left",
                      }}
                      onClick={() => {
                        setSearchOpen(false);
                        navigate(
                          `/projects/${s.project_id}/documents/${s.document_id}/editor?seg=${s.ordinal}`
                        );
                      }}
                    >
                      <span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>
                        <strong>#{s.ordinal}</strong> {s.source_plain}
                      </span>
                      <span className="badge">{s.filename}</span>
                    </button>
                  ))}

                  {searchResults.tm_entries.map((tm) => (
                    <button
                      key={tm.id}
                      type="button"
                      className="btn"
                      style={{
                        width: "100%",
                        justifyContent: "space-between",
                        marginBottom: 4,
                      }}
                      onClick={() => {
                        setSearchOpen(false);
                        navigate(`/resources/tm?tmId=${tm.tm_id}`);
                      }}
                    >
                      <span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>
                        TM: {tm.source_plain}
                      </span>
                      <span className="badge">{tm.locale_pair}</span>
                    </button>
                  ))}

                  {searchResults.terms.map((t) => (
                    <button
                      key={t.id}
                      type="button"
                      className="btn"
                      style={{
                        width: "100%",
                        justifyContent: "space-between",
                        marginBottom: 4,
                      }}
                      onClick={() => {
                        setSearchOpen(false);
                        navigate(`/resources/termbases?tbId=${t.termbase_id}`);
                      }}
                    >
                      <span>
                        Term: {t.term_text} ({t.locale})
                      </span>
                      <span className="badge">{t.status}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>
            )}

            {/* Notifications Bell */}
            <div style={{ position: "relative" }}>
              <button
                type="button"
                className="btn btn-icon"
                onClick={openNotifications}
                aria-label="Notifications"
                title="Workspace notifications"
              >
                <Bell size={15} />
                {unreadCount > 0 && (
                  <span
                    style={{
                      position: "absolute",
                      top: -4,
                      right: -4,
                      minWidth: 16,
                      height: 16,
                      borderRadius: 999,
                      background: "var(--danger)",
                      color: "#fff",
                      fontSize: 10,
                      fontWeight: 700,
                      display: "inline-flex",
                      alignItems: "center",
                      justifyContent: "center",
                      padding: "0 4px",
                    }}
                  >
                    {unreadCount}
                  </span>
                )}
              </button>

              {notifOpen && (
                <div className="popover-dropdown" style={{ width: 350 }}>
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      padding: "4px 6px 8px",
                      borderBottom: "1px solid var(--border)",
                    }}
                  >
                    <strong style={{ fontSize: 12.5 }}>Notifications</strong>
                    <button
                      type="button"
                      className="btn btn-xs"
                      onClick={() => {
                        setNotifOpen(false);
                        navigate("/settings/notifications");
                      }}
                      data-testid="shell-notification-preferences"
                    >
                      Preferences
                    </button>
                    {unreadCount > 0 && (
                      <button
                        type="button"
                        className="btn btn-xs"
                        onClick={handleMarkAllRead}
                      >
                        <CheckCheck size={12} /> Mark all read
                      </button>
                    )}
                  </div>
                  {notifications.length === 0 ? (
                    <div
                      style={{
                        padding: 14,
                        color: "var(--text-secondary)",
                        fontSize: 12.5,
                      }}
                    >
                      No notifications yet.
                    </div>
                  ) : (
                    notifications.map((n) => (
                      <div
                        key={n.id}
                        style={{
                          padding: "8px 8px",
                          borderBottom: "1px solid var(--border)",
                          background: n.is_read ? "transparent" : "var(--blue-100)",
                          cursor: n.link_path ? "pointer" : "default",
                        }}
                        onClick={async () => {
                          if (!n.is_read) {
                            await api.markNotificationRead(n.id);
                            setUnreadCount((c) => Math.max(0, c - 1));
                          }
                          setNotifOpen(false);
                          if (n.link_path) navigate(n.link_path);
                        }}
                      >
                        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                          <span className="badge" data-testid="shell-notification-category">
                            {n.category_label || "Notification"}
                          </span>
                          {(() => {
                            const email = (n.deliveries || []).find((d) => d.channel === "email");
                            if (!email) return null;
                            return (
                              <span
                                className="badge"
                                data-testid="shell-notification-delivery"
                                title={
                                  email.channel === "email" && email.status === "pending"
                                    ? "Queued: no email has been sent yet."
                                    : undefined
                                }
                              >
                                Email: {email.status_label || email.status}
                              </span>
                            );
                          })()}
                        </div>
                        <div style={{ fontWeight: 600, fontSize: 12, marginTop: 4 }}>{n.title}</div>
                        <div
                          style={{
                            fontSize: 11.5,
                            color: "var(--text-secondary)",
                            marginTop: 2,
                          }}
                        >
                          {n.body}
                        </div>
                      </div>
                    ))
                  )}
                </div>
              )}
            </div>

            {/* Authenticated User Identity & Explicit Logout Control */}
            <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
              <button
                type="button"
                className="btn"
                data-testid="active-user-profile-btn"
                onClick={() => navigate("/settings")}
                title="Account Profile & Preferences"
              >
                <UserCheck size={14} style={{ color: "var(--cyan-600)" }} />
                <span style={{ fontWeight: 600 }}>{auth.user.display_name}</span>
                <span className="badge badge-blue">
                  {formatUserRoleLabel(auth.user.role)}
                </span>
              </button>
              <button
                type="button"
                className="btn"
                data-testid="logout-btn"
                title="Sign out of TMU CAT Studio"
                aria-label="Sign out"
                onClick={handleLogoutClick}
                disabled={signingOut}
              >
                <LogOut size={14} />
                <span>{signingOut ? "Signing out…" : "Sign Out"}</span>
              </button>
            </div>
          </div>
        </header>

        <main className={`enterprise-viewport ${noScrollViewport ? "no-scroll" : ""}`}>
          {children}
        </main>
      </div>
    </div>
  );
};
