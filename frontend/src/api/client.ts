import {
  ActorSummary,
  AdminDiagnosticsResponse,
  AdminResetMfaResponse,
  ApiClientError,
  AuditEventItem,
  AuthMeResponse,
  ClientHandoverListResponse,
  ClientHandoverPackageDto,
  DeliveryEvidenceResponse,
  DashboardData,
  DeliveryAttestationPublicKeyResponse,
  DeliveryOperationsReportResponse,
  DeliveryPackageDto,
  DocumentFindReplaceResponse,
  DocumentLeverageAnalysis,
  DocumentLifecycleResponse,
  DocumentQaSummary,
  DocumentReviewDecisionDto,
  DocumentRevisionCompareDto,
  DocumentRevisionTimelineItem,
  DocumentSummary,
  ExportDeliveryItem,
  ExportDocxResponse,
  GlobalSearchResults,
  InlineTagDto,
  LoginResponse,
  LoginUnionResponse,
  MfaDisableResponse,
  MfaEnrollmentConfirmResponse,
  MfaEnrollmentStartResponse,
  MfaRecoveryRegenerateResponse,
  MfaStatusResponse,
  MfaStepUpResponse,
  NotificationCatalogueResponse,
  NotificationDeliveryAttempt,
  NotificationDeliveryHealthResponse,
  NotificationDeliveryOperationRow,
  NotificationDeliveryOperationsResponse,
  NotificationDeliveryTopologyResponse,
  IdentityLinkDto,
  IdentityLinkListResponse,
  IdentityProviderDiagnosisDto,
  IdentityProviderDto,
  IdentityProviderListResponse,
  IdentityProviderPayload,
  ScimGroupListResponse,
  ScimTokenDto,
  ScimTokenIssuedDto,
  ScimTokenListResponse,
  ApiCredentialCreatePayload,
  ApiCredentialDto,
  ApiCredentialIssuedDto,
  ApiCredentialListDto,
  WebhookDeliveryAttemptsDto,
  WebhookDeliveryListDto,
  WebhookEndpointCreatePayload,
  WebhookEndpointDto,
  WebhookEndpointListDto,
  WebhookSecretIssuedDto,
  SsoAvailabilityDto,
  SsoCallbackResponse,
  SsoStartResponse,
  ReportDrillDownResponse,
  ReportPayload,
  ReportQueryParams,
  ReportingCatalogueResponse,
  ReportSnapshotDto,
  ReportSnapshotListResponse,
  ReportSubscriptionCatalogueResponse,
  ReportSubscriptionDefinitionPayload,
  ReportSubscriptionDto,
  ReportSubscriptionEventListResponse,
  ReportSubscriptionExecutionDto,
  ReportSubscriptionHealthResponse,
  ReportSubscriptionListResponse,
  ReportSubscriptionPreviewResponse,
  NotificationItem,
  NotificationPreferencesResponse,
  NotificationPreferencesUpdatePayload,
  QualityAnalyticsResponse,
  QualityCalibrationExerciseDto,
  QualityEvaluationDto,
  QualityEvaluationsResponse,
  QualityFindingDto,
  QualityFrameworkDto,
  QualityFrameworkVersionDto,
  QualityFrameworksResponse,
  QualityScoringProfileDto,
  QualityScoringProfileVersionDto,
  QualityScoringProfilesResponse,
  QualitySegmentFindingsResponse,
  QualitySeverity,
  SchedulingEventDto,
  SchedulingExecutionDto,
  SchedulingHealthResponse,
  SchedulingProviderCatalogueResponse,
  SchedulingScheduleCreatePayload,
  SchedulingScheduleDetailDto,
  SchedulingScheduleDto,
  SchedulingScheduleUpdatePayload,
  OrgMfaPolicyResponse,
  MtBatchResponse,
  MtProvidersResponse,
  MtTranslateResponse,
  ProjectMtConfigDto,
  PretranslateDocumentResponse,
  ProjectClientAccessResponse,
  ProjectDetail,
  ProjectResourceBindings,
  ProjectSummary,
  BusinessCalendarDto,
  BusinessCalendarDefinitionInput,
  BusinessCalendarListResponse,
  BusinessCalendarReferenceResponse,
  BusinessCalendarVersionDto,
  EscalationPolicyDefinitionInput,
  EscalationPolicyDto,
  EscalationPolicyListResponse,
  EscalationRuleInput,
  SlaDashboardSummaryDto,
  SlaEscalationDto,
  SlaEscalationListResponse,
  SlaMode,
  SlaWorkerHealthDto,
  SlaWorkerRunDto,
  WorkflowDashboardResponse,
  WorkflowEligibleAssignee,
  WorkflowHistoryResponse,
  WorkflowInstanceDto,
  WorkflowMyTasksResponse,
  WorkflowProjectResponse,
  WorkflowSlaPolicyDto,
  WorkflowStageInput,
  WorkflowTemplateDetailResponse,
  WorkflowTemplateListResponse,
  WorkflowTemplateSummary,
  WorkflowTemplateVersionSummary,
  WorkflowTransitionAction,
  QaFindingDto,
  QaOverviewResponse,
  QaProfileSettings,
  ReportsSummaryResponse,
  ReviewerQueueSummaryResponse,
  SaveSegmentResponse,
  SecurityAuditListResponse,
  SegmentAssistanceResponse,
  SegmentCommentItem,
  SegmentDto,
  SegmentQueryResponse,
  SegmentRevisionCompareDto,
  SegmentRevisionDto,
  TermConceptItem,
  TermHitDto,
  TermbaseResource,
  TmDiffToken,
  TmEntryItem,
  TmMatchDto,
  TmResource,
  TrackedChangeDto,
  UserProfile,
  UserSessionListResponse,
  VerifiedDocumentPreview,
  DocumentVisualPreviewState,
  OcrWorkerCapabilitiesDto,
  PdfDocumentStateResponse,
  PdfExtractionMode,
  ReprocessPdfOcrResponse,
} from "../types/cat";

export function normalizeApiBaseUrl(raw: string | undefined): string {
  if (!raw) return "";
  return raw
    .trim()
    .replace(/\/+$/, "")
    .replace(/\/api\/v1$/i, "");
}

const CONFIGURED_API_BASE = normalizeApiBaseUrl(
  import.meta.env?.VITE_API_BASE_URL as string | undefined
);

const SESSION_TOKEN_KEY = "tmu_cat_session_token";
const SESSION_EXPIRES_AT_KEY = "tmu_cat_session_expires_at";
const DEV_ACTOR_KEY = "tmu_cat_dev_actor_id";

/**
 * Credentials mode for the two single-sign-on calls that carry a cookie.
 *
 * The binding and handoff cookies are the mechanism, so both calls must be allowed to send *and receive* them
 * across origins: `same-origin` (the default) silently drops them whenever `VITE_API_BASE_URL` points at a
 * different host, which is exactly the deployment this platform targets. Every other call is token-authenticated
 * and deliberately keeps the default, so an `Authorization` header is never accompanied by ambient cookies.
 */
const SSO_CREDENTIALS: RequestCredentials = "include";

export function resolveApiUrl(path: string): string {
  if (!path.startsWith("/")) return path;
  return CONFIGURED_API_BASE ? `${CONFIGURED_API_BASE}${path}` : path;
}

function readStorageWithAvailability(key: string): {
  available: boolean;
  value: string | null;
} {
  try {
    if (typeof window === "undefined" || !window.localStorage) {
      return { available: false, value: null };
    }
    return { available: true, value: window.localStorage.getItem(key) };
  } catch {
    return { available: false, value: null };
  }
}

function writeStorageItem(key: string, value: string | null): void {
  try {
    if (typeof window === "undefined" || !window.localStorage) return;
    if (value) {
      window.localStorage.setItem(key, value);
    } else {
      window.localStorage.removeItem(key);
    }
  } catch {
    // ignore storage errors in restricted environments
  }
}

let memorySessionToken: string | null = readStorageWithAvailability(SESSION_TOKEN_KEY).value;
let memorySessionExpiresAt: string | null =
  readStorageWithAvailability(SESSION_EXPIRES_AT_KEY).value;
let expiredSessionDetected = false;

export function clearStoredSession(): void {
  memorySessionToken = null;
  memorySessionExpiresAt = null;
  writeStorageItem(SESSION_TOKEN_KEY, null);
  writeStorageItem(SESSION_EXPIRES_AT_KEY, null);
  writeStorageItem(DEV_ACTOR_KEY, null);
}

export function getStoredSessionExpiresAt(): string | null {
  const fromStorage = readStorageWithAvailability(SESSION_EXPIRES_AT_KEY);
  if (fromStorage.available) {
    memorySessionExpiresAt = fromStorage.value;
    return fromStorage.value;
  }
  return memorySessionExpiresAt;
}

export function isTimestampExpired(isoTimestamp: string | null): boolean {
  if (!isoTimestamp) return false;
  const parsed = Date.parse(isoTimestamp);
  if (Number.isNaN(parsed)) return false;
  return parsed <= Date.now();
}

export function getStoredSessionToken(): string | null {
  const fromStorage = readStorageWithAvailability(SESSION_TOKEN_KEY);
  const current = fromStorage.available ? fromStorage.value : memorySessionToken;
  if (!current) {
    memorySessionToken = null;
    memorySessionExpiresAt = null;
    return null;
  }
  const expiresAt = getStoredSessionExpiresAt();
  if (isTimestampExpired(expiresAt)) {
    expiredSessionDetected = true;
    clearStoredSession();
    return null;
  }
  memorySessionToken = current;
  return current;
}

export function consumeExpiredSessionDetection(): boolean {
  const wasExpired = expiredSessionDetected;
  expiredSessionDetected = false;
  return wasExpired;
}

export function setStoredSessionToken(
  token: string | null,
  expiresAt?: string | null
): void {
  if (!token) {
    clearStoredSession();
    return;
  }
  expiredSessionDetected = false;
  memorySessionToken = token;
  memorySessionExpiresAt = expiresAt ?? null;
  writeStorageItem(SESSION_TOKEN_KEY, token);
  writeStorageItem(SESSION_EXPIRES_AT_KEY, expiresAt ?? null);
  writeStorageItem(DEV_ACTOR_KEY, null);
}

/**
 * Retained strictly as a cleared no-op for test teardown compatibility.
 * Browser clients never attach development actor spoofing headers.
 */
export function setDevActorHeader(_actorId: string | null): void {
  writeStorageItem(DEV_ACTOR_KEY, null);
}

export function getDevActorHeader(): string | null {
  return null;
}

export const AUTH_SESSION_EXPIRED_EVENT = "tmu-cat:session-expired";
export const SESSION_STORAGE_KEY = SESSION_TOKEN_KEY;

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

export function buildAuthHeaders(extra?: HeadersInit): Headers {
  const headers = new Headers(extra || {});
  const activeToken = getStoredSessionToken();
  if (activeToken) {
    headers.set("Authorization", `Bearer ${activeToken}`);
  }
  return headers;
}

function handleUnauthorizedResponse(path: string, reason?: string): void {
  if (
    path === "/api/v1/auth/login" ||
    path === "/api/v1/auth/login/mfa"
  ) {
    return;
  }
  clearStoredSession();
  if (typeof window !== "undefined" && typeof window.dispatchEvent === "function") {
    window.dispatchEvent(
      new CustomEvent(AUTH_SESSION_EXPIRED_EVENT, { detail: { path, reason } })
    );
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

/**
 * Build a report query string once, so every reporting call omits empty filters identically (an empty
 * `project_id=` would be rejected by the API rather than ignored).
 */
function reportQueryString(
  query: ReportQueryParams & { kind?: string } = {},
  format?: "csv" | "pdf"
): string {
  const params = new URLSearchParams();
  if (query.kind) params.set("kind", query.kind);
  if (format) params.set("format", format);
  if (query.projectId) params.set("project_id", query.projectId);
  if (query.windowPreset) params.set("window_preset", query.windowPreset);
  if (query.startDate) params.set("start_date", query.startDate);
  if (query.endDate) params.set("end_date", query.endDate);
  if (query.timezone) params.set("timezone", query.timezone);
  if (query.bucket) params.set("bucket", query.bucket);
  if (query.sections && query.sections.length > 0) {
    for (const section of query.sections) params.append("sections", section);
  }
  const text = params.toString();
  return text ? `?${text}` : "";
}

export async function fetchAuthenticatedBlob(path: string): Promise<Blob> {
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
    throw new ApiClientError(res.status, errBody, `Binary fetch failed with HTTP ${res.status}`);
  }

  return res.blob();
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

interface RequestJsonOptions extends RequestInit {
  skipAuthExpiredEvent?: boolean;
}

async function requestJson<T>(path: string, init: RequestJsonOptions = {}): Promise<T> {
  const { skipAuthExpiredEvent = false, ...fetchInit } = init;
  const headers = buildAuthHeaders(fetchInit.headers);
  const isFormData =
    typeof FormData !== "undefined" && fetchInit.body instanceof FormData;
  if (isFormData) {
    // Never set a manual Content-Type on FormData uploads so fetch generates the exact multipart boundary
    headers.delete("Content-Type");
  } else if (fetchInit.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(resolveApiUrl(path), { ...fetchInit, headers });
  if (!res.ok) {
    const errBody = await parseErrorPayload(res);
    const errCode = String(
      errBody.error_code ||
        ((errBody.error as Record<string, unknown> | undefined)?.code as string | undefined) ||
        ""
    );
    if (res.status === 401 && !skipAuthExpiredEvent) {
      handleUnauthorizedResponse(path);
    } else if (
      res.status === 403 &&
      !skipAuthExpiredEvent &&
      (errCode === "MFA_ENROLLMENT_REQUIRED" || errCode === "MFA_REQUIRED")
    ) {
      handleUnauthorizedResponse(path, errCode);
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

function mapTrackedChangeDto(raw: Record<string, unknown>): TrackedChangeDto {
  const resolvedRev = raw.resolved_revision_no ?? raw.decided_revision_no;
  return {
    id: String(raw.id || ""),
    segment_id: String(raw.segment_id || ""),
    document_id: String(raw.document_id || ""),
    ordinal_in_batch: Number(raw.change_order ?? raw.ordinal_in_batch ?? 0),
    change_type: (raw.change_type as TrackedChangeDto["change_type"]) || "replace",
    before_fragment: String(raw.before_text ?? raw.before_fragment ?? ""),
    after_fragment: String(raw.after_text ?? raw.after_fragment ?? ""),
    before_plain: String(raw.before_plain ?? ""),
    after_plain: String(raw.after_plain ?? ""),
    token_start: Number(raw.current_token_start ?? raw.token_start ?? 0),
    token_end: Number(raw.current_token_end ?? raw.token_end ?? 0),
    status: (raw.status as TrackedChangeDto["status"]) || "pending",
    based_on_revision_no: Number(raw.base_revision_no ?? raw.based_on_revision_no ?? 0),
    proposed_revision_no: Number(raw.created_revision_no ?? raw.proposed_revision_no ?? 0),
    decided_revision_no:
      resolvedRev !== null && resolvedRev !== undefined ? Number(resolvedRev) : null,
    author_id: raw.author_id ? String(raw.author_id) : null,
    author_name: raw.author_name ? String(raw.author_name) : "System",
    author_role: raw.author_role ? String(raw.author_role) : null,
    decided_by_id: raw.resolved_by_id
      ? String(raw.resolved_by_id)
      : raw.decided_by_id
        ? String(raw.decided_by_id)
        : null,
    decided_by_name: raw.resolved_by_name
      ? String(raw.resolved_by_name)
      : raw.decided_by_name
        ? String(raw.decided_by_name)
        : null,
    decision_note: String(raw.resolution_note ?? raw.decision_note ?? ""),
    created_at: raw.created_at ? String(raw.created_at) : null,
    decided_at: raw.resolved_at
      ? String(raw.resolved_at)
      : raw.decided_at
        ? String(raw.decided_at)
        : null,
  };
}

function mapRevisionDiffHunk(raw: Record<string, unknown>) {
  return {
    op: (raw.op as "equal" | "insert" | "delete" | "replace") || "equal",
    before_fragment: String(raw.before_text ?? raw.before_fragment ?? ""),
    after_fragment: String(raw.after_text ?? raw.after_fragment ?? ""),
    before_plain: String(raw.before_plain ?? ""),
    after_plain: String(raw.after_plain ?? ""),
  };
}

/**
 * Phase 21 — map the server's per-segment human quality object.
 *
 * The API always sends `linguistic_quality` (zeroed on a segment nobody evaluated), and the editor badge is
 * rendered straight from it. This was missing from the mapper while the backend already served the field,
 * which meant the badge never appeared in the running application even though the response carried the
 * data — a mapper that silently drops a field is indistinguishable, from the user's side, from a backend
 * that never sends it. Numbers are coerced, and `max_severity` is validated against the closed severity
 * set so a future server-side severity can never be rendered with the wrong styling.
 */
function mapSegmentLinguisticQuality(
  raw: unknown
): SegmentDto["linguistic_quality"] {
  if (!raw || typeof raw !== "object") return undefined;
  const value = raw as Record<string, unknown>;
  const severity = value.max_severity;
  const allowed: ReadonlyArray<string> = ["critical", "major", "minor", "neutral"];
  return {
    open_findings: Number(value.open_findings ?? 0),
    critical: Number(value.critical ?? 0),
    major: Number(value.major ?? 0),
    minor: Number(value.minor ?? 0),
    neutral: Number(value.neutral ?? 0),
    max_severity:
      typeof severity === "string" && allowed.includes(severity)
        ? (severity as NonNullable<SegmentDto["linguistic_quality"]>["max_severity"])
        : null,
  };
}

function mapSegmentDto(raw: Record<string, unknown>): SegmentDto {
  const lease = (raw.lease as Record<string, unknown> | null) || null;
  const rawTags = (raw.inline_tags as Array<Record<string, unknown>>) || [];
  const rawFindings = (raw.qa_findings as Array<Record<string, unknown>>) || [];
  const rawTrackedChanges = (raw.tracked_changes as Array<Record<string, unknown>>) || [];
  const rawBbox = Array.isArray(raw.pdf_bbox) && raw.pdf_bbox.length === 4
    ? ([
        Number(raw.pdf_bbox[0]),
        Number(raw.pdf_bbox[1]),
        Number(raw.pdf_bbox[2]),
        Number(raw.pdf_bbox[3]),
      ] as [number, number, number, number])
    : null;
  return {
    id: String(raw.id),
    document_id: String(raw.document_id),
    node_id: String(raw.node_id),
    ordinal: Number(raw.ordinal),
    story_type: String(raw.story_kind || raw.story_type || "body"),
    context_path: String(raw.breadcrumb || raw.context_path || ""),
    page_number:
      raw.page_number !== undefined && raw.page_number !== null
        ? Number(raw.page_number)
        : null,
    pdf_bbox: rawBbox,
    extraction_source:
      raw.extraction_source !== undefined && raw.extraction_source !== null
        ? String(raw.extraction_source)
        : null,
    ocr_confidence:
      raw.ocr_confidence !== undefined && raw.ocr_confidence !== null
        ? Number(raw.ocr_confidence)
        : null,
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
    repetition_count: Number(raw.repetition_count || (raw.is_repetition ? 2 : 1)),
    open_comments_count: Number(raw.open_comments_count || 0),
    pending_tracked_changes_count: Number(raw.pending_tracked_changes_count || 0),
    accepted_tracked_changes_count: Number(raw.accepted_tracked_changes_count || 0),
    rejected_tracked_changes_count: Number(raw.rejected_tracked_changes_count || 0),
    tracked_changes: rawTrackedChanges.map(mapTrackedChangeDto),
    last_origin: raw.last_origin ? String(raw.last_origin) : "",
    inline_tags: rawTags.map(mapInlineTag),
    qa_findings: rawFindings.map(mapQaFinding),
    // Kept separate from `qa_findings` on purpose: machine findings and human findings are different claims.
    linguistic_quality: mapSegmentLinguisticQuality(raw.linguistic_quality),
    lease_holder_id: lease?.user_id ? String(lease.user_id) : null,
    lease_expires_at: lease?.expires_at ? String(lease.expires_at) : null,
    updated_at: raw.updated_at ? String(raw.updated_at) : null,
  };
}

export const api = {
  /* Auth & Session */
  login: async (email: string, password: string): Promise<LoginUnionResponse> => {
    const res = await requestJson<LoginUnionResponse>("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ email: email.trim(), password }),
      skipAuthExpiredEvent: true,
    });
    if (res.mfa_required || !("access_token" in res) || !res.access_token) {
      clearStoredSession();
      return res;
    }
    setStoredSessionToken(res.access_token, res.expires_at);
    return res;
  },

  completeMfaLogin: async (
    challengeToken: string,
    code: string
  ): Promise<LoginResponse> => {
    const res = await requestJson<LoginResponse>("/api/v1/auth/login/mfa", {
      method: "POST",
      body: JSON.stringify({
        challenge_token: challengeToken,
        code: code.trim(),
      }),
      skipAuthExpiredEvent: true,
    });
    setStoredSessionToken(res.access_token, res.expires_at);
    return res;
  },

  getMfaStatus: () => requestJson<MfaStatusResponse>("/api/v1/auth/mfa/status"),

  verifyMfaStepUp: (payload: {
    current_password?: string;
    code?: string;
    scope: import("../types/cat").MfaStepUpScope;
  }) =>
    requestJson<MfaStepUpResponse>("/api/v1/auth/mfa/challenge", {
      method: "POST",
      body: JSON.stringify(payload),
      skipAuthExpiredEvent: true,
    }),

  startMfaEnrollment: (payload?: {
    step_up_token?: string;
    challenge_token?: string;
  }) =>
    requestJson<MfaEnrollmentStartResponse>("/api/v1/auth/mfa/enrollment/start", {
      method: "POST",
      body: JSON.stringify(payload || {}),
      skipAuthExpiredEvent: true,
    }),

  confirmMfaEnrollment: (payload: {
    code: string;
    step_up_token?: string;
    challenge_token?: string;
  }) =>
    requestJson<MfaEnrollmentConfirmResponse>("/api/v1/auth/mfa/enrollment/confirm", {
      method: "POST",
      body: JSON.stringify(payload),
      skipAuthExpiredEvent: true,
    }),

  disableMfa: (stepUpToken: string) =>
    requestJson<MfaDisableResponse>("/api/v1/auth/mfa/disable", {
      method: "POST",
      body: JSON.stringify({ step_up_token: stepUpToken }),
      skipAuthExpiredEvent: true,
    }),

  regenerateMfaRecoveryCodes: (stepUpToken: string) =>
    requestJson<MfaRecoveryRegenerateResponse>(
      "/api/v1/auth/mfa/recovery-codes/regenerate",
      {
        method: "POST",
        body: JSON.stringify({ step_up_token: stepUpToken }),
        skipAuthExpiredEvent: true,
      }
    ),

  logout: async (): Promise<void> => {
    try {
      if (getStoredSessionToken()) {
        await requestJson<{ status: string; session_revoked?: boolean }>(
          "/api/v1/auth/logout",
          {
            method: "POST",
            skipAuthExpiredEvent: true,
          }
        );
      }
    } finally {
      clearStoredSession();
    }
  },

  getAuthMe: () => requestJson<AuthMeResponse>("/api/v1/auth/me"),

  listMySessions: (params?: { includeInactive?: boolean; limit?: number }) => {
    const qs = new URLSearchParams();
    if (params?.includeInactive) qs.set("include_inactive", "true");
    if (params?.limit) qs.set("limit", String(params.limit));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return requestJson<UserSessionListResponse>(`/api/v1/auth/sessions${suffix}`);
  },

  revokeMySession: (sessionId: string) =>
    requestJson<{
      status: string;
      session_id: string;
      session_revoked: boolean;
      is_current: boolean;
    }>(`/api/v1/auth/sessions/${encodeURIComponent(sessionId)}`, {
      method: "DELETE",
    }),

  revokeOtherSessions: () =>
    requestJson<{
      status: string;
      revoked_count: number;
      current_session_id: string;
    }>("/api/v1/auth/sessions/revoke-others", {
      method: "POST",
    }),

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

  /* Phase 19 — notification delivery, preferences and delivery operations */
  getNotificationCatalogue: () =>
    requestJson<NotificationCatalogueResponse>("/api/v1/notifications/catalogue"),

  getNotificationPreferences: () =>
    requestJson<NotificationPreferencesResponse>("/api/v1/notifications/preferences"),

  updateNotificationPreferences: (payload: NotificationPreferencesUpdatePayload) =>
    requestJson<NotificationPreferencesResponse>("/api/v1/notifications/preferences", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),

  getNotification: (id: string) =>
    requestJson<NotificationItem>(`/api/v1/notifications/${encodeURIComponent(id)}`),

  listMyDeliveries: (params?: {
    channel?: string;
    status?: string;
    page?: number;
    page_size?: number;
  }) => {
    const qs = new URLSearchParams();
    if (params?.channel) qs.set("channel", params.channel);
    if (params?.status) qs.set("status", params.status);
    if (params?.page) qs.set("page", String(params.page));
    if (params?.page_size) qs.set("page_size", String(params.page_size));
    return requestJson<NotificationDeliveryOperationsResponse>(
      `/api/v1/notifications/deliveries?${qs.toString()}`
    );
  },

  listNotificationDeliveries: (params?: {
    status?: string;
    channel?: string;
    category?: string;
    page?: number;
    page_size?: number;
  }) => {
    const qs = new URLSearchParams();
    if (params?.status) qs.set("status", params.status);
    if (params?.channel) qs.set("channel", params.channel);
    if (params?.category) qs.set("category", params.category);
    if (params?.page) qs.set("page", String(params.page));
    if (params?.page_size) qs.set("page_size", String(params.page_size));
    return requestJson<NotificationDeliveryOperationsResponse>(
      `/api/v1/notifications/operations/deliveries?${qs.toString()}`
    );
  },

  getNotificationDeliveryAttempts: (deliveryId: string) =>
    requestJson<{
      delivery: NotificationDeliveryOperationRow;
      attempts: NotificationDeliveryAttempt[];
    }>(
      `/api/v1/notifications/operations/deliveries/${encodeURIComponent(deliveryId)}/attempts`
    ),

  retryNotificationDelivery: (deliveryId: string, reason: string) =>
    requestJson<{
      delivery: NotificationDeliveryOperationRow;
      requeued: boolean;
      granted_max_attempts: number;
    }>(
      `/api/v1/notifications/operations/deliveries/${encodeURIComponent(deliveryId)}/retry`,
      { method: "POST", body: JSON.stringify({ reason }) }
    ),

  resolveNotificationDelivery: (deliveryId: string, resolution: string, reason: string) =>
    requestJson<{
      delivery: NotificationDeliveryOperationRow;
      resolution: string;
      requeued: boolean;
    }>(
      `/api/v1/notifications/operations/deliveries/${encodeURIComponent(deliveryId)}/resolve`,
      { method: "POST", body: JSON.stringify({ resolution, reason }) }
    ),

  getNotificationDeliveryHealth: () =>
    requestJson<NotificationDeliveryHealthResponse>("/api/v1/notifications/operations/health"),

  getNotificationDeliveryTopology: () =>
    requestJson<NotificationDeliveryTopologyResponse>(
      "/api/v1/notifications/operations/topology"
    ),

  /* Phase 20 — managed operations scheduling */

  getSchedulingHealth: () =>
    requestJson<SchedulingHealthResponse>("/api/v1/operations/scheduling/health"),

  getSchedulingProviders: () =>
    requestJson<SchedulingProviderCatalogueResponse>("/api/v1/operations/scheduling/providers"),

  listSchedules: () =>
    requestJson<{ generated_at: string | null; items: SchedulingScheduleDto[] }>(
      "/api/v1/operations/scheduling/schedules"
    ),

  getSchedule: (scheduleId: string) =>
    requestJson<SchedulingScheduleDetailDto>(
      `/api/v1/operations/scheduling/schedules/${encodeURIComponent(scheduleId)}`
    ),

  createSchedule: (payload: SchedulingScheduleCreatePayload) =>
    requestJson<SchedulingScheduleDetailDto>("/api/v1/operations/scheduling/schedules", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateSchedule: (scheduleId: string, payload: SchedulingScheduleUpdatePayload) =>
    requestJson<SchedulingScheduleDetailDto>(
      `/api/v1/operations/scheduling/schedules/${encodeURIComponent(scheduleId)}`,
      { method: "PATCH", body: JSON.stringify(payload) }
    ),

  listScheduleExecutions: (params?: { schedule_id?: string; status?: string; limit?: number }) => {
    const qs = new URLSearchParams();
    if (params?.schedule_id) qs.set("schedule_id", params.schedule_id);
    if (params?.status) qs.set("status", params.status);
    if (params?.limit) qs.set("limit", String(params.limit));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return requestJson<{ generated_at: string | null; items: SchedulingExecutionDto[] }>(
      `/api/v1/operations/scheduling/executions${suffix}`
    );
  },

  retryScheduleExecution: (executionId: string, reason: string) =>
    requestJson<SchedulingExecutionDto>(
      `/api/v1/operations/scheduling/executions/${encodeURIComponent(executionId)}/retry`,
      { method: "POST", body: JSON.stringify({ reason }) }
    ),

  listScheduleEvents: (limit = 25) =>
    requestJson<{ items: SchedulingEventDto[] }>(
      `/api/v1/operations/scheduling/events?limit=${limit}`
    ),

  /* Phase 21 — linguistic quality (MQM) */

  listQualityFrameworks: () =>
    requestJson<QualityFrameworksResponse>("/api/v1/quality/frameworks"),

  createQualityFramework: (payload: { framework_key: string; name: string; description?: string }) =>
    requestJson<QualityFrameworkDto>("/api/v1/quality/frameworks", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getQualityFramework: (frameworkId: string) =>
    requestJson<QualityFrameworkDto>(
      `/api/v1/quality/frameworks/${encodeURIComponent(frameworkId)}`
    ),

  createQualityFrameworkVersion: (
    frameworkId: string,
    payload: { categories?: unknown[] | null; version_note?: string },
    publish = true
  ) =>
    requestJson<QualityFrameworkVersionDto>(
      `/api/v1/quality/frameworks/${encodeURIComponent(frameworkId)}/versions?publish=${publish}`,
      { method: "POST", body: JSON.stringify(payload) }
    ),

  listQualityScoringProfiles: () =>
    requestJson<QualityScoringProfilesResponse>("/api/v1/quality/scoring-profiles"),

  createQualityScoringProfile: (payload: {
    profile_key: string;
    name: string;
    description?: string;
    framework_id?: string | null;
  }) =>
    requestJson<QualityScoringProfileDto>("/api/v1/quality/scoring-profiles", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  createQualityScoringProfileVersion: (
    profileId: string,
    frameworkVersionId: string,
    payload: {
      weights?: Record<string, Partial<Record<QualitySeverity, number>>> | null;
      normalisation?: string;
      fail_above_milli?: number | null;
      critical_limit?: number | null;
      major_limit?: number | null;
      version_note?: string;
    },
    publish = true
  ) =>
    requestJson<QualityScoringProfileVersionDto>(
      `/api/v1/quality/scoring-profiles/${encodeURIComponent(profileId)}/versions` +
        `?framework_version_id=${encodeURIComponent(frameworkVersionId)}&publish=${publish}`,
      { method: "POST", body: JSON.stringify(payload) }
    ),

  listDocumentEvaluations: (
    documentId: string,
    params?: { state?: string; offset?: number; limit?: number }
  ) => {
    const qs = new URLSearchParams();
    if (params?.state && params.state !== "all") qs.set("state", params.state);
    if (params?.offset) qs.set("offset", String(params.offset));
    if (params?.limit) qs.set("limit", String(params.limit));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return requestJson<QualityEvaluationsResponse>(
      `/api/v1/quality/documents/${encodeURIComponent(documentId)}/evaluations${suffix}`
    );
  },

  startQualityEvaluation: (
    documentId: string,
    payload: {
      framework_version_id?: string | null;
      scoring_profile_version_id?: string | null;
      evaluation_unit?: string;
    }
  ) =>
    requestJson<QualityEvaluationDto>(
      `/api/v1/quality/documents/${encodeURIComponent(documentId)}/evaluations`,
      { method: "POST", body: JSON.stringify(payload) }
    ),

  getQualityEvaluation: (evaluationId: string) =>
    requestJson<QualityEvaluationDto>(
      `/api/v1/quality/evaluations/${encodeURIComponent(evaluationId)}`
    ),

  updateQualityEvaluation: (
    evaluationId: string,
    payload: {
      expected_version: number;
      evaluation_unit?: string;
      segments_evaluated?: number;
      words_evaluated?: number;
    }
  ) =>
    requestJson<QualityEvaluationDto>(
      `/api/v1/quality/evaluations/${encodeURIComponent(evaluationId)}`,
      { method: "PATCH", body: JSON.stringify(payload) }
    ),

  addQualityFinding: (
    evaluationId: string,
    payload: {
      segment_id: string;
      category: string;
      severity: string;
      subcategory?: string | null;
      explanation: string;
      internal_note?: string;
      expected_version: number;
    }
  ) =>
    requestJson<{ finding: QualityFindingDto; evaluation: QualityEvaluationDto }>(
      `/api/v1/quality/evaluations/${encodeURIComponent(evaluationId)}/findings`,
      { method: "POST", body: JSON.stringify(payload) }
    ),

  resolveQualityFinding: (
    evaluationId: string,
    findingId: string,
    payload: { expected_version: number; resolution: string; resolution_note?: string }
  ) =>
    requestJson<{ finding: QualityFindingDto; evaluation: QualityEvaluationDto }>(
      `/api/v1/quality/evaluations/${encodeURIComponent(evaluationId)}/findings/` +
        `${encodeURIComponent(findingId)}/resolve`,
      { method: "POST", body: JSON.stringify(payload) }
    ),

  submitQualityEvaluation: (
    evaluationId: string,
    payload: { expected_version: number; reason?: string }
  ) =>
    requestJson<QualityEvaluationDto>(
      `/api/v1/quality/evaluations/${encodeURIComponent(evaluationId)}/submit`,
      { method: "POST", body: JSON.stringify(payload) }
    ),

  lockQualityEvaluation: (
    evaluationId: string,
    payload: { expected_version: number; reason?: string }
  ) =>
    requestJson<QualityEvaluationDto>(
      `/api/v1/quality/evaluations/${encodeURIComponent(evaluationId)}/lock`,
      { method: "POST", body: JSON.stringify(payload) }
    ),

  reopenQualityEvaluation: (
    evaluationId: string,
    payload: { expected_version: number; reason: string }
  ) =>
    requestJson<QualityEvaluationDto>(
      `/api/v1/quality/evaluations/${encodeURIComponent(evaluationId)}/reopen`,
      { method: "POST", body: JSON.stringify(payload) }
    ),

  getQualityAnalytics: (params?: { level?: string; bucket?: string }) => {
    const qs = new URLSearchParams();
    qs.set("level", params?.level ?? "project");
    qs.set("bucket", params?.bucket ?? "month");
    return requestJson<QualityAnalyticsResponse>(`/api/v1/quality/analytics?${qs.toString()}`);
  },

  getSegmentQualityFindings: (segmentId: string, includeResolved = false) =>
    requestJson<QualitySegmentFindingsResponse>(
      `/api/v1/quality/segments/${encodeURIComponent(segmentId)}/findings` +
        `?include_resolved=${includeResolved ? "true" : "false"}`
    ),

  listQualityCalibrationExercises: () =>
    requestJson<{ items: QualityCalibrationExerciseDto[] }>(
      "/api/v1/quality/calibration-exercises"
    ),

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

  getProjectResources: (projectId: string) =>
    requestJson<
      ProjectResourceBindings & { project_id: string; qa_settings: QaProfileSettings }
    >(`/api/v1/projects/${projectId}/resources`),

  updateProjectResources: (
    projectId: string,
    payload: {
      tm_bindings?: Array<{
        tm_id: string;
        priority: number;
        is_writable: boolean;
        penalty: number;
      }>;
      termbase_bindings?: Array<{
        termbase_id: string;
        priority: number;
      }>;
    }
  ) =>
    requestJson<
      ProjectResourceBindings & {
        project_id: string;
        primary_tm_id: string | null;
        primary_termbase_id: string | null;
      }
    >(`/api/v1/projects/${projectId}/resources`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),

  quickAddProjectTerm: (
    projectId: string,
    payload: {
      source_term: string;
      target_term: string;
      target_status?: "preferred" | "admitted" | "forbidden";
      domain?: string;
      definition?: string;
      part_of_speech?: string;
      note?: string;
      termbase_id?: string | null;
    }
  ) =>
    requestJson<{
      concept_id: string;
      termbase_id: string;
      termbase_name: string;
      source_term: string;
      target_term: string;
      target_status: string;
    }>(`/api/v1/projects/${projectId}/quick-term`, {
      method: "POST",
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
  getOcrCapabilities: () =>
    requestJson<OcrWorkerCapabilitiesDto>("/api/v1/ocr/capabilities"),

  uploadDocument: (
    projectId: string,
    file: File,
    options: {
      translate_headers_footers?: boolean;
      translate_footnotes?: boolean;
      translate_comments?: boolean;
      pdf_extraction_mode?: PdfExtractionMode;
      ocr_languages?: string[];
      pdf_ocr_dpi?: number;
    } = {}
  ) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("translate_headers_footers", String(options.translate_headers_footers ?? true));
    fd.append("translate_footnotes", String(options.translate_footnotes ?? true));
    fd.append("translate_comments", String(options.translate_comments ?? true));
    if (options.pdf_extraction_mode) {
      fd.append("pdf_extraction_mode", options.pdf_extraction_mode);
    }
    if (options.ocr_languages && options.ocr_languages.length > 0) {
      fd.append("ocr_languages", options.ocr_languages.join(","));
    }
    if (options.pdf_ocr_dpi) {
      fd.append("pdf_ocr_dpi", String(options.pdf_ocr_dpi));
    }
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

  getDocumentPdfState: (documentId: string) =>
    requestJson<PdfDocumentStateResponse>(`/api/v1/documents/${documentId}/pdf`),

  reprocessDocumentPdfOcr: (
    documentId: string,
    payload: {
      mode?: "ocr" | "hybrid";
      ocr_languages?: string[];
      dpi?: number;
      carry_over_translations?: boolean;
      idempotency_key?: string;
    } = {}
  ) =>
    requestJson<ReprocessPdfOcrResponse>(
      `/api/v1/documents/${documentId}/pdf/reprocess-ocr`,
      {
        method: "POST",
        body: JSON.stringify({
          mode: payload.mode ?? "ocr",
          ocr_languages: payload.ocr_languages,
          dpi: payload.dpi,
          carry_over_translations: payload.carry_over_translations ?? true,
          idempotency_key: payload.idempotency_key,
        }),
      }
    ),

  getDocumentVisualPreview: (documentId: string, mode: "target" | "source" = "target") =>
    requestJson<DocumentVisualPreviewState>(
      `/api/v1/documents/${documentId}/visual-preview?mode=${encodeURIComponent(mode)}`
    ),

  requestDocumentVisualPreview: (
    documentId: string,
    payload: {
      mode?: "target" | "source";
      dpi?: number;
      force_refresh?: boolean;
    } = {}
  ) =>
    requestJson<DocumentVisualPreviewState>(`/api/v1/documents/${documentId}/visual-preview`, {
      method: "POST",
      body: JSON.stringify({
        mode: payload.mode ?? "target",
        dpi: payload.dpi,
        force_refresh: payload.force_refresh ?? false,
      }),
    }),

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

  analyzeDocumentLeverage: (documentId: string) =>
    requestJson<DocumentLeverageAnalysis>(`/api/v1/documents/${documentId}/analysis`),

  pretranslateDocument: (
    documentId: string,
    payload: {
      min_score?: number;
      confirm_exact?: boolean;
      overwrite_drafts?: boolean;
      propagate_repetitions?: boolean;
    }
  ) =>
    requestJson<PretranslateDocumentResponse>(
      `/api/v1/documents/${documentId}/pretranslate`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  // Phase 5 — Enterprise MT/LLM Gateway
  listMtProviders: () => requestJson<MtProvidersResponse>(`/api/v1/mt/providers`),

  probeMtProviderHealth: (providerId: string) =>
    requestJson<MtProvidersResponse["providers"][number]["health"]>(
      `/api/v1/mt/providers/${providerId}/health`,
      { method: "POST" }
    ),

  translateSegmentMt: (
    segmentId: string,
    payload: { provider_id?: string; model_id?: string } = {}
  ) =>
    requestJson<MtTranslateResponse>(`/api/v1/segments/${segmentId}/mt/translate`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  batchTranslateMt: (
    documentId: string,
    payload: {
      segment_ids?: string[];
      provider_id?: string;
      model_id?: string;
      mode?: "suggest" | "apply_drafts";
      overwrite_drafts?: boolean;
      limit?: number;
    } = {}
  ) =>
    requestJson<MtBatchResponse>(`/api/v1/documents/${documentId}/mt/batch`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getProjectMtConfig: (projectId: string) =>
    requestJson<ProjectMtConfigDto>(`/api/v1/projects/${projectId}/mt-config`),

  updateProjectMtConfig: (
    projectId: string,
    payload: { provider_id: string | null; model_id?: string | null; enabled: boolean }
  ) =>
    requestJson<ProjectMtConfigDto>(`/api/v1/projects/${projectId}/mt-config`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),

  findAndReplaceDocument: (
    documentId: string,
    payload: {
      find_text: string;
      replace_text?: string;
      search_in?: "source" | "target";
      match_case?: boolean;
      whole_word?: boolean;
      segment_ids?: string[];
      preview_only?: boolean;
      keep_confirmed?: boolean;
    }
  ) =>
    requestJson<DocumentFindReplaceResponse>(`/api/v1/documents/${documentId}/replace`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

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
      page?: number | null;
      qa?: string;
      origin?: string;
      repetitions_only?: boolean;
      has_comments?: boolean;
      has_tracked_changes?: boolean;
      tracked_change_status?: string;
      offset?: number;
      limit?: number;
    } = {}
  ): Promise<SegmentQueryResponse> => {
    const qs = new URLSearchParams();
    if (params.search) qs.set("search", params.search);
    if (params.status && params.status !== "all") qs.set("status", params.status);
    if (params.story && params.story !== "all") qs.set("story", params.story);
    if (params.page && params.page >= 1) qs.set("page", String(params.page));
    if (params.qa && params.qa !== "all") qs.set("qa", params.qa);
    if (params.origin && params.origin !== "all") qs.set("origin", params.origin);
    if (params.repetitions_only) qs.set("repetitions_only", "true");
    if (params.has_comments) qs.set("has_comments", "true");
    if (params.has_tracked_changes) qs.set("has_tracked_changes", "true");
    if (params.tracked_change_status && params.tracked_change_status !== "all") {
      qs.set("tracked_change_status", params.tracked_change_status);
    }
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
      track_changes?: boolean;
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
    const rawTerms =
      ((raw.term_hits || raw.recognized_terms) as Array<Record<string, unknown>>) || [];
    const rawRevs = (raw.revisions as Array<Record<string, unknown>>) || [];
    return {
      segment_id: String(raw.segment_id || segmentId),
      tm_matches: rawTm.map((m): TmMatchDto => {
        const bandRaw = String(m.match_band || m.match_type || "fuzzy");
        const resolvedTier: TmMatchDto["match_Tier"] =
          bandRaw === "context_101" || bandRaw === "context"
            ? "context_101"
            : bandRaw === "exact_100" || bandRaw === "exact"
              ? "exact_100"
              : bandRaw === "exact_tag_mismatch"
                ? "exact_tag_mismatch"
                : "fuzzy";
        return {
          entry_id: String(m.entry_id || ""),
          tm_id: String(m.tm_id || ""),
          tm_name: m.tm_name ? String(m.tm_name) : undefined,
          is_writable_tm:
            typeof m.is_writable_tm === "boolean" ? m.is_writable_tm : undefined,
          penalty_applied: Number(m.penalty_applied || 0),
          source_text: String(m.source_text || ""),
          target_text: String(m.target_text || ""),
          source_plain: String(m.source_plain || ""),
          target_plain: String(m.target_plain || ""),
          score: Number(m.score || 0),
          match_band: resolvedTier,
          match_Tier: resolvedTier,
          origin: String(m.origin || "human"),
          usage_count: Number(m.usage_count || 1),
          updated_at: String(m.updated_at || ""),
          explanations: ((m.explanations as string[]) || []).map(String),
          diff_tokens: ((m.diff_tokens as Array<Record<string, unknown>>) || []).map(
            (dt): TmDiffToken => ({
              op: (dt.op as TmDiffToken["op"]) || "equal",
              text: String(dt.text || ""),
            })
          ),
        };
      }),
      term_hits: rawTerms.map((h): TermHitDto => {
        const explicitTargets = (h.target_terms as Array<Record<string, unknown>>) || null;
        const fallbackTargets: TermHitDto["target_terms"] = [
          ...(((h.preferred_targets as string[]) || []).map((t) => ({
            term_text: String(t),
            status: "preferred" as const,
            part_of_speech: "",
            note: "",
          }))),
          ...(((h.admitted_targets as string[]) || []).map((t) => ({
            term_text: String(t),
            status: "admitted" as const,
            part_of_speech: "",
            note: "",
          }))),
          ...(((h.forbidden_targets as string[]) || []).map((t) => ({
            term_text: String(t),
            status: "forbidden" as const,
            part_of_speech: "",
            note: "",
          }))),
        ];
        return {
          concept_id: String(h.concept_id || ""),
          termbase_id: h.termbase_id ? String(h.termbase_id) : undefined,
          termbase_name: h.termbase_name ? String(h.termbase_name) : undefined,
          domain: String(h.domain || ""),
          definition: String(h.definition || ""),
          source_term: String(h.source_term || ""),
          matched_text: h.matched_text ? String(h.matched_text) : String(h.source_term || ""),
          spans: Array.isArray(h.spans)
            ? (h.spans as Array<[number, number]>).map(
                (pair) => [Number(pair[0]), Number(pair[1])] as [number, number]
              )
            : [],
          source_status: String(h.source_status || "preferred"),
          target_terms: explicitTargets
            ? explicitTargets.map((tt) => ({
                term_text: String(tt.term_text || ""),
                status:
                  (tt.status as "preferred" | "admitted" | "forbidden") || "preferred",
                part_of_speech: tt.part_of_speech ? String(tt.part_of_speech) : "",
                note: String(tt.note || ""),
              }))
            : fallbackTargets,
        };
      }),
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
      tracked_changes: ((raw.tracked_changes as Array<Record<string, unknown>>) || []).map(
        mapTrackedChangeDto
      ),
    };
  },

  /* Release 2 Increment 2: Reviewer Queue, Tracked Changes, Revisions & Governance */
  getReviewerQueue: async (
    scope = "awaiting_review",
    search = ""
  ): Promise<ReviewerQueueSummaryResponse> => {
    const qs = new URLSearchParams();
    qs.set("scope", scope);
    if (search.trim()) qs.set("search", search.trim());
    const raw = await requestJson<Record<string, unknown>>(
      `/api/v1/reviews/queue?${qs.toString()}`
    );
    const kpis = (raw.kpis || raw.summary || {}) as Record<string, unknown>;
    return {
      summary: {
        assigned_to_me_in_review: Number(
          kpis.assigned_to_me_in_review ?? kpis.assigned_awaiting_review ?? 0
        ),
        awaiting_review_total: Number(
          kpis.awaiting_review_total ?? kpis.in_review_queue ?? 0
        ),
        documents_with_pending_changes: Number(
          kpis.documents_with_pending_changes ?? kpis.pending_tracked_changes ?? 0
        ),
        documents_with_blocking_qa: Number(
          kpis.documents_with_blocking_qa ??
            kpis.documents_with_issues_or_comments ??
            0
        ),
        recently_reviewed: Number(
          kpis.recently_reviewed ?? kpis.approved_documents ?? 0
        ),
      },
      scope: String(raw.scope || scope),
      items: (raw.items as DocumentSummary[]) || [],
    };
  },

  listDocumentTrackedChanges: async (documentId: string, status = "all") => {
    const qs = new URLSearchParams();
    if (status && status !== "all") qs.set("status", status);
    const raw = await requestJson<Record<string, unknown>>(
      `/api/v1/documents/${documentId}/tracked-changes?${qs.toString()}`
    );
    const items = ((raw.items as Array<Record<string, unknown>>) || []).map(
      mapTrackedChangeDto
    );
    return {
      document_id: String(raw.document_id || documentId),
      pending_count: Number(raw.pending_count || 0),
      accepted_count: Number(raw.accepted_count || 0),
      rejected_count: Number(raw.rejected_count || 0),
      items,
    };
  },

  listSegmentTrackedChanges: async (segmentId: string) => {
    const raw = await requestJson<Record<string, unknown>>(
      `/api/v1/segments/${segmentId}/tracked-changes`
    );
    return {
      segment_id: String(raw.segment_id || segmentId),
      current_revision_no: Number(raw.current_revision_no || 0),
      pending_count: Number(raw.pending_count || 0),
      accepted_count: Number(raw.accepted_count || 0),
      rejected_count: Number(raw.rejected_count || 0),
      items: ((raw.items as Array<Record<string, unknown>>) || []).map(
        mapTrackedChangeDto
      ),
    };
  },

  proposeSegmentTrackedChanges: async (
    segmentId: string,
    payload: {
      target_text: string;
      based_on_revision_no: number;
      idempotency_key: string;
      comment?: string;
    }
  ) => {
    const raw = await requestJson<Record<string, unknown>>(
      `/api/v1/segments/${segmentId}/tracked-changes`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
    return {
      segment: mapSegmentDto(raw.segment as Record<string, unknown>),
      tracked_changes: ((raw.tracked_changes as Array<Record<string, unknown>>) || []).map(
        mapTrackedChangeDto
      ),
      pending_count: Number(raw.pending_count || 0),
      idempotent_replay: Boolean(raw.idempotent_replay),
    };
  },

  decideTrackedChange: async (
    changeId: string,
    payload: {
      decision: "accept" | "reject";
      note?: string;
      based_on_revision_no?: number | null;
    }
  ) => {
    const raw = await requestJson<Record<string, unknown>>(
      `/api/v1/tracked-changes/${changeId}/decision`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
    return {
      segment: mapSegmentDto(raw.segment as Record<string, unknown>),
      change: mapTrackedChangeDto(raw.change as Record<string, unknown>),
      pending_count: Number(raw.pending_count || 0),
      tm_updated: Boolean(raw.tm_updated),
    };
  },

  decideAllSegmentTrackedChanges: async (
    segmentId: string,
    payload: {
      decision: "accept" | "reject";
      note?: string;
      based_on_revision_no?: number | null;
    }
  ) => {
    const raw = await requestJson<Record<string, unknown>>(
      `/api/v1/segments/${segmentId}/tracked-changes/decision-all`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
    return {
      segment: mapSegmentDto(raw.segment as Record<string, unknown>),
      decided_count: Number(raw.decided_count || 0),
      decision: String(raw.decision || payload.decision),
      pending_count: Number(raw.pending_count || 0),
      tm_updated: Boolean(raw.tm_updated),
    };
  },

  listSegmentRevisions: (segmentId: string) =>
    requestJson<{
      segment_id: string;
      current_revision_no: number;
      items: SegmentRevisionDto[];
    }>(`/api/v1/segments/${segmentId}/revisions`),

  compareSegmentRevisions: async (
    segmentId: string,
    fromRev: number,
    toRev: number
  ): Promise<SegmentRevisionCompareDto> => {
    const raw = await requestJson<Record<string, unknown>>(
      `/api/v1/segments/${segmentId}/revisions/compare?from_rev=${fromRev}&to_rev=${toRev}`
    );
    const rawSpans = ((raw.spans || raw.diff_hunks) as Array<Record<string, unknown>>) || [];
    return {
      segment_id: String(raw.segment_id || segmentId),
      ordinal: Number(raw.ordinal || 0),
      source_text: String(raw.source_text || ""),
      source_plain: String(raw.source_plain || ""),
      from_revision: raw.from_revision as SegmentRevisionDto,
      to_revision: raw.to_revision as SegmentRevisionDto,
      identical: Boolean(raw.identical),
      diff_hunks: rawSpans.map(mapRevisionDiffHunk),
    };
  },

  restoreSegmentRevision: async (
    segmentId: string,
    revisionNo: number,
    payload: {
      based_on_revision_no: number;
      reason?: string;
      status?: string;
    }
  ) => {
    const raw = await requestJson<Record<string, unknown>>(
      `/api/v1/segments/${segmentId}/revisions/${revisionNo}/restore`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
    const seg = mapSegmentDto(raw.segment as Record<string, unknown>);
    return {
      segment: seg,
      restored_from_revision_no: Number(raw.restored_from_revision_no || revisionNo),
      new_revision_no: Number(raw.new_revision_no || seg.current_revision_no || 0),
      tm_updated: Boolean(raw.tm_updated),
    };
  },

  listDocumentRevisions: (documentId: string, limit = 100) =>
    requestJson<{
      document_id: string;
      total_revisions: number;
      items: DocumentRevisionTimelineItem[];
      review_decisions: DocumentReviewDecisionDto[];
    }>(`/api/v1/documents/${documentId}/revisions?limit=${limit}`),

  compareDocumentRevisions: async (
    documentId: string,
    beforeTimestamp = "",
    afterTimestamp?: string
  ): Promise<DocumentRevisionCompareDto> => {
    const qs = new URLSearchParams();
    if (beforeTimestamp) qs.set("before", beforeTimestamp);
    if (afterTimestamp) qs.set("after", afterTimestamp);
    const qsStr = qs.toString();
    const raw = await requestJson<Record<string, unknown>>(
      `/api/v1/documents/${documentId}/revisions/compare${qsStr ? `?${qsStr}` : ""}`
    );
    const rawItems = (raw.items as Array<Record<string, unknown>>) || [];
    return {
      document_id: String(raw.document_id || documentId),
      before_timestamp: String(raw.before_timestamp || beforeTimestamp),
      after_timestamp: String(raw.after_timestamp || afterTimestamp || ""),
      changed_segments_count: Number(raw.changed_segments_count || rawItems.length),
      items: rawItems.map((it) => ({
        segment_id: String(it.segment_id || ""),
        ordinal: Number(it.ordinal || 0),
        source_plain: String(it.source_plain || ""),
        before_revision_no: Number(it.before_revision_no ?? it.from_revision_no ?? 0),
        after_revision_no: Number(it.after_revision_no ?? it.to_revision_no ?? 0),
        before_text: String(it.before_text ?? ""),
        after_text: String(it.after_text ?? ""),
        before_status: String(it.before_status ?? ""),
        after_status: String(it.after_status ?? ""),
        after_author_name: String(it.after_author_name ?? it.to_author_name ?? "System"),
        diff_hunks: (((it.spans || it.diff_hunks) as Array<Record<string, unknown>>) || []).map(
          mapRevisionDiffHunk
        ),
      })),
    };
  },

  listDocumentReviewDecisions: (documentId: string) =>
    requestJson<{ document_id: string; items: DocumentReviewDecisionDto[] }>(
      `/api/v1/documents/${documentId}/review-decisions`
    ),

  submitDocumentReviewDecision: async (
    documentId: string,
    payload: {
      decision: "approved" | "rejected" | "changes_requested" | "returned_for_revision";
      reason?: string;
      mark_confirmed_as_reviewed?: boolean;
    }
  ) => {
    const raw = await requestJson<Record<string, unknown>>(
      `/api/v1/documents/${documentId}/review-decision`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
    const dec = (raw.decision_record || raw.decision || {}) as DocumentReviewDecisionDto;
    return {
      document: raw.document as DocumentSummary,
      decision_record: dec,
    };
  },

  listDocumentComments: async (documentId: string, status = "all") => {
    const qs = new URLSearchParams();
    if (status === "open" || status === "unresolved") qs.set("unresolved_only", "true");
    const qsStr = qs.toString();
    const raw = await requestJson<Record<string, unknown>>(
      `/api/v1/documents/${documentId}/comments${qsStr ? `?${qsStr}` : ""}`
    );
    const items = (
      Array.isArray(raw.threads)
        ? raw.threads
        : Array.isArray(raw.items)
          ? raw.items
          : []
    ) as SegmentCommentItem[];
    return {
      document_id: String(raw.document_id ?? documentId),
      unresolved_count: Number(raw.unresolved_count ?? raw.open_count ?? 0),
      total_count: Number(raw.total_count ?? items.length),
      items,
    };
  },

  listSegmentComments: async (segmentId: string) => {
    const raw = await requestJson<Record<string, unknown>>(
      `/api/v1/segments/${segmentId}/comments`
    );
    const items = (
      Array.isArray(raw.threads)
        ? raw.threads
        : Array.isArray(raw.items)
          ? raw.items
          : []
    ) as SegmentCommentItem[];
    return {
      items,
      flat_count: Number(
        raw.flat_count ?? (Array.isArray(raw.items) ? raw.items.length : items.length)
      ),
    };
  },

  addSegmentComment: (
    segmentId: string,
    comment_kind: SegmentCommentItem["comment_kind"],
    body: string,
    options?: {
      parent_comment_id?: string | null;
      mentioned_user_ids?: string[];
    }
  ) =>
    requestJson<
      SegmentCommentItem & {
        segment_status: string;
        current_revision_no: number;
      }
    >(`/api/v1/segments/${segmentId}/comments`, {
      method: "POST",
      body: JSON.stringify({
        comment_kind,
        body,
        parent_comment_id: options?.parent_comment_id ?? null,
        mentioned_user_ids: options?.mentioned_user_ids ?? [],
      }),
    }),

  resolveSegmentComment: (
    commentId: string,
    resolved: boolean,
    reopen_reason = ""
  ) =>
    requestJson<SegmentCommentItem>(`/api/v1/comments/${commentId}`, {
      method: "PATCH",
      body: JSON.stringify({ resolved, reopen_reason }),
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
    searchIn: "source" | "target" | "both" = "source"
  ) =>
    requestJson<{
      items: Array<{
        entry_id: string;
        tm_id?: string;
        tm_name?: string;
        source_plain: string;
        target_plain: string;
        source_locale: string;
        target_locale: string;
        matched_side?: string;
        status: string;
        updated_at: string;
      }>;
    }>(
      `/api/v1/tms/${tmId}/concordance?q=${encodeURIComponent(query)}&side=${searchIn}`
    ),

  searchProjectConcordance: (
    projectId: string,
    query: string,
    searchIn: "source" | "target" | "both" = "both"
  ) =>
    requestJson<{
      items: Array<{
        entry_id: string;
        tm_id?: string;
        tm_name?: string;
        source_plain: string;
        target_plain: string;
        source_locale: string;
        target_locale: string;
        matched_side?: string;
        status: string;
        updated_at: string;
      }>;
    }>(
      `/api/v1/projects/${projectId}/concordance?q=${encodeURIComponent(query)}&side=${searchIn}`
    ),

  importTmx: async (
    tmId: string,
    file: File,
    conflictPolicy = "keep_existing"
  ) => {
    const policyMap: Record<string, string> = {
      keep_newest: "overwrite_with_imported",
      overwrite: "overwrite_with_imported",
      skip: "keep_existing",
      keep_both: "keep_both_unapproved",
    };
    const normalizedPolicy = policyMap[conflictPolicy] || conflictPolicy;
    const fd = new FormData();
    fd.append("file", file);
    fd.append("conflict_policy", normalizedPolicy);
    const raw = await requestJson<Record<string, unknown>>(
      `/api/v1/tms/${tmId}/import-tmx`,
      { method: "POST", body: fd }
    );
    return {
      entries_imported: Number(raw.inserted ?? raw.entries_imported ?? 0),
      entries_updated: Number(raw.updated ?? raw.entries_updated ?? 0),
      duplicates_skipped: Number(
        raw.exact_duplicates_skipped ?? raw.duplicates_skipped ?? 0
      ),
      conflicts_detected: Number(raw.conflicts_detected ?? 0),
    };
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

  /* Phase 23 — scheduled reporting, subscription governance & automated distribution.
   *
   * There is deliberately no "send now" call that generates a report in the request: `runReportSubscription`
   * *queues* a window for the reporting tick, and the UI reports the queued execution id. A control that
   * claimed to have produced and delivered a report synchronously would be lying about both. */
  getReportSubscriptionCatalogue: () =>
    requestJson<ReportSubscriptionCatalogueResponse>("/api/v1/reports/subscriptions/catalogue"),

  getReportSubscriptionHealth: () =>
    requestJson<ReportSubscriptionHealthResponse>("/api/v1/reports/subscriptions/health"),

  listReportSubscriptions: (query: {
    status?: string;
    report_kind?: string;
    project_id?: string;
    offset?: number;
    limit?: number;
  } = {}) => {
    const params = new URLSearchParams();
    if (query.status) params.set("status", query.status);
    if (query.report_kind) params.set("report_kind", query.report_kind);
    if (query.project_id) params.set("project_id", query.project_id);
    if (typeof query.offset === "number") params.set("offset", String(query.offset));
    if (typeof query.limit === "number") params.set("limit", String(query.limit));
    const suffix = params.toString() ? `?${params.toString()}` : "";
    return requestJson<ReportSubscriptionListResponse>(`/api/v1/reports/subscriptions${suffix}`);
  },

  getReportSubscription: (subscriptionId: string) =>
    requestJson<ReportSubscriptionDto>(
      `/api/v1/reports/subscriptions/${encodeURIComponent(subscriptionId)}`,
    ),

  createReportSubscription: (body: ReportSubscriptionDefinitionPayload & { reason: string }) =>
    requestJson<ReportSubscriptionDto>("/api/v1/reports/subscriptions", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  updateReportSubscription: (
    subscriptionId: string,
    body: {
      reason: string;
      expected_version?: number;
      changes: ReportSubscriptionDefinitionPayload;
    },
  ) =>
    requestJson<ReportSubscriptionDto>(
      `/api/v1/reports/subscriptions/${encodeURIComponent(subscriptionId)}`,
      { method: "PATCH", body: JSON.stringify(body) },
    ),

  pauseReportSubscription: (subscriptionId: string, reason: string) =>
    requestJson<ReportSubscriptionDto>(
      `/api/v1/reports/subscriptions/${encodeURIComponent(subscriptionId)}/pause`,
      { method: "POST", body: JSON.stringify({ reason }) },
    ),

  resumeReportSubscription: (subscriptionId: string, reason: string) =>
    requestJson<ReportSubscriptionDto>(
      `/api/v1/reports/subscriptions/${encodeURIComponent(subscriptionId)}/resume`,
      { method: "POST", body: JSON.stringify({ reason }) },
    ),

  revokeReportSubscription: (subscriptionId: string, reason: string) =>
    requestJson<ReportSubscriptionDto>(
      `/api/v1/reports/subscriptions/${encodeURIComponent(subscriptionId)}/revoke`,
      { method: "POST", body: JSON.stringify({ reason }) },
    ),

  previewReportSubscription: (subscriptionId: string) =>
    requestJson<ReportSubscriptionPreviewResponse>(
      `/api/v1/reports/subscriptions/${encodeURIComponent(subscriptionId)}/preview`,
      { method: "POST", body: JSON.stringify({}) },
    ),

  previewReportSubscriptionDraft: (draft: ReportSubscriptionDefinitionPayload) =>
    requestJson<ReportSubscriptionPreviewResponse>("/api/v1/reports/subscriptions/preview", {
      method: "POST",
      body: JSON.stringify({ draft }),
    }),

  runReportSubscription: (subscriptionId: string, reason: string) =>
    requestJson<{
      execution_id: string;
      subscription_id: string;
      report_window_key: string;
      trigger: string;
      status: string;
      reused_execution: boolean;
      note: string;
    }>(`/api/v1/reports/subscriptions/${encodeURIComponent(subscriptionId)}/run`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),

  listReportSubscriptionExecutions: (
    subscriptionId: string,
    query: { offset?: number; limit?: number } = {},
  ) => {
    const params = new URLSearchParams();
    if (typeof query.offset === "number") params.set("offset", String(query.offset));
    if (typeof query.limit === "number") params.set("limit", String(query.limit));
    const suffix = params.toString() ? `?${params.toString()}` : "";
    return requestJson<{
      items: ReportSubscriptionExecutionDto[];
      total: number;
      offset: number;
      limit: number;
    }>(`/api/v1/reports/subscriptions/${encodeURIComponent(subscriptionId)}/executions${suffix}`);
  },

  listReportSubscriptionEvents: (
    subscriptionId: string,
    query: { offset?: number; limit?: number } = {},
  ) => {
    const params = new URLSearchParams();
    if (typeof query.offset === "number") params.set("offset", String(query.offset));
    if (typeof query.limit === "number") params.set("limit", String(query.limit));
    const suffix = params.toString() ? `?${params.toString()}` : "";
    return requestJson<ReportSubscriptionEventListResponse>(
      `/api/v1/reports/subscriptions/${encodeURIComponent(subscriptionId)}/events${suffix}`,
    );
  },

  /* Phase 22 — enterprise reporting & business intelligence */
  getReportingCatalogue: () => requestJson<ReportingCatalogueResponse>("/api/v1/reports/catalogue"),

  getExecutiveReport: (query: ReportQueryParams = {}) =>
    requestJson<ReportPayload>(`/api/v1/reports/executive${reportQueryString(query)}`),

  getProjectReport: (query: ReportQueryParams = {}) =>
    requestJson<ReportPayload>(`/api/v1/reports/project${reportQueryString(query)}`),

  getQualityReport: (query: ReportQueryParams = {}) =>
    requestJson<ReportPayload>(`/api/v1/reports/quality${reportQueryString(query)}`),

  getClientDeliveryReport: (query: ReportQueryParams = {}) =>
    requestJson<ReportPayload>(`/api/v1/reports/client-delivery${reportQueryString(query)}`),

  getReportDrillDown: (
    section: string,
    kind: string,
    query: ReportQueryParams & { offset?: number; limit?: number } = {}
  ) => {
    const params = reportQueryString({ ...query, kind } as ReportQueryParams & { kind: string });
    return requestJson<ReportDrillDownResponse>(
      `/api/v1/reports/drill-down/${encodeURIComponent(section)}${params}`
    );
  },

  createReportSnapshot: (body: {
    report_kind: string;
    title?: string;
    note?: string;
    window_preset?: string | null;
    start_date?: string | null;
    end_date?: string | null;
    timezone?: string | null;
    project_id?: string | null;
    sections?: string[];
    bucket?: string;
  }) =>
    requestJson<ReportSnapshotDto>("/api/v1/reports/snapshots", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  listReportSnapshots: (query: { kind?: string; project_id?: string; limit?: number } = {}) => {
    const params = new URLSearchParams();
    if (query.kind) params.set("report_kind", query.kind);
    if (query.project_id) params.set("project_id", query.project_id);
    if (query.limit) params.set("limit", String(query.limit));
    const suffix = params.toString() ? `?${params.toString()}` : "";
    return requestJson<ReportSnapshotListResponse>(`/api/v1/reports/snapshots${suffix}`);
  },

  getReportSnapshot: (snapshotId: string) =>
    requestJson<ReportSnapshotDto>(`/api/v1/reports/snapshots/${encodeURIComponent(snapshotId)}`),

  revokeReportSnapshot: (snapshotId: string, reason: string) =>
    requestJson<ReportSnapshotDto>(
      `/api/v1/reports/snapshots/${encodeURIComponent(snapshotId)}/revoke`,
      { method: "POST", body: JSON.stringify({ reason }) }
    ),

  downloadReportExport: (
    kind: string,
    format: "csv" | "pdf",
    query: ReportQueryParams = {},
    snapshotId?: string
  ) => {
    const path = snapshotId
      ? `/api/v1/reports/snapshots/${encodeURIComponent(snapshotId)}/export?format=${format}`
      : `/api/v1/reports/export${reportQueryString({ ...query, kind } as ReportQueryParams & { kind: string }, format)}`;
    return downloadAuthenticatedFile(path, {
      fallbackFilename: `${kind}_report.${format}`,
      expectedExtension: `.${format}`,
    });
  },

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

  adminRevokeUserSessions: (userId: string, reason = "") =>
    requestJson<{
      status: string;
      user_id: string;
      revoked_count: number;
      revoked_reason: string;
    }>(`/api/v1/admin/users/${encodeURIComponent(userId)}/revoke-sessions`, {
      method: "POST",
      body: JSON.stringify(reason ? { reason } : {}),
    }),

  adminGetMfaPolicy: () =>
    requestJson<OrgMfaPolicyResponse>("/api/v1/admin/mfa-policy"),

  adminUpdateMfaPolicy: (requireMfaRoles: string[], stepUpToken: string) =>
    requestJson<OrgMfaPolicyResponse>("/api/v1/admin/mfa-policy", {
      method: "PUT",
      body: JSON.stringify({
        require_mfa_roles: requireMfaRoles,
        step_up_token: stepUpToken,
      }),
      skipAuthExpiredEvent: true,
    }),

  adminResetUserMfa: (userId: string, reason: string, stepUpToken: string) =>
    requestJson<AdminResetMfaResponse>(
      `/api/v1/admin/users/${encodeURIComponent(userId)}/reset-mfa`,
      {
        method: "POST",
        body: JSON.stringify({
          reason,
          step_up_token: stepUpToken,
        }),
        skipAuthExpiredEvent: true,
      }
    ),

  adminListSecurityAudit: (params?: {
    eventType?: string;
    outcome?: string;
    userId?: string;
    limit?: number;
    offset?: number;
  }) => {
    const qs = new URLSearchParams();
    if (params?.eventType) qs.set("event_type", params.eventType);
    if (params?.outcome) qs.set("outcome", params.outcome);
    if (params?.userId) qs.set("user_id", params.userId);
    if (params?.limit) qs.set("limit", String(params.limit));
    if (params?.offset) qs.set("offset", String(params.offset));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return requestJson<SecurityAuditListResponse>(
      `/api/v1/admin/security-audit${suffix}`
    );
  },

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

  /* Release 2 Increment 3: Delivery Management, Client Handover & Document Lifecycle */
  listDeliveryPackages: (params?: {
    project_id?: string;
    client?: string;
    source_locale?: string;
    target_locale?: string;
    status?: string;
    search?: string;
    date_from?: string;
    date_to?: string;
  }) => {
    const qs = new URLSearchParams();
    if (params?.project_id) qs.set("project_id", params.project_id);
    if (params?.client) qs.set("client", params.client);
    if (params?.source_locale) qs.set("source_locale", params.source_locale);
    if (params?.target_locale) qs.set("target_locale", params.target_locale);
    if (params?.status && params.status !== "all") qs.set("status", params.status);
    if (params?.search) qs.set("search", params.search);
    if (params?.date_from) qs.set("date_from", params.date_from);
    if (params?.date_to) qs.set("date_to", params.date_to);
    const suffix = qs.toString();
    return requestJson<{ total: number; items: DeliveryPackageDto[] }>(
      `/api/v1/delivery-packages${suffix ? `?${suffix}` : ""}`
    );
  },

  createDeliveryPackage: (
    projectId: string,
    payload: {
      document_ids: string[];
      title?: string;
      recipient_user_id?: string | null;
      recipient_name?: string;
      recipient_email?: string;
      recipient_organisation?: string;
      delivery_notes?: string;
      internal_notes?: string;
      include_xliff?: boolean;
      supersedes_package_id?: string | null;
      revision_reason?: string;
      auto_mark_ready?: boolean;
    }
  ) =>
    requestJson<DeliveryPackageDto>(`/api/v1/projects/${projectId}/delivery-packages`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getDeliveryPackage: (packageId: string) =>
    requestJson<DeliveryPackageDto>(`/api/v1/delivery-packages/${packageId}`),

  updateDeliveryPackage: (
    packageId: string,
    payload: {
      title?: string;
      recipient_user_id?: string | null;
      recipient_name?: string;
      recipient_email?: string;
      recipient_organisation?: string;
      delivery_notes?: string;
      internal_notes?: string;
    }
  ) =>
    requestJson<DeliveryPackageDto>(`/api/v1/delivery-packages/${packageId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  attachDeliverySupportingFile: (packageId: string, file: File) => {
    const formData = new FormData();
    formData.append("file", file);
    return requestJson<DeliveryPackageDto>(
      `/api/v1/delivery-packages/${packageId}/supporting-files`,
      {
        method: "POST",
        body: formData,
      }
    );
  },

  transitionDeliveryPackage: (
    packageId: string,
    targetStatus: "ready" | "delivered",
    note = ""
  ) =>
    requestJson<DeliveryPackageDto>(`/api/v1/delivery-packages/${packageId}/transition`, {
      method: "POST",
      body: JSON.stringify({ target_status: targetStatus, note }),
    }),

  acknowledgeDeliveryPackage: (
    packageId: string,
    payload: { acknowledged_by_name?: string; acknowledgement_note?: string }
  ) =>
    requestJson<DeliveryPackageDto>(`/api/v1/delivery-packages/${packageId}/acknowledge`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  downloadDeliveryPackageZip: (packageId: string, fallbackFilename?: string) =>
    downloadAuthenticatedFile(`/api/v1/delivery-packages/${packageId}/download`, {
      fallbackFilename: fallbackFilename || `${packageId.slice(0, 8)}_delivery.zip`,
      expectedExtension: ".zip",
    }),

  downloadDeliveryManifest: (packageId: string, deliveryRef?: string) =>
    downloadAuthenticatedFile(`/api/v1/delivery-packages/${packageId}/manifest`, {
      fallbackFilename: `${deliveryRef || packageId.slice(0, 8)}_manifest.json`,
      expectedExtension: ".json",
    }),

  /**
   * Phase 16 — detached, byte-stable signed attestation for independent verification.
   *
   * The same bytes the package embeds: the server never re-signs per request.
   */
  downloadDeliveryAttestation: (packageId: string, deliveryRef?: string) =>
    downloadAuthenticatedFile(`/api/v1/handover/deliveries/${packageId}/attestation`, {
      fallbackFilename: `${deliveryRef || packageId.slice(0, 8)}_attestation.json`,
      expectedExtension: ".json",
    }),

  /** Phase 16 — trusted public key material (public halves only) for the pinned-key workflow. */
  downloadDeliveryAttestationPublicKey: (packageId: string, deliveryRef?: string) =>
    downloadAuthenticatedFile(
      `/api/v1/handover/deliveries/${packageId}/attestation/public-key`,
      {
        fallbackFilename: `${deliveryRef || packageId.slice(0, 8)}_trusted_keys.json`,
        expectedExtension: ".json",
      }
    ),

  /** Phase 16 — signature state and binding metadata (never key material). */
  getClientHandoverDeliveryAttestationInfo: (packageId: string) =>
    requestJson<DeliveryAttestationPublicKeyResponse>(
      `/api/v1/handover/deliveries/${packageId}/attestation/public-key`
    ),

  getProjectClientAccess: (projectId: string) =>
    requestJson<ProjectClientAccessResponse>(`/api/v1/projects/${projectId}/client-access`),

  updateProjectClientAccess: (
    projectId: string,
    grants: Array<{ user_id: string; can_acknowledge: boolean }>
  ) =>
    requestJson<ProjectClientAccessResponse>(`/api/v1/projects/${projectId}/client-access`, {
      method: "PUT",
      body: JSON.stringify({ grants }),
    }),

  listClientHandoverDeliveries: (params?: {
    project_id?: string;
    status?: string;
    search?: string;
  }) => {
    const qs = new URLSearchParams();
    if (params?.project_id) qs.set("project_id", params.project_id);
    if (params?.status && params.status !== "all") qs.set("status", params.status);
    if (params?.search) qs.set("search", params.search);
    const suffix = qs.toString();
    return requestJson<ClientHandoverListResponse>(
      `/api/v1/handover/deliveries${suffix ? `?${suffix}` : ""}`
    );
  },

  getClientHandoverDelivery: (packageId: string) =>
    requestJson<ClientHandoverPackageDto>(`/api/v1/handover/deliveries/${packageId}`),

  /**
   * The client-visible delivery report. It lives under the handover prefix because that is the only prefix
   * the client portal boundary permits — the `/api/v1/reports/*` surface is refused to a client account,
   * and the backend re-checks the same rule regardless of which URL is used.
   */
  getClientHandoverReport: (query: ReportQueryParams = {}) =>
    requestJson<ReportPayload>(
      `/api/v1/handover/reports/client-delivery${reportQueryString(query)}`
    ),

  downloadClientHandoverReport: (format: "csv" | "pdf", query: ReportQueryParams = {}) =>
    downloadAuthenticatedFile(
      `/api/v1/handover/reports/client-delivery/export${reportQueryString(query, format)}`,
      {
        fallbackFilename: `delivery_report.${format}`,
        expectedExtension: `.${format}`,
      }
    ),

  /** Read-only, sanitized verification evidence for one authorized delivery package. */
  getClientHandoverDeliveryEvidence: (packageId: string) =>
    requestJson<DeliveryEvidenceResponse>(`/api/v1/handover/deliveries/${packageId}/evidence`),

  clientAcknowledgeDelivery: (
    packageId: string,
    payload: { acknowledged_by_name?: string; acknowledgement_note?: string }
  ) =>
    requestJson<ClientHandoverPackageDto>(
      `/api/v1/handover/deliveries/${packageId}/acknowledge`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  getDocumentLifecycle: (documentId: string) =>
    requestJson<DocumentLifecycleResponse>(`/api/v1/documents/${documentId}/lifecycle`),

  reopenDocumentRevision: (documentId: string, reason: string) =>
    requestJson<DocumentLifecycleResponse>(`/api/v1/documents/${documentId}/reopen-revision`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),

  getDeliveryOperationsReport: (params?: {
    client?: string;
    project_id?: string;
    source_locale?: string;
    target_locale?: string;
    status?: string;
    date_from?: string;
    date_to?: string;
    search?: string;
  }) => {
    const qs = new URLSearchParams();
    if (params?.client) qs.set("client", params.client);
    if (params?.project_id) qs.set("project_id", params.project_id);
    if (params?.source_locale) qs.set("source_locale", params.source_locale);
    if (params?.target_locale) qs.set("target_locale", params.target_locale);
    if (params?.status && params.status !== "all") qs.set("status", params.status);
    if (params?.date_from) qs.set("date_from", params.date_from);
    if (params?.date_to) qs.set("date_to", params.date_to);
    if (params?.search) qs.set("search", params.search);
    const suffix = qs.toString();
    return requestJson<DeliveryOperationsReportResponse>(
      `/api/v1/reports/deliveries${suffix ? `?${suffix}` : ""}`
    );
  },

  /* ── Phase 17: Enterprise Workflow Orchestration ─────────────────────────── */

  listWorkflowTemplates: (params?: {
    include_archived?: boolean;
    page?: number;
    page_size?: number;
  }) => {
    const qs = new URLSearchParams();
    if (params?.include_archived) qs.set("include_archived", "true");
    qs.set("page", String(params?.page ?? 1));
    qs.set("page_size", String(params?.page_size ?? 50));
    return requestJson<WorkflowTemplateListResponse>(
      `/api/v1/workflows/templates?${qs.toString()}`
    );
  },

  getWorkflowTemplate: (templateId: string) =>
    requestJson<WorkflowTemplateDetailResponse>(
      `/api/v1/workflows/templates/${encodeURIComponent(templateId)}`
    ),

  createWorkflowTemplate: (payload: {
    template_key: string;
    name: string;
    description?: string;
    is_default?: boolean;
    stages?: WorkflowStageInput[];
    use_starter_template?: boolean;
    change_note?: string;
    publish?: boolean;
  }) =>
    requestJson<{ template: WorkflowTemplateSummary; version: WorkflowTemplateVersionSummary }>(
      "/api/v1/workflows/templates",
      { method: "POST", body: JSON.stringify(payload) }
    ),

  updateWorkflowTemplate: (
    templateId: string,
    payload: { name?: string; description?: string; is_default?: boolean }
  ) =>
    requestJson<WorkflowTemplateSummary>(
      `/api/v1/workflows/templates/${encodeURIComponent(templateId)}`,
      { method: "PATCH", body: JSON.stringify(payload) }
    ),

  setWorkflowTemplateState: (
    templateId: string,
    payload: { archived: boolean; reason?: string }
  ) =>
    requestJson<WorkflowTemplateSummary>(
      `/api/v1/workflows/templates/${encodeURIComponent(templateId)}/state`,
      { method: "POST", body: JSON.stringify(payload) }
    ),

  duplicateWorkflowTemplate: (
    templateId: string,
    payload: { template_key: string; name: string }
  ) =>
    requestJson<{ template: WorkflowTemplateSummary; version: WorkflowTemplateVersionSummary }>(
      `/api/v1/workflows/templates/${encodeURIComponent(templateId)}/duplicate`,
      { method: "POST", body: JSON.stringify(payload) }
    ),

  createWorkflowVersion: (
    templateId: string,
    payload: {
      stages?: WorkflowStageInput[];
      change_note?: string;
      clone_from_version_id?: string;
      publish?: boolean;
    }
  ) =>
    requestJson<{ template: WorkflowTemplateSummary; version: WorkflowTemplateVersionSummary }>(
      `/api/v1/workflows/templates/${encodeURIComponent(templateId)}/versions`,
      { method: "POST", body: JSON.stringify(payload) }
    ),

  getWorkflowVersion: (versionId: string) =>
    requestJson<WorkflowTemplateVersionSummary>(
      `/api/v1/workflows/versions/${encodeURIComponent(versionId)}`
    ),

  updateWorkflowVersion: (
    versionId: string,
    payload: { stages?: WorkflowStageInput[]; change_note?: string }
  ) =>
    requestJson<WorkflowTemplateVersionSummary>(
      `/api/v1/workflows/versions/${encodeURIComponent(versionId)}`,
      { method: "PATCH", body: JSON.stringify(payload) }
    ),

  publishWorkflowVersion: (versionId: string, changeNote = "") =>
    requestJson<WorkflowTemplateVersionSummary>(
      `/api/v1/workflows/versions/${encodeURIComponent(versionId)}/publish`,
      { method: "POST", body: JSON.stringify({ change_note: changeNote }) }
    ),

  listWorkflowSlaPolicies: (includeInactive = false) =>
    requestJson<{ items: WorkflowSlaPolicyDto[] }>(
      `/api/v1/workflows/sla-policies?include_inactive=${includeInactive ? "true" : "false"}`
    ),

  createWorkflowSlaPolicy: (payload: {
    policy_key: string;
    name: string;
    target_minutes: number;
    warning_threshold_pct?: number;
    description?: string;
  }) =>
    requestJson<WorkflowSlaPolicyDto>("/api/v1/workflows/sla-policies", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateWorkflowSlaPolicy: (
    policyId: string,
    payload: {
      name?: string;
      target_minutes?: number;
      warning_threshold_pct?: number;
      description?: string;
      is_active?: boolean;
    }
  ) =>
    requestJson<WorkflowSlaPolicyDto>(
      `/api/v1/workflows/sla-policies/${encodeURIComponent(policyId)}`,
      { method: "PATCH", body: JSON.stringify(payload) }
    ),

  listWorkflowEligibleAssignees: (roles?: string[]) => {
    const qs = roles && roles.length ? `?roles=${encodeURIComponent(roles.join(","))}` : "";
    return requestJson<{ items: WorkflowEligibleAssignee[] }>(
      `/api/v1/workflows/eligible-assignees${qs}`
    );
  },

  getMyWorkflowTasks: (params?: { include_completed?: boolean; page_size?: number }) => {
    const qs = new URLSearchParams();
    if (params?.include_completed) qs.set("include_completed", "true");
    qs.set("page_size", String(params?.page_size ?? 50));
    return requestJson<WorkflowMyTasksResponse>(`/api/v1/workflows/my-tasks?${qs.toString()}`);
  },

  getWorkflowDashboard: (params?: {
    scope?: string;
    project_id?: string;
    stage_key?: string;
    assignee_id?: string;
    template_id?: string;
    page?: number;
    page_size?: number;
  }) => {
    const qs = new URLSearchParams();
    qs.set("scope", params?.scope || "all");
    if (params?.project_id) qs.set("project_id", params.project_id);
    if (params?.stage_key) qs.set("stage_key", params.stage_key);
    if (params?.assignee_id) qs.set("assignee_id", params.assignee_id);
    if (params?.template_id) qs.set("template_id", params.template_id);
    qs.set("page", String(params?.page ?? 1));
    qs.set("page_size", String(params?.page_size ?? 25));
    return requestJson<WorkflowDashboardResponse>(
      `/api/v1/workflows/dashboard?${qs.toString()}`
    );
  },

  getProjectWorkflow: (projectId: string) =>
    requestJson<WorkflowProjectResponse>(
      `/api/v1/workflows/projects/${encodeURIComponent(projectId)}`
    ),

  configureProjectWorkflow: (
    projectId: string,
    payload: { template_version_id: string; start?: boolean; reason?: string }
  ) =>
    requestJson<WorkflowInstanceDto>(
      `/api/v1/workflows/projects/${encodeURIComponent(projectId)}/configure`,
      { method: "POST", body: JSON.stringify(payload) }
    ),

  getWorkflowInstance: (instanceId: string) =>
    requestJson<WorkflowInstanceDto>(
      `/api/v1/workflows/instances/${encodeURIComponent(instanceId)}`
    ),

  getWorkflowInstanceHistory: (instanceId: string, page = 1, pageSize = 100) =>
    requestJson<WorkflowHistoryResponse>(
      `/api/v1/workflows/instances/${encodeURIComponent(instanceId)}/history` +
        `?page=${page}&page_size=${pageSize}`
    ),

  transitionWorkflowInstance: (
    instanceId: string,
    payload: {
      action: WorkflowTransitionAction;
      expected_revision: number;
      reason?: string;
      target_stage_key?: string;
      override_separation_of_duties?: boolean;
      override_reason?: string;
      due_at?: string;
    }
  ) =>
    requestJson<WorkflowInstanceDto>(
      `/api/v1/workflows/instances/${encodeURIComponent(instanceId)}/transition`,
      { method: "POST", body: JSON.stringify(payload) }
    ),

  assignWorkflowStage: (
    instanceId: string,
    payload: {
      assignee_id: string | null;
      stage_key?: string;
      reason?: string;
      /** Required: assignment is revision-guarded like any other workflow mutation. */
      expected_revision: number;
      override_separation_of_duties?: boolean;
    }
  ) =>
    requestJson<WorkflowInstanceDto>(
      `/api/v1/workflows/instances/${encodeURIComponent(instanceId)}/assignment`,
      { method: "POST", body: JSON.stringify(payload) }
    ),

  /* ── Phase 18: business calendars, SLA evaluation, escalation governance ── */

  listBusinessCalendars: (params?: {
    include_archived?: boolean;
    page?: number;
    page_size?: number;
  }) => {
    const qs = new URLSearchParams();
    if (params?.include_archived) qs.set("include_archived", "true");
    qs.set("page", String(params?.page ?? 1));
    qs.set("page_size", String(params?.page_size ?? 50));
    return requestJson<BusinessCalendarListResponse>(
      `/api/v1/sla/calendars?${qs.toString()}`
    );
  },

  getBusinessCalendar: (calendarId: string) =>
    requestJson<BusinessCalendarDto>(`/api/v1/sla/calendars/${encodeURIComponent(calendarId)}`),

  getReferenceCalendar: () =>
    requestJson<BusinessCalendarReferenceResponse>("/api/v1/sla/calendars/reference"),

  createBusinessCalendar: (payload: {
    calendar_key: string;
    name: string;
    description?: string;
    definition?: BusinessCalendarDefinitionInput;
    publish?: boolean;
    make_default?: boolean;
    use_reference_calendar?: boolean;
    change_note?: string;
  }) =>
    requestJson<{ calendar: BusinessCalendarDto; version: BusinessCalendarVersionDto }>(
      "/api/v1/sla/calendars",
      { method: "POST", body: JSON.stringify(payload) }
    ),

  updateBusinessCalendar: (
    calendarId: string,
    payload: { name?: string; description?: string; expected_revision?: number }
  ) =>
    requestJson<BusinessCalendarDto>(`/api/v1/sla/calendars/${encodeURIComponent(calendarId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  setBusinessCalendarState: (
    calendarId: string,
    payload: { state: "active" | "archived"; reason?: string }
  ) =>
    requestJson<BusinessCalendarDto>(
      `/api/v1/sla/calendars/${encodeURIComponent(calendarId)}/state`,
      { method: "POST", body: JSON.stringify(payload) }
    ),

  duplicateBusinessCalendar: (
    calendarId: string,
    payload: { calendar_key: string; name: string }
  ) =>
    requestJson<{ calendar: BusinessCalendarDto; version: BusinessCalendarVersionDto }>(
      `/api/v1/sla/calendars/${encodeURIComponent(calendarId)}/duplicate`,
      { method: "POST", body: JSON.stringify(payload) }
    ),

  setDefaultBusinessCalendar: (calendarId: string) =>
    requestJson<BusinessCalendarDto>(
      `/api/v1/sla/calendars/${encodeURIComponent(calendarId)}/default`,
      { method: "POST", body: JSON.stringify({}) }
    ),

  createBusinessCalendarVersion: (
    calendarId: string,
    payload: {
      definition?: BusinessCalendarDefinitionInput;
      change_note?: string;
      publish?: boolean;
    }
  ) =>
    requestJson<{ calendar: BusinessCalendarDto; version: BusinessCalendarVersionDto }>(
      `/api/v1/sla/calendars/${encodeURIComponent(calendarId)}/versions`,
      { method: "POST", body: JSON.stringify(payload) }
    ),

  getBusinessCalendarVersion: (calendarId: string, versionId: string) =>
    requestJson<BusinessCalendarVersionDto>(
      `/api/v1/sla/calendars/${encodeURIComponent(calendarId)}/versions/${encodeURIComponent(versionId)}`
    ),

  updateBusinessCalendarVersion: (
    calendarId: string,
    versionId: string,
    payload: { definition?: BusinessCalendarDefinitionInput; change_note?: string }
  ) =>
    requestJson<BusinessCalendarVersionDto>(
      `/api/v1/sla/calendars/${encodeURIComponent(calendarId)}/versions/${encodeURIComponent(versionId)}`,
      { method: "PATCH", body: JSON.stringify(payload) }
    ),

  publishBusinessCalendarVersion: (calendarId: string, versionId: string) =>
    requestJson<BusinessCalendarVersionDto>(
      `/api/v1/sla/calendars/${encodeURIComponent(calendarId)}/versions/${encodeURIComponent(versionId)}/publish`,
      { method: "POST", body: JSON.stringify({}) }
    ),

  assignBusinessCalendar: (
    calendarId: string,
    payload: { template_id: string; calendar_version_id?: string | null; reason?: string }
  ) =>
    requestJson<{ template_id: string; calendar_id: string; calendar_version_id: string }>(
      `/api/v1/sla/calendars/${encodeURIComponent(calendarId)}/assignments`,
      { method: "POST", body: JSON.stringify(payload) }
    ),

  clearBusinessCalendarAssignment: (calendarId: string, templateId: string, reason: string) =>
    requestJson<{ template_id: string; calendar_id: string | null }>(
      `/api/v1/sla/calendars/${encodeURIComponent(calendarId)}/assignments/clear`,
      { method: "POST", body: JSON.stringify({ template_id: templateId, reason }) }
    ),

  listEscalationPolicies: (params?: { include_archived?: boolean }) => {
    const qs = new URLSearchParams();
    if (params?.include_archived) qs.set("include_archived", "true");
    qs.set("page", "1");
    qs.set("page_size", "50");
    return requestJson<EscalationPolicyListResponse>(
      `/api/v1/sla/escalation-policies?${qs.toString()}`
    );
  },

  getEscalationPolicy: (policyId: string) =>
    requestJson<EscalationPolicyDto>(
      `/api/v1/sla/escalation-policies/${encodeURIComponent(policyId)}`
    ),

  createEscalationPolicy: (payload: {
    policy_key: string;
    name: string;
    description?: string;
    definition?: EscalationPolicyDefinitionInput;
    publish?: boolean;
    make_default?: boolean;
    use_reference_policy?: boolean;
    change_note?: string;
  }) =>
    requestJson<{ policy: EscalationPolicyDto; version: unknown }>(
      "/api/v1/sla/escalation-policies",
      { method: "POST", body: JSON.stringify(payload) }
    ),

  createEscalationPolicyVersion: (
    policyId: string,
    payload: { definition?: EscalationPolicyDefinitionInput; change_note?: string; publish?: boolean }
  ) =>
    requestJson<{ policy: EscalationPolicyDto; version: unknown }>(
      `/api/v1/sla/escalation-policies/${encodeURIComponent(policyId)}/versions`,
      { method: "POST", body: JSON.stringify(payload) }
    ),

  publishEscalationPolicyVersion: (policyId: string, versionId: string) =>
    requestJson<unknown>(
      `/api/v1/sla/escalation-policies/${encodeURIComponent(policyId)}/versions/${encodeURIComponent(versionId)}/publish`,
      { method: "POST", body: JSON.stringify({}) }
    ),

  setEscalationPolicyState: (
    policyId: string,
    payload: { state: "active" | "archived"; reason?: string }
  ) =>
    requestJson<EscalationPolicyDto>(
      `/api/v1/sla/escalation-policies/${encodeURIComponent(policyId)}/state`,
      { method: "POST", body: JSON.stringify(payload) }
    ),

  setDefaultEscalationPolicy: (policyId: string) =>
    requestJson<EscalationPolicyDto>(
      `/api/v1/sla/escalation-policies/${encodeURIComponent(policyId)}/default`,
      { method: "POST", body: JSON.stringify({}) }
    ),

  listSlaEscalations: (params?: {
    state?: string;
    severity?: string;
    project_id?: string;
    instance_id?: string;
    unacknowledged_only?: boolean;
    page?: number;
    page_size?: number;
  }) => {
    const qs = new URLSearchParams();
    if (params?.state) qs.set("state", params.state);
    if (params?.severity) qs.set("severity", params.severity);
    if (params?.project_id) qs.set("project_id", params.project_id);
    if (params?.instance_id) qs.set("instance_id", params.instance_id);
    if (params?.unacknowledged_only) qs.set("unacknowledged_only", "true");
    qs.set("page", String(params?.page ?? 1));
    qs.set("page_size", String(params?.page_size ?? 25));
    return requestJson<SlaEscalationListResponse>(`/api/v1/sla/escalations?${qs.toString()}`);
  },

  acknowledgeSlaEscalation: (escalationId: string, note = "") =>
    requestJson<SlaEscalationDto>(
      `/api/v1/sla/escalations/${encodeURIComponent(escalationId)}/acknowledge`,
      { method: "POST", body: JSON.stringify({ note }) }
    ),

  resolveSlaEscalation: (escalationId: string, note: string) =>
    requestJson<SlaEscalationDto>(
      `/api/v1/sla/escalations/${encodeURIComponent(escalationId)}/resolve`,
      { method: "POST", body: JSON.stringify({ note }) }
    ),

  listSlaEvaluations: (params?: {
    instance_id?: string;
    project_id?: string;
    page?: number;
    page_size?: number;
  }) => {
    const qs = new URLSearchParams();
    if (params?.instance_id) qs.set("instance_id", params.instance_id);
    if (params?.project_id) qs.set("project_id", params.project_id);
    qs.set("page", String(params?.page ?? 1));
    qs.set("page_size", String(params?.page_size ?? 25));
    return requestJson<{ items: Array<Record<string, unknown>>; pagination: unknown }>(
      `/api/v1/sla/evaluations?${qs.toString()}`
    );
  },

  recalculateSlaDeadline: (
    executionId: string,
    payload: { reason: string; calendar_version_id?: string | null }
  ) =>
    requestJson<{
      execution_id: string;
      before: Record<string, unknown>;
      after: Record<string, unknown>;
      reason: string;
    }>(`/api/v1/sla/stage-executions/${encodeURIComponent(executionId)}/recalculate`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getSlaWorkerHealth: () => requestJson<SlaWorkerHealthDto>("/api/v1/sla/worker/health"),

  listSlaWorkerRuns: (params?: { page?: number; page_size?: number }) => {
    const qs = new URLSearchParams();
    qs.set("page", String(params?.page ?? 1));
    qs.set("page_size", String(params?.page_size ?? 20));
    return requestJson<{ items: SlaWorkerRunDto[]; pagination: unknown }>(
      `/api/v1/sla/worker/runs?${qs.toString()}`
    );
  },

  /* ── Phase 24 — identity federation administration ─────────────────────────
     Provider updates carry the provider's `version` in `If-Match`: a conditional update is not a courtesy,
     it is how two administrators editing one provider are prevented from silently overwriting each other. */

  listIdentityProviders: () =>
    requestJson<IdentityProviderListResponse>("/api/v1/identity/providers"),

  getIdentityProvider: (providerId: string) =>
    requestJson<IdentityProviderDto>(
      `/api/v1/identity/providers/${encodeURIComponent(providerId)}`
    ),

  createIdentityProvider: (payload: IdentityProviderPayload) =>
    requestJson<IdentityProviderDto>("/api/v1/identity/providers", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateIdentityProvider: (
    providerId: string,
    payload: IdentityProviderPayload,
    expectedVersion: number
  ) =>
    requestJson<IdentityProviderDto>(
      `/api/v1/identity/providers/${encodeURIComponent(providerId)}`,
      {
        method: "PUT",
        headers: { "If-Match": `"${expectedVersion}"` },
        body: JSON.stringify(payload),
      }
    ),

  setIdentityProviderStatus: (
    providerId: string,
    payload: { enabled: boolean; expected_version?: number }
  ) =>
    requestJson<IdentityProviderDto>(
      `/api/v1/identity/providers/${encodeURIComponent(providerId)}/status`,
      { method: "POST", body: JSON.stringify(payload) }
    ),

  /** A read: it reports what is wrong and never enables anything by itself. */
  checkIdentityProvider: (providerId: string) =>
    requestJson<IdentityProviderDiagnosisDto>(
      `/api/v1/identity/providers/${encodeURIComponent(providerId)}/check`,
      { method: "POST", body: JSON.stringify({}) }
    ),

  listIdentityLinks: () => requestJson<IdentityLinkListResponse>("/api/v1/identity/links"),

  unlinkIdentity: (
    linkId: string,
    payload: { reason: string; revoke_sessions?: boolean }
  ) =>
    requestJson<IdentityLinkDto>(
      `/api/v1/identity/links/${encodeURIComponent(linkId)}/unlink`,
      { method: "POST", body: JSON.stringify(payload) }
    ),

  listScimTokens: () => requestJson<ScimTokenListResponse>("/api/v1/identity/scim/tokens"),

  createScimToken: (payload: { label?: string; expires_in_days?: number | null }) =>
    requestJson<ScimTokenIssuedDto>("/api/v1/identity/scim/tokens", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  revokeScimToken: (tokenId: string, reason: string) =>
    requestJson<ScimTokenDto>(
      `/api/v1/identity/scim/tokens/${encodeURIComponent(tokenId)}/revoke`,
      { method: "POST", body: JSON.stringify({ reason }) }
    ),

  listScimGroups: () =>
    requestJson<ScimGroupListResponse>("/api/v1/identity/scim/groups"),

  setScimGroupRoleMapping: (groupId: string, roleMapping: string | null) =>
    requestJson<Record<string, unknown>>(
      `/api/v1/identity/scim/groups/${encodeURIComponent(groupId)}/role-mapping`,
      { method: "POST", body: JSON.stringify({ role_mapping: roleMapping }) }
    ),

  /* ── Phase 24 — the sign-in side (unauthenticated by design) ─────────────── */

  getSsoAvailability: (organisationSlug: string) =>
    requestJson<SsoAvailabilityDto>(
      `/api/v1/auth/sso/availability?organisation=${encodeURIComponent(organisationSlug)}`,
      { skipAuthExpiredEvent: true }
    ),

  /** `providerKey` is in the path because the route is `/auth/sso/{provider_key}/start`; when it is omitted the
   *  body's `provider_key` is used, and a tenant with exactly one usable provider may omit both. */
  startSso: (payload: {
    providerKey?: string;
    organisation_slug: string;
    provider_key?: string | null;
    return_path?: string | null;
  }) =>
    requestJson<SsoStartResponse>(
      payload.providerKey
        ? `/api/v1/auth/sso/${encodeURIComponent(payload.providerKey)}/start`
        : "/api/v1/auth/sso/default/start",
      {
        method: "POST",
        body: JSON.stringify({
          organisation_slug: payload.organisation_slug,
          provider_key: payload.provider_key ?? payload.providerKey ?? null,
          return_path: payload.return_path ?? null,
        }),
        skipAuthExpiredEvent: true,
        // This response is the *only* place the browser is given the SSO transaction cookie. `same-origin` (the
        // default) would not store it when the API is a different origin, so the browser journey would fail at
        // the callback with `browser_binding_missing`.
        credentials: SSO_CREDENTIALS,
      }
    ),

  /**
   * Redeem the one-shot handoff a `redirect=1` callback left as a cookie.
   *
   * The handoff is **not** passed here, and deliberately so: it is an `HttpOnly` cookie scoped to the SSO routes,
   * so this module cannot read it even if it wanted to, and it never appears in a path, a query string or a body
   * where browser history, `Referer` headers and access logs would capture it. The request only has to say
   * "redeem what this browser is holding".
   *
   * `credentials: "include"` is required for the approved split deployment: the application is served from
   * Cloudflare Pages and this API from Render, so the two cookies this request needs are cross-site cookies. A
   * same-origin deployment is unaffected by the option.
   */
  redeemSsoHandoff: () =>
    requestJson<SsoCallbackResponse>("/api/v1/auth/sso/handoff", {
      method: "POST",
      skipAuthExpiredEvent: true,
      credentials: SSO_CREDENTIALS,
    }),

  /* ── Phase 25 — enterprise API platform ─────────────────────────────────── */

  listApiCredentials: () => requestJson<ApiCredentialListDto>("/api/v1/api-platform/credentials"),

  createApiCredential: (payload: ApiCredentialCreatePayload) =>
    requestJson<ApiCredentialIssuedDto>("/api/v1/api-platform/credentials", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  revokeApiCredential: (credentialId: string, reason: string) =>
    requestJson<{ credential: ApiCredentialDto }>(
      `/api/v1/api-platform/credentials/${encodeURIComponent(credentialId)}/revoke`,
      { method: "POST", body: JSON.stringify({ reason }) }
    ),

  listWebhookEndpoints: () =>
    requestJson<WebhookEndpointListDto>("/api/v1/api-platform/webhook-endpoints"),

  createWebhookEndpoint: (payload: WebhookEndpointCreatePayload) =>
    requestJson<WebhookSecretIssuedDto>("/api/v1/api-platform/webhook-endpoints", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateWebhookEndpoint: (
    endpointId: string,
    payload: { description?: string; event_types?: string[]; enabled?: boolean }
  ) =>
    requestJson<{ endpoint: WebhookEndpointDto }>(
      `/api/v1/api-platform/webhook-endpoints/${encodeURIComponent(endpointId)}`,
      { method: "POST", body: JSON.stringify(payload) }
    ),

  rotateWebhookSecret: (endpointId: string) =>
    requestJson<WebhookSecretIssuedDto>(
      `/api/v1/api-platform/webhook-endpoints/${encodeURIComponent(endpointId)}/rotate-secret`,
      { method: "POST" }
    ),

  listWebhookDeliveries: (params?: { endpoint_id?: string; status?: string; limit?: number }) => {
    const qs = new URLSearchParams();
    if (params?.endpoint_id) qs.set("endpoint_id", params.endpoint_id);
    if (params?.status) qs.set("status", params.status);
    if (params?.limit) qs.set("limit", String(params.limit));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return requestJson<WebhookDeliveryListDto>(`/api/v1/api-platform/webhook-deliveries${suffix}`);
  },

  listWebhookDeliveryAttempts: (deliveryId: string) =>
    requestJson<WebhookDeliveryAttemptsDto>(
      `/api/v1/api-platform/webhook-deliveries/${encodeURIComponent(deliveryId)}/attempts`
    ),

  completeSso: (params: { providerKey: string; code?: string; state?: string; error?: string }) => {
    const qs = new URLSearchParams();
    if (params.code) qs.set("code", params.code);
    if (params.state) qs.set("state", params.state);
    if (params.error) qs.set("error", params.error);
    return requestJson<SsoCallbackResponse>(
      `/api/v1/auth/sso/${encodeURIComponent(params.providerKey)}/callback?${qs.toString()}`,
      { skipAuthExpiredEvent: true }
    );
  },
};

/** Re-exported so views can annotate derived values without importing the type module twice. */
export type SlaModeValue = SlaMode;
export type EscalationRuleDraft = EscalationRuleInput;
export type SlaSummaryValue = SlaDashboardSummaryDto;
