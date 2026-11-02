import {
  ActorSummary,
  AdminDiagnosticsResponse,
  ApiClientError,
  AuditEventItem,
  AuthMeResponse,
  DashboardData,
  DocumentQaSummary,
  DocumentSummary,
  ExportDeliveryItem,
  ExportDocxResponse,
  GlobalSearchResults,
  InlineTagDto,
  NotificationItem,
  ProjectDetail,
  ProjectSummary,
  QaFindingDto,
  QaOverviewResponse,
  ReportsSummaryResponse,
  SaveSegmentResponse,
  SegmentAssistanceResponse,
  SegmentCommentItem,
  SegmentDto,
  SegmentQueryResponse,
  TermConceptItem,
  TermHitDto,
  TermbaseResource,
  TmEntryItem,
  TmMatchDto,
  TmResource,
  UserProfile,
  VerifiedDocumentPreview,
} from "../types/cat";

const CONFIGURED_API_BASE = (
  (import.meta.env?.VITE_API_BASE_URL as string | undefined) || ""
).replace(/\/+$/, "");

const SESSION_TOKEN_KEY = "tmu_cat_session_token";
const DEV_ACTOR_KEY = "tmu_cat_dev_actor_id";

export function resolveApiUrl(path: string): string {
  if (!path.startsWith("/")) return path;
  return CONFIGURED_API_BASE ? `${CONFIGURED_API_BASE}${path}` : path;
}

let sessionToken: string | null = (() => {
  try {
    return window.localStorage.getItem(SESSION_TOKEN_KEY);
  } catch {
    return null;
  }
})();

let devActorId: string | null = (() => {
  try {
    return window.localStorage.getItem(DEV_ACTOR_KEY);
  } catch {
    return null;
  }
})();

export function getStoredSessionToken(): string | null {
  return sessionToken;
}

export function setStoredSessionToken(token: string | null): void {
  sessionToken = token;
  try {
    if (token) window.localStorage.setItem(SESSION_TOKEN_KEY, token);
    else window.localStorage.removeItem(SESSION_TOKEN_KEY);
  } catch {
    // ignore storage errors in restricted environments
  }
}

export function setDevActorHeader(actorId: string | null): void {
  devActorId = actorId;
  try {
    if (actorId) window.localStorage.setItem(DEV_ACTOR_KEY, actorId);
    else window.localStorage.removeItem(DEV_ACTOR_KEY);
  } catch {
    // ignore
  }
}

export function getDevActorHeader(): string | null {
  return devActorId;
}

export const AUTH_SESSION_EXPIRED_EVENT = "tmu-cat:session-expired";

export interface AuthenticatedDownloadOptions {
  fallbackFilename: string;
  expectedExtension?: string;
  revokeDelayMs?: number;
}

export interface AuthenticatedDownloadResult {
  filename: string;
  contentType: string;
  size: number;
  blob: Blob;
}

function buildAuthHeaders(extra?: HeadersInit): Headers {
  const headers = new Headers(extra || {});
  if (sessionToken) {
    headers.set("Authorization", `Bearer ${sessionToken}`);
  } else if (devActorId) {
    headers.set("X-TMU-Actor-Id", devActorId);
  }
  return headers;
}

function handleUnauthorizedResponse(path: string): void {
  if (path === "/api/v1/auth/login") {
    return;
  }
  if (sessionToken) {
    setStoredSessionToken(null);
  }
  if (typeof window !== "undefined" && typeof window.dispatchEvent === "function") {
    window.dispatchEvent(new CustomEvent(AUTH_SESSION_EXPIRED_EVENT));
  }
}

async function parseErrorPayload(res: Response): Promise<Record<string, unknown>> {
  try {
    return (await res.json()) as Record<string, unknown>;
  } catch {
    return {};
  }
}

function sanitizeDownloadFilename(raw: string): string {
  const leaf = raw.split(/[\\/]/).pop() || "";
  return leaf
    .replace(/[\u0000-\u001f\u007f<>:"|?*]/g, "_")
    .replace(/^\.+/, "")
    .trim();
}

function extractFilenameFromContentDisposition(headerValue: string | null): string | null {
  if (!headerValue) return null;

  // RFC 5987 / RFC 8187 extended parameter: filename*=UTF-8''encoded%20name.docx
  const starMatch = headerValue.match(/filename\*\s*=\s*(?:UTF-8''|utf-8'')([^;]+)/i);
  if (starMatch?.[1]) {
    const rawVal = starMatch[1].trim().replace(/^"(.*)"$/, "$1");
    try {
      const decoded = sanitizeDownloadFilename(decodeURIComponent(rawVal));
      if (decoded) return decoded;
    } catch {
      const fallbackDecoded = sanitizeDownloadFilename(rawVal);
      if (fallbackDecoded) return fallbackDecoded;
    }
  }

  const quotedMatch = headerValue.match(/filename\s*=\s*"([^"]+)"/i);
  if (quotedMatch?.[1]) {
    const cleaned = sanitizeDownloadFilename(quotedMatch[1]);
    if (cleaned) return cleaned;
  }

  const plainMatch = headerValue.match(/filename\s*=\s*([^;\s]+)/i);
  if (plainMatch?.[1]) {
    const cleaned = sanitizeDownloadFilename(plainMatch[1]);
    if (cleaned) return cleaned;
  }

  return null;
}

function normalizeExtension(ext?: string): string {
  if (!ext) return "";
  const trimmed = ext.trim().toLowerCase();
  if (!trimmed) return "";
  return trimmed.startsWith(".") ? trimmed : `.${trimmed}`;
}

function extractExtension(filename: string): string {
  const clean = sanitizeDownloadFilename(filename);
  const idx = clean.lastIndexOf(".");
  if (idx <= 0 || idx === clean.length - 1) return "";
  return clean.slice(idx).toLowerCase();
}

export function resolveDownloadFilename(
  contentDisposition: string | null,
  fallbackFilename: string,
  expectedExtension?: string
): string {
  const fromHeader = extractFilenameFromContentDisposition(contentDisposition);
  const cleanFallback = sanitizeDownloadFilename(fallbackFilename);
  let resolved = fromHeader || cleanFallback || "download";

  const requiredExt = normalizeExtension(expectedExtension) || extractExtension(cleanFallback);
  if (requiredExt) {
    const lower = resolved.toLowerCase();
    const hasMatchingExt =
      lower.endsWith(requiredExt) ||
      (requiredExt === ".xlf" && lower.endsWith(".xliff")) ||
      (requiredExt === ".xliff" && lower.endsWith(".xlf"));
    if (!hasMatchingExt) {
      resolved = `${resolved}${requiredExt}`;
    }
  }

  return resolved;
}

export async function downloadAuthenticatedFile(
  path: string,
  options: AuthenticatedDownloadOptions
): Promise<AuthenticatedDownloadResult> {
  const headers = buildAuthHeaders();
  const res = await fetch(resolveApiUrl(path), {
    method: "GET",
    headers,
  });

  if (!res.ok) {
    const errBody = await parseErrorPayload(res);
    if (res.status === 401) {
      handleUnauthorizedResponse(path);
      throw new ApiClientError(
        401,
        errBody,
        "Your session has expired or authentication is required. Please sign in again."
      );
    }
    throw new ApiClientError(res.status, errBody, `Download failed with HTTP ${res.status}`);
  }

  const blob = await res.blob();
  const contentType = res.headers.get("Content-Type") || blob.type || "application/octet-stream";
  const filename = resolveDownloadFilename(
    res.headers.get("Content-Disposition"),
    options.fallbackFilename,
    options.expectedExtension
  );

  const objectUrl = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  anchor.download = filename;
  anchor.rel = "noopener";
  anchor.style.display = "none";
  document.body.appendChild(anchor);

  let clickSucceeded = false;
  try {
    anchor.click();
    clickSucceeded = true;
  } finally {
    anchor.remove();
    if (!clickSucceeded) {
      URL.revokeObjectURL(objectUrl);
    }
  }

  const revokeDelayMs = Math.max(0, options.revokeDelayMs ?? 0);
  await new Promise<void>((resolve) => {
    globalThis.setTimeout(() => {
      URL.revokeObjectURL(objectUrl);
      resolve();
    }, revokeDelayMs);
  });

  return {
    filename,
    contentType,
    size: blob.size,
    blob,
  };
}

async function requestJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = buildAuthHeaders(init.headers);
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(resolveApiUrl(path), { ...init, headers });
  if (!res.ok) {
    const errBody = await parseErrorPayload(res);
    if (res.status === 401) {
      handleUnauthorizedResponse(path);
    }
    throw new ApiClientError(res.status, errBody, `Request failed with HTTP ${res.status}`);
  }
  return (await res.json()) as T;
}

/* ── DTO Normalizers ────────────────────────────────────────────────────── */

function mapInlineTag(raw: Record<string, unknown>): InlineTagDto {
  const kind = String(raw.kind || raw.tag_type || "standalone");
  return {
    tag_id: String(raw.tag_code || raw.tag_id || ""),
    tag_type: (kind === "open" || kind === "close" || kind === "placeholder"
      ? kind
      : "standalone") as InlineTagDto["tag_type"],
    pair_id: raw.pair_code ? String(raw.pair_code) : raw.pair_id ? String(raw.pair_id) : null,
    display_label: String(raw.display_label || raw.tag_code || ""),
    raw_placeholder: raw.protected_text
      ? String(raw.protected_text)
      : raw.raw_placeholder
        ? String(raw.raw_placeholder)
        : null,
  };
}

function mapQaFinding(raw: Record<string, unknown>): QaFindingDto {
  const overridden = Boolean(raw.overridden) || raw.status === "overridden";
  return {
    id: String(raw.id || ""),
    rule_id: String(raw.rule_id || ""),
    severity: (raw.severity as QaFindingDto["severity"]) || "warning",
    category: String(raw.scope || raw.category || "segment"),
    message: String(raw.message || ""),
    status: overridden ? "overridden" : "open",
    can_override: Boolean(raw.can_override),
    overridden_reason: raw.override_reason
      ? String(raw.override_reason)
      : raw.overridden_reason
        ? String(raw.overridden_reason)
        : null,
  };
}

function mapSegmentDto(raw: Record<string, unknown>): SegmentDto {
  const lease = (raw.lease as Record<string, unknown> | null) || null;
  const rawTags = (raw.inline_tags as Array<Record<string, unknown>>) || [];
  const rawFindings = (raw.qa_findings as Array<Record<string, unknown>>) || [];
  return {
    id: String(raw.id),
    document_id: String(raw.document_id),
    node_id: String(raw.node_id),
    ordinal: Number(raw.ordinal),
    story_type: String(raw.story_kind || raw.story_type || "body"),
    context_path: String(raw.breadcrumb || raw.context_path || ""),
    source_text: String(raw.source_text || ""),
    source_plain: String(raw.source_plain || ""),
    target_text: String(raw.target_text ?? ""),
    target_plain: String(raw.target_plain ?? ""),
    status: (raw.status as SegmentDto["status"]) || "untranslated",
    word_count: Number(raw.word_count || 0),
    char_count: Number(raw.char_count || 0),
    current_revision_no: Number(raw.current_revision_no || 0),
    has_blocking_qa: Boolean(raw.has_blocking_qa),
    qa_warning_count: Number(raw.qa_warning_count || 0),
    is_repetition: Boolean(raw.is_repetition),
    open_comments_count: Number(raw.open_comments_count || 0),
    inline_tags: rawTags.map(mapInlineTag),
    qa_findings: rawFindings.map(mapQaFinding),
    lease_holder_id: lease?.user_id ? String(lease.user_id) : null,
    lease_expires_at: lease?.expires_at ? String(lease.expires_at) : null,
    updated_at: raw.updated_at ? String(raw.updated_at) : null,
  };
}

export const api = {
  /* Auth & Session */
  login: async (email: string, password: string) => {
    const res = await requestJson<{
      access_token: string;
      expires_at: string;
      user: UserProfile;
    }>("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
    setStoredSessionToken(res.access_token);
    setDevActorHeader(null);
    return res;
  },

  logout: async () => {
    try {
      await requestJson<{ status: string }>("/api/v1/auth/logout", { method: "POST" });
    } finally {
      setStoredSessionToken(null);
    }
  },

  getAuthMe: () => requestJson<AuthMeResponse>("/api/v1/auth/me"),

  updateProfile: (payload: {
    display_name?: string;
    job_title?: string;
    locale_preference?: string;
    editor_preferences?: Record<string, unknown>;
    current_password?: string;
    new_password?: string;
  }) =>
    requestJson<{ user: UserProfile }>("/api/v1/auth/profile", {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  listActors: () =>
    requestJson<{
      dev_quick_switch_enabled: boolean;
      items: ActorSummary[];
    }>("/api/v1/actors"),

  /* Workspace, Dashboard, My Work, Search, Activity, Notifications */
  getDashboard: () => requestJson<DashboardData>("/api/v1/dashboard"),

  getMyWork: (params?: { scope?: string; workflow_status?: string; search?: string }) => {
    const qs = new URLSearchParams();
    if (params?.scope) qs.set("scope", params.scope);
    if (params?.workflow_status && params.workflow_status !== "all") {
      qs.set("workflow_status", params.workflow_status);
    }
    if (params?.search) qs.set("search", params.search);
    return requestJson<{ total: number; items: DocumentSummary[] }>(
      `/api/v1/my-work?${qs.toString()}`
    );
  },

  globalSearch: (q: string) =>
    requestJson<GlobalSearchResults>(`/api/v1/search?q=${encodeURIComponent(q)}`),

  listActivity: (params?: { project_id?: string; action_prefix?: string; limit?: number }) => {
    const qs = new URLSearchParams();
    if (params?.project_id) qs.set("project_id", params.project_id);
    if (params?.action_prefix) qs.set("action_prefix", params.action_prefix);
    if (params?.limit) qs.set("limit", String(params.limit));
    return requestJson<{ items: AuditEventItem[] }>(`/api/v1/activity?${qs.toString()}`);
  },

  listNotifications: () =>
    requestJson<{ unread_count: number; items: NotificationItem[] }>("/api/v1/notifications"),

  markNotificationRead: (id: string) =>
    requestJson<{ id: string; is_read: boolean }>(`/api/v1/notifications/${id}/read`, {
      method: "POST",
    }),

  markAllNotificationsRead: () =>
    requestJson<{ marked_read: number }>("/api/v1/notifications/read-all", {
      method: "POST",
    }),

  /* Projects */
  listProjects: async (params?: {
    search?: string;
    status?: string;
    include_archived?: boolean;
    sort_by?: string;
  }) => {
    const qs = new URLSearchParams();
    if (params?.search) qs.set("search", params.search);
    if (params?.status) qs.set("status", params.status);
    if (params?.include_archived) qs.set("include_archived", "true");
    if (params?.sort_by) qs.set("sort_by", params.sort_by);
    return requestJson<{ total: number; items: ProjectSummary[] }>(
      `/api/v1/projects?${qs.toString()}`
    );
  },

  createProject: (payload: {
    name: string;
    description?: string;
    client_name?: string;
    domain?: string;
    source_locale: string;
    target_locale: string;
    default_translator_id?: string | null;
    default_reviewer_id?: string | null;
    due_at?: string | null;
    create_default_resources?: boolean;
    primary_tm_id?: string | null;
    primary_termbase_id?: string | null;
  }) =>
    requestJson<ProjectDetail>("/api/v1/projects", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getProject: (projectId: string) => requestJson<ProjectDetail>(`/api/v1/projects/${projectId}`),

  updateProject: (projectId: string, payload: Record<string, unknown>) =>
    requestJson<ProjectSummary>(`/api/v1/projects/${projectId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  archiveProject: (projectId: string) =>
    requestJson<ProjectSummary>(`/api/v1/projects/${projectId}/archive`, { method: "POST" }),

  restoreProject: (projectId: string) =>
    requestJson<ProjectSummary>(`/api/v1/projects/${projectId}/restore`, { method: "POST" }),

  deleteProject: (projectId: string, confirmName: string) =>
    requestJson<{ deleted_project_id: string }>(`/api/v1/projects/${projectId}?confirm_name=${encodeURIComponent(confirmName)}`, {
      method: "DELETE",
    }),

  /* Documents & DEF-001 Single-Request Verified Preview */
  uploadDocument: (
    projectId: string,
    file: File,
    options: {
      translate_headers_footers?: boolean;
      translate_footnotes?: boolean;
      translate_comments?: boolean;
    } = {}
  ) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("translate_headers_footers", String(options.translate_headers_footers ?? true));
    fd.append("translate_footnotes", String(options.translate_footnotes ?? true));
    fd.append("translate_comments", String(options.translate_comments ?? true));
    return requestJson<DocumentSummary>(`/api/v1/projects/${projectId}/documents`, {
      method: "POST",
      body: fd,
    });
  },

  ingestSampleDocx: (projectId: string) =>
    requestJson<DocumentSummary>(`/api/v1/projects/${projectId}/sample-docx`, {
      method: "POST",
    }),

  getDocument: (documentId: string) =>
    requestJson<DocumentSummary>(`/api/v1/documents/${documentId}`),

  updateDocumentAssignment: (
    documentId: string,
    payload: {
      assigned_translator_id?: string | null;
      assigned_reviewer_id?: string | null;
      due_at?: string | null;
      workflow_status?: string;
    }
  ) =>
    requestJson<DocumentSummary>(`/api/v1/documents/${documentId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  transitionDocumentWorkflow: (
    documentId: string,
    target_workflow_status: string,
    note = ""
  ) =>
    requestJson<DocumentSummary>(`/api/v1/documents/${documentId}/workflow`, {
      method: "POST",
      body: JSON.stringify({ target_workflow_status, note }),
    }),

  getDocumentPreview: (documentId: string) =>
    requestJson<VerifiedDocumentPreview>(`/api/v1/documents/${documentId}/preview`),

  getDocumentQa: (documentId: string) =>
    requestJson<DocumentQaSummary>(`/api/v1/documents/${documentId}/qa`),

  rerunDocumentQa: (documentId: string) =>
    requestJson<{
      status: string;
      document_id: string;
      segments_checked: number;
      blocking_segments: number;
      warning_count: number;
    }>(`/api/v1/documents/${documentId}/qa/run`, { method: "POST" }),

  exportDocx: (documentId: string, requireAllConfirmed = false, notes = "") =>
    requestJson<ExportDocxResponse>(`/api/v1/documents/${documentId}/export`, {
      method: "POST",
      body: JSON.stringify({ require_all_confirmed: requireAllConfirmed, notes }),
    }),

  exportXliff: (documentId: string) =>
    requestJson<{
      export_artifact_id: string;
      export_filename: string;
      sha256: string;
      download_url: string;
    }>(`/api/v1/documents/${documentId}/export-xliff`, { method: "POST" }),

  listDocumentDeliveries: (documentId: string) =>
    requestJson<{ items: ExportDeliveryItem[] }>(`/api/v1/documents/${documentId}/deliveries`),

  listDeliveries: (projectId?: string) =>
    requestJson<{ items: ExportDeliveryItem[] }>(
      `/api/v1/deliveries${projectId ? `?project_id=${encodeURIComponent(projectId)}` : ""}`
    ),

  /* Segments, Assistance, Review & Comments */
  querySegments: async (
    documentId: string,
    params: {
      search?: string;
      status?: string;
      story?: string;
      qa?: string;
      offset?: number;
      limit?: number;
    } = {}
  ): Promise<SegmentQueryResponse> => {
    const qs = new URLSearchParams();
    if (params.search) qs.set("search", params.search);
    if (params.status && params.status !== "all") qs.set("status", params.status);
    if (params.story && params.story !== "all") qs.set("story", params.story);
    if (params.qa && params.qa !== "all") qs.set("qa", params.qa);
    qs.set("offset", String(params.offset ?? 0));
    qs.set("limit", String(params.limit ?? 1000));
    const raw = await requestJson<Record<string, unknown>>(
      `/api/v1/documents/${documentId}/segments?${qs.toString()}`
    );
    const rawItems = (raw.items as Array<Record<string, unknown>>) || [];
    return {
      total_in_document: Number(raw.total_in_document ?? rawItems.length),
      matched_count: Number(raw.total_matching ?? raw.matched_count ?? rawItems.length),
      status_breakdown: (raw.status_counts as Record<string, number>) || {},
      offset: Number(raw.offset || 0),
      limit: Number(raw.limit || 1000),
      items: rawItems.map(mapSegmentDto),
    };
  },

  saveSegmentTarget: async (
    segmentId: string,
    payload: {
      target_text: string;
      status: string;
      based_on_revision_no: number;
      idempotency_key: string;
      origin?: string;
      comment?: string;
      propagate_repetitions?: boolean;
    }
  ): Promise<SaveSegmentResponse> => {
    const raw = await requestJson<Record<string, unknown>>(
      `/api/v1/segments/${segmentId}/target`,
      {
        method: "PUT",
        body: JSON.stringify(payload),
      }
    );
    return {
      segment: mapSegmentDto(raw.segment as Record<string, unknown>),
      tm_updated: Boolean(raw.tm_updated),
      propagated_segment_ids: ((raw.propagated_segment_ids as string[]) || []).map(String),
      idempotent_replay: Boolean(raw.idempotent_replay),
    };
  },

  acquireLease: (segmentId: string) =>
    requestJson<{ segment_id: string; lease_user_id: string; lease_expires_at: string }>(
      `/api/v1/segments/${segmentId}/lease`,
      { method: "POST" }
    ),

  getSegmentAssistance: async (segmentId: string): Promise<SegmentAssistanceResponse> => {
    const raw = await requestJson<Record<string, unknown>>(
      `/api/v1/segments/${segmentId}/assistance`
    );
    const rawTm = (raw.tm_matches as Array<Record<string, unknown>>) || [];
    const rawTerms = (raw.term_hits as Array<Record<string, unknown>>) || [];
    const rawRevs = (raw.revisions as Array<Record<string, unknown>>) || [];
    return {
      segment_id: String(raw.segment_id || segmentId),
      tm_matches: rawTm.map(
        (m): TmMatchDto => ({
          entry_id: String(m.entry_id || ""),
          tm_id: String(m.tm_id || ""),
          source_text: String(m.source_text || ""),
          target_text: String(m.target_text || ""),
          source_plain: String(m.source_plain || ""),
          target_plain: String(m.target_plain || ""),
          score: Number(m.score || 0),
          match_Tier:
            m.match_type === "context"
              ? "context_101"
              : m.match_type === "exact"
                ? "exact_100"
                : "fuzzy",
          origin: String(m.origin || "human"),
          usage_count: Number(m.usage_count || 1),
          updated_at: String(m.updated_at || ""),
        })
      ),
      term_hits: rawTerms.map(
        (h): TermHitDto => ({
          concept_id: String(h.concept_id || ""),
          domain: String(h.domain || ""),
          definition: String(h.definition || ""),
          source_term: String(h.source_term || ""),
          source_status: String(h.source_status || "preferred"),
          target_terms: ((h.target_terms as Array<Record<string, unknown>>) || []).map((tt) => ({
            term_text: String(tt.term_text || ""),
            status: (tt.status as "preferred" | "admitted" | "forbidden") || "preferred",
            note: String(tt.note || ""),
          })),
        })
      ),
      revisions: rawRevs.map((r) => ({
        revision_no: Number(r.revision_no || 0),
        based_on_revision_no: r.based_on_revision_no !== null ? Number(r.based_on_revision_no) : null,
        target_text: String(r.target_text || ""),
        target_plain: String(r.target_plain || ""),
        status: String(r.status || ""),
        origin: String(r.origin || ""),
        author_id: r.author_id ? String(r.author_id) : null,
        author_name: r.author_name ? String(r.author_name) : "System",
        comment: String(r.comment || ""),
        created_at: r.created_at ? String(r.created_at) : null,
      })),
    };
  },

  listSegmentComments: (segmentId: string) =>
    requestJson<{ items: SegmentCommentItem[] }>(`/api/v1/segments/${segmentId}/comments`),

  addSegmentComment: (
    segmentId: string,
    comment_kind: SegmentCommentItem["comment_kind"],
    body: string
  ) =>
    requestJson<{
      id: string;
      segment_id: string;
      segment_status: string;
      current_revision_no: number;
      comment_kind: string;
      body: string;
      author_name: string;
      resolved: boolean;
      created_at: string;
    }>(`/api/v1/segments/${segmentId}/comments`, {
      method: "POST",
      body: JSON.stringify({ comment_kind, body }),
    }),

  resolveSegmentComment: (commentId: string, resolved: boolean) =>
    requestJson<{ id: string; resolved: boolean }>(`/api/v1/comments/${commentId}`, {
      method: "PATCH",
      body: JSON.stringify({ resolved }),
    }),

  reviewSegmentAction: (
    segmentId: string,
    action: "approve" | "lock" | "unlock" | "return_for_correction",
    note = ""
  ) =>
    requestJson<{ segment_id: string; status: string; current_revision_no: number }>(
      `/api/v1/segments/${segmentId}/review-action`,
      {
        method: "POST",
        body: JSON.stringify({ action, note }),
      }
    ),

  overrideQaFinding: (findingId: string, reason: string) =>
    requestJson<{ finding_id: string; overridden: boolean; segment_has_blocking_qa: boolean }>(
      `/api/v1/qa-findings/${findingId}/override`,
      {
        method: "POST",
        body: JSON.stringify({ reason }),
      }
    ),

  /* Translation Memory & Termbase Workspaces */
  listTms: () => requestJson<{ items: TmResource[] }>("/api/v1/tms"),

  createTm: (payload: {
    name: string;
    description?: string;
    source_locale: string;
    target_locale: string;
    is_writable?: boolean;
  }) =>
    requestJson<TmResource>("/api/v1/tms", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  deleteTm: (tmId: string) =>
    requestJson<{ deleted_tm_id: string }>(`/api/v1/tms/${tmId}`, { method: "DELETE" }),

  listTmEntries: (tmId: string, search = "", status = "all", offset = 0, limit = 100) => {
    const qs = new URLSearchParams({
      offset: String(offset),
      limit: String(limit),
    });
    if (search) qs.set("search", search);
    if (status && status !== "all") qs.set("status", status);
    return requestJson<{ tm_id: string; total: number; items: TmEntryItem[] }>(
      `/api/v1/tms/${tmId}/entries?${qs.toString()}`
    );
  },

  addTmEntry: (tmId: string, payload: { source_text: string; target_text: string; status?: string }) =>
    requestJson<{ id: string; status: string }>(`/api/v1/tms/${tmId}/entries`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateTmEntry: (
    tmId: string,
    entryId: string,
    payload: { source_text: string; target_text: string; status?: string }
  ) =>
    requestJson<{ id: string; status: string }>(`/api/v1/tms/${tmId}/entries/${entryId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  deleteTmEntry: (tmId: string, entryId: string) =>
    requestJson<{ deleted_entry_id: string }>(`/api/v1/tms/${tmId}/entries/${entryId}`, {
      method: "DELETE",
    }),

  searchConcordance: (
    tmId: string,
    query: string,
    searchIn: "source" | "target" = "source"
  ) =>
    requestJson<{
      items: Array<{
        entry_id: string;
        source_plain: string;
        target_plain: string;
        source_locale: string;
        target_locale: string;
        status: string;
        updated_at: string;
      }>;
    }>(
      `/api/v1/tms/${tmId}/concordance?q=${encodeURIComponent(query)}&side=${searchIn}`
    ),

  importTmx: (tmId: string, file: File, conflictPolicy = "keep_newest") => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("conflict_policy", conflictPolicy);
    return requestJson<{
      entries_imported: number;
      entries_updated: number;
      duplicates_skipped: number;
      conflicts_detected: number;
    }>(`/api/v1/tms/${tmId}/import-tmx`, { method: "POST", body: fd });
  },

  listTermbases: () => requestJson<{ items: TermbaseResource[] }>("/api/v1/termbases"),

  createTermbase: (payload: { name: string; description?: string }) =>
    requestJson<TermbaseResource>("/api/v1/termbases", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  deleteTermbase: (tbId: string) =>
    requestJson<{ deleted_termbase_id: string }>(`/api/v1/termbases/${tbId}`, {
      method: "DELETE",
    }),

  listConcepts: (termbaseId: string) =>
    requestJson<{ items: TermConceptItem[] }>(`/api/v1/termbases/${termbaseId}/concepts`),

  addConcept: (
    termbaseId: string,
    payload: {
      domain: string;
      definition: string;
      terms: Array<{
        locale: string;
        term_text: string;
        status: "preferred" | "admitted" | "forbidden";
        note?: string;
      }>;
    }
  ) =>
    requestJson<{ id: string }>(`/api/v1/termbases/${termbaseId}/concepts`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateConcept: (
    termbaseId: string,
    conceptId: string,
    payload: {
      domain: string;
      definition: string;
      terms: Array<{
        locale: string;
        term_text: string;
        status: "preferred" | "admitted" | "forbidden";
        note?: string;
      }>;
    }
  ) =>
    requestJson<{ concept_id: string }>(`/api/v1/termbases/${termbaseId}/concepts/${conceptId}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),

  deleteConcept: (termbaseId: string, conceptId: string) =>
    requestJson<{ deleted_concept_id: string }>(
      `/api/v1/termbases/${termbaseId}/concepts/${conceptId}`,
      { method: "DELETE" }
    ),

  importGlossary: (
    termbaseId: string,
    file: File,
    sourceLocale = "en-US",
    targetLocale = "fr-FR"
  ) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("source_locale", sourceLocale);
    fd.append("target_locale", targetLocale);
    return requestJson<{ concepts_imported: number; terms_imported: number }>(
      `/api/v1/termbases/${termbaseId}/import`,
      { method: "POST", body: fd }
    );
  },

  /* Cross-Project QA, Reports & Administration */
  getQaOverview: (params?: { project_id?: string; severity?: string; status?: string }) => {
    const qs = new URLSearchParams();
    if (params?.project_id) qs.set("project_id", params.project_id);
    if (params?.severity) qs.set("severity", params.severity);
    if (params?.status) qs.set("status", params.status);
    return requestJson<QaOverviewResponse>(`/api/v1/qa/overview?${qs.toString()}`);
  },

  getReportsSummary: () => requestJson<ReportsSummaryResponse>("/api/v1/reports/summary"),

  adminListUsers: () => requestJson<{ items: UserProfile[] }>("/api/v1/admin/users"),

  adminCreateUser: (payload: {
    email: string;
    display_name: string;
    role: string;
    job_title?: string;
    password: string;
  }) =>
    requestJson<UserProfile>("/api/v1/admin/users", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  adminUpdateUser: (
    userId: string,
    payload: {
      display_name?: string;
      role?: string;
      job_title?: string;
      is_active?: boolean;
      reset_password?: string;
    }
  ) =>
    requestJson<UserProfile>(`/api/v1/admin/users/${userId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  adminGetDiagnostics: () => requestJson<AdminDiagnosticsResponse>("/api/v1/admin/diagnostics"),

  adminGetIntegrationReadiness: () =>
    requestJson<{
      isolation_status: string;
      production_tmu_connected: boolean;
      legacy_veritascat_untouched: boolean;
      contracts: Array<{ domain: string; interface: string; status: string }>;
    }>("/api/v1/admin/integration-readiness"),

  /* Authenticated Binary & Interchange Downloads */
  downloadArtifact: (downloadPath: string, fallbackFilename: string, expectedExtension?: string) =>
    downloadAuthenticatedFile(downloadPath, { fallbackFilename, expectedExtension }),

  downloadTmx: (tmId: string, fallbackFilename?: string) =>
    downloadAuthenticatedFile(`/api/v1/tms/${tmId}/export-tmx`, {
      fallbackFilename: fallbackFilename || `${tmId.slice(0, 8)}_memory.tmx`,
      expectedExtension: ".tmx",
    }),

  downloadTbx: (tbId: string, fallbackFilename?: string) =>
    downloadAuthenticatedFile(`/api/v1/termbases/${tbId}/export-tbx`, {
      fallbackFilename: fallbackFilename || `${tbId.slice(0, 8)}_glossary.tbx`,
      expectedExtension: ".tbx",
    }),

  downloadCsv: (tbId: string, fallbackFilename?: string) =>
    downloadAuthenticatedFile(`/api/v1/termbases/${tbId}/export-csv`, {
      fallbackFilename: fallbackFilename || `${tbId.slice(0, 8)}_glossary.csv`,
      expectedExtension: ".csv",
    }),
};
