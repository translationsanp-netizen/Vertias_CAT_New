import type { StatusCounts } from "./statusCounts";

export type UserRole =
  | "platform_admin"
  | "admin"
  | "pm"
  | "translator"
  | "reviewer"
  | "client";

export function isOrgAdminRole(role?: UserRole | string | null): boolean {
  return role === "platform_admin" || role === "admin";
}

export function isOrgManagerRole(role?: UserRole | string | null): boolean {
  return role === "platform_admin" || role === "admin" || role === "pm";
}

export type SegmentStatus =
  | "untranslated"
  | "draft"
  | "translated"
  | "confirmed"
  | "reviewed"
  | "locked";

export type DocumentWorkflowStatus =
  | "in_translation"
  | "in_review"
  | "qa_check"
  | "approved"
  | "delivered"
  | "acknowledged";

export interface UserProfile {
  id: string;
  organisation_id: string;
  email: string;
  display_name: string;
  role: UserRole;
  job_title?: string;
  is_active: boolean;
  locale_preference?: string;
  editor_preferences?: {
    row_density?: "compact" | "comfortable";
    font_scale?: "sm" | "md" | "lg";
    auto_propagate_repetitions?: boolean;
    show_whitespace_marks?: boolean;
  };
  created_at?: string | null;
  mfa_enabled?: boolean;
  mfa_enrolled_at?: string | null;
  mfa_required_by_org?: boolean;
}

export interface ActorSummary {
  id: string;
  email: string;
  display_name: string;
  role: UserRole;
  job_title?: string;
  organisation_id: string;
}

export interface AuthMeResponse {
  user: UserProfile;
  auth_method: "session" | "dev_header" | "default_standalone";
  session_id?: string | null;
  unread_notifications_count: number;
  security_mode: {
    require_authenticated_session: boolean;
    dev_quick_switch_enabled: boolean;
  };
}

export interface LoginResponse {
  status?: "authenticated";
  mfa_required?: false;
  mfa_enrollment_required?: false;
  access_token: string;
  token_type: "bearer" | string;
  session_id?: string;
  expires_at: string;
  idle_expires_at?: string;
  user: UserProfile;
}

export interface LoginMfaChallengeResponse {
  status: "mfa_required" | "mfa_enrollment_required";
  mfa_required: true;
  mfa_enrollment_required: boolean;
  challenge_token: string;
  challenge_expires_at: string;
  expires_in_seconds: number;
  methods: string[];
}

export type LoginUnionResponse = LoginResponse | LoginMfaChallengeResponse;

export interface MfaStatusResponse {
  mfa_enabled: boolean;
  enrolled_at: string | null;
  key_version: string | null;
  remaining_recovery_codes: number;
  mfa_required_by_org: boolean;
  org_required_roles: UserRole[];
  pending_enrollment: boolean;
  pending_expires_at: string | null;
}

export type MfaStepUpScope =
  | "mfa_enroll"
  | "mfa_disable"
  | "mfa_recovery_regenerate"
  | "admin_mfa_policy"
  | "admin_mfa_reset";

export interface MfaStepUpResponse {
  status: "step_up_verified" | "verified";
  step_up_token: string;
  scope: MfaStepUpScope;
  expires_at: string;
  expires_in_seconds: number;
}

export interface MfaEnrollmentStartResponse {
  status: "enrollment_pending";
  authenticator_id: string;
  secret: string;
  otpauth_uri: string;
  issuer: string;
  account_name: string;
  digits: number;
  period_seconds: number;
  algorithm: string;
  expires_at: string;
}

export interface MfaEnrollmentConfirmResponse {
  status: "mfa_enabled";
  enrolled_at: string;
  recovery_codes: string[];
  recovery_codes_count: number;
  revoked_other_sessions_count: number;
  access_token?: string;
  token_type?: string;
  session_id?: string;
  expires_at?: string;
  idle_expires_at?: string;
  user?: UserProfile;
}

export interface MfaRecoveryRegenerateResponse {
  status: "recovery_codes_regenerated";
  recovery_codes: string[];
  recovery_codes_count: number;
}

export interface MfaDisableResponse {
  status: "mfa_disabled";
  revoked_other_sessions_count: number;
}

export interface OrgMfaPolicyResponse {
  organisation_id: string;
  require_mfa_roles: UserRole[];
  available_roles: UserRole[];
  updated_by_user_id: string | null;
  updated_at: string | null;
}

export interface AdminResetMfaResponse {
  status: "mfa_reset";
  user_id: string;
  revoked_sessions_count: number;
  had_mfa_enabled: boolean;
  mfa_re_enrollment_required: boolean;
}

export interface UserSessionItem {
  id: string;
  user_id: string;
  organisation_id: string;
  is_current: boolean;
  status: "active" | "revoked" | "expired" | "idle_expired";
  ip_masked: string;
  user_agent_summary: string;
  created_at: string | null;
  last_active_at: string | null;
  idle_expires_at: string | null;
  expires_at: string | null;
  revoked_at: string | null;
  revoked_reason: string | null;
  revoked_by_user_id?: string | null;
}

export interface UserSessionListResponse {
  items: UserSessionItem[];
  current_session_id: string | null;
  idle_timeout_seconds: number;
}

export interface SecurityAuditEventItem {
  id: string;
  organisation_id: string;
  event_type: string;
  outcome: "success" | "failure" | "denied" | "revoked" | string;
  user_id: string | null;
  user_display_name: string | null;
  user_email: string | null;
  actor_id: string | null;
  actor_display_name: string | null;
  actor_role: string | null;
  session_id: string | null;
  email_hmac: string | null;
  ip_hmac: string | null;
  ip_masked: string;
  user_agent_summary: string;
  metadata: Record<string, unknown>;
  created_at: string | null;
}

export interface SecurityAuditListResponse {
  items: SecurityAuditEventItem[];
  total: number;
  limit: number;
  offset: number;
}

export type NativeDocumentFormat =
  | "docx"
  | "xlsx"
  | "pptx"
  | "html"
  | "xml"
  | "android_resources"
  | "apple_strings"
  | "apple_stringsdict"
  | "xcstrings"
  | "md"
  | "json"
  | "pdf"
  | "sdlxliff"
  | "mqxliff"
  | "mxliff"
  | "txlf"
  | "xliff2"
  | "xliff21"
  | "xliff22";

export type PdfExtractionMode = "auto" | "native" | "ocr" | "hybrid";
export type PdfExtractionProvenance = "native" | "ocr" | "hybrid" | "unreadable";

export const SUPPORTED_SOURCE_ACCEPT =
  ".docx,.xlsx,.pptx,.html,.htm,.xml,.md,.markdown,.json,.pdf,.idml,.xlf,.xliff,.sdlxliff,.mqxliff,.mxliff,.txlf,.yaml,.yml,.po,.pot,.resx,.strings,.stringsdict,.xcstrings";

export function resolveFormatExtension(
  format?: string | null,
  filename?: string | null
): string {
  const cleanFmt = (format || "").trim().toLowerCase();
  const lowerName = (filename || "").trim().toLowerCase();

  if (
    cleanFmt === "xliff12" ||
    cleanFmt === "xliff" ||
    cleanFmt === "xliff2" ||
    cleanFmt === "xliff21" ||
    cleanFmt === "xliff22"
  )
    return ".xlf";
  if (cleanFmt === "pdf" || cleanFmt === "pdf_translated_docx") return ".docx";
  if (cleanFmt === "xlsx") return ".xlsx";
  if (cleanFmt === "pptx") return ".pptx";
  if (cleanFmt === "html") return lowerName.endsWith(".htm") ? ".htm" : ".html";
  if (cleanFmt === "xml") return ".xml";
  if (cleanFmt === "android_resources") return ".xml";
  if (cleanFmt === "apple_strings") return ".strings";
  if (cleanFmt === "apple_stringsdict") return ".stringsdict";
  if (cleanFmt === "xcstrings") return ".xcstrings";
  if (cleanFmt === "md") return lowerName.endsWith(".markdown") ? ".markdown" : ".md";
  if (cleanFmt === "json") return ".json";
  if (cleanFmt === "idml") return ".idml";
  if (cleanFmt === "yaml") return lowerName.endsWith(".yml") ? ".yml" : ".yaml";
  if (cleanFmt === "po") return ".po";
  if (cleanFmt === "pot") return ".pot";
  if (cleanFmt === "resx") return ".resx";
  if (cleanFmt === "sdlxliff") return ".sdlxliff";
  if (cleanFmt === "mqxliff") return ".mqxliff";
  if (cleanFmt === "mxliff") return ".mxliff";
  if (cleanFmt === "txlf") return ".txlf";
  if (cleanFmt === "docx") return ".docx";
  if (lowerName.endsWith(".pdf")) return ".docx";

  for (const ext of [
    ".xlsx",
    ".pptx",
    ".html",
    ".htm",
    ".xml",
    ".markdown",
    ".md",
    ".json",
    ".xlf",
    ".idml",
    ".yaml",
    ".yml",
    ".po",
    ".pot",
    ".resx",
    ".strings",
    ".stringsdict",
    ".xcstrings",
    ".sdlxliff",
    ".mqxliff",
    ".mxliff",
    ".txlf",
    ".docx",
  ]) {
    if (lowerName.endsWith(ext)) return ext;
  }
  return ".docx";
}

export function formatExportFormatLabel(format: string): string {
  switch ((format || "").trim().toLowerCase()) {
    case "docx":
      return "Native Word (.docx)";
    case "pdf":
    case "pdf_translated_docx":
      return "Reflowed Translated-DOCX (.docx)";
    case "xlsx":
      return "Native Excel (.xlsx)";
    case "pptx":
      return "Native PowerPoint (.pptx)";
    case "html":
      return "Native HTML5 (.html)";
    case "xml":
      return "Native XML (.xml)";
    case "android_resources":
      return "Android Resources (.xml)";
    case "apple_strings":
      return "Apple Strings (.strings)";
    case "apple_stringsdict":
      return "Apple Stringsdict (.stringsdict)";
    case "xcstrings":
      return "Xcode String Catalog (.xcstrings)";
    case "md":
      return "Native Markdown (.md)";
    case "json":
      return "Native JSON (.json)";
    case "idml":
      return "InDesign IDML (.idml)";
    case "xliff":
      return "XLIFF 1.2 (.xlf)";
    case "yaml":
      return "YAML Localization (.yaml)";
    case "po":
      return "GNU gettext Catalog (.po)";
    case "pot":
      return "Gettext Template (.pot)";
    case "resx":
      return ".NET RESX Resources (.resx)";
    case "sdlxliff":
      return "SDL Trados Studio Bilingual (.sdlxliff)";
    case "mqxliff":
      return "memoQ Bilingual (.mqxliff)";
    case "mxliff":
      return "Phrase/Memsource Bilingual (.mxliff)";
    case "txlf":
      return "Wordfast TXLF (.txlf)";
    case "xliff2":
      return "XLIFF 2.0 (.xlf)";
    case "xliff21":
      return "XLIFF 2.1 (.xlf)";
    case "xliff22":
      return "XLIFF 2.2 (.xlf)";
    case "xliff12":
      return "XLIFF 1.2 (.xlf)";
    default:
      return format.toUpperCase();
  }
}

export function formatDeliverableActionLabel(
  format?: string | null,
  filename?: string | null
): string {
  const cleanFmt = (format || "").trim().toLowerCase();
  const lowerName = (filename || "").trim().toLowerCase();
  if (cleanFmt === "pdf" || cleanFmt === "pdf_translated_docx" || lowerName.endsWith(".pdf")) {
    return "Export Reflowed Translated-DOCX (.docx)";
  }
  return `Export Reconstructed ${resolveFormatExtension(format, filename)}`;
}

export function formatUserRoleLabel(role: UserRole | string): string {
  switch (role) {
    case "platform_admin":
      return "Platform Operator";
    case "admin":
      return "Administrator";
    case "pm":
      return "Project Manager";
    case "reviewer":
      return "Reviewer / QA";
    case "translator":
      return "Translator";
    case "client":
      return "Client Representative";
    default:
      return role;
  }
}

/* ── Phase 19: notification delivery (durable outbox) ────────────────────── */

export type NotificationChannelKey = "in_app" | "email";

export type NotificationDeliveryStatus =
  | "pending"
  | "processing"
  | "delivered"
  | "retryable_failed"
  | "failed"
  | "suppressed"
  /**
   * The send may have been accepted but its outcome was never stored. SMTP cannot resolve that, so the
   * delivery is terminal and never retried automatically: an administrator must confirm or re-queue it.
   */
  | "unknown";

export interface NotificationDeliveryState {
  id: string;
  notification_id: string;
  channel: NotificationChannelKey;
  channel_label: string;
  category: string;
  status: NotificationDeliveryStatus;
  status_label: string;
  delivered_at: string | null;
  created_at: string | null;
  /** Present only on the recipient's own detail view. */
  attempts?: NotificationDeliveryAttempt[];
}

export interface NotificationDeliveryAttempt {
  id?: string;
  attempt_number: number;
  channel: NotificationChannelKey;
  outcome: string;
  error_class: string;
  retry_delay_seconds: number;
  started_at: string | null;
  finished_at: string | null;
}

export interface NotificationItem {
  id: string;
  kind: string;
  /** Phase 19: resolved delivery category (derived from `kind` for pre-Phase-19 rows). */
  category?: string;
  category_label?: string;
  title: string;
  body: string;
  link_path: string;
  is_read: boolean;
  created_at: string | null;
  deliveries?: NotificationDeliveryState[];
}

export interface NotificationCategoryDto {
  key: string;
  label: string;
  description: string;
  mandatory: boolean;
  urgent: boolean;
  email_capable: boolean;
}

export interface NotificationChannelDto {
  key: NotificationChannelKey;
  label: string;
}

export interface NotificationCatalogueResponse {
  channels: NotificationChannelDto[];
  statuses: { key: NotificationDeliveryStatus; label: string }[];
  categories: NotificationCategoryDto[];
  mandatory_categories: string[];
  urgent_categories: string[];
  defaults: {
    in_app_enabled: boolean;
    email_enabled: boolean;
    email_frequency: string;
    digest_window_seconds: number;
  };
  templates: {
    template_key: string;
    version: number;
    locales: string[];
    latest: boolean;
  }[];
}

/** Resolved per-category state shown by the preferences screen. */
export interface NotificationPreferencesEffectiveState {
  in_app: boolean;
  email: boolean;
}

export interface NotificationPreferencesResponse {
  in_app_enabled: boolean;
  email_enabled: boolean;
  email_frequency: string;
  digest_window_seconds: number;
  category_overrides: Record<string, { in_app?: boolean; email?: boolean }>;
  is_default: boolean;
  mandatory_categories: string[];
  urgent_categories: string[];
  effective: Record<string, NotificationPreferencesEffectiveState>;
  updated_at: string | null;
  notes: string[];
}

export interface NotificationPreferencesUpdatePayload {
  in_app_enabled?: boolean;
  email_enabled?: boolean;
  email_frequency?: string;
  digest_window_seconds?: number;
  category_overrides?: Record<string, { in_app?: boolean; email?: boolean }>;
  reason?: string;
}

export interface NotificationDeliveryOperationRow extends NotificationDeliveryState {
  recipient_user_id?: string;
  attempt_count?: number;
  max_attempts?: number;
  effective_max_attempts?: number;
  next_attempt_at?: string | null;
  last_error_class?: string;
  last_error_at?: string | null;
  suppressed_reason?: string;
  provider_message_id?: string;
  template_key?: string;
  template_version?: number;
  idempotency_key?: string;
  lease_owner_active?: boolean;
}

export interface NotificationDeliveryOperationsResponse {
  items: NotificationDeliveryOperationRow[];
  pagination: { page: number; page_size: number; total: number; total_pages: number };
  scope: string;
}

export interface NotificationDeliveryHealthResponse {
  scheduler_provided_by_platform: false;
  invocation: string;
  orchestrated_invocation: string;
  last_run: {
    id: string;
    worker_id: string;
    status: string;
    transport_backend: string;
    email_configured: boolean;
    claimed: number;
    delivered: number;
    suppressed: number;
    deferred: number;
    retried: number;
    failed: number;
    skipped: number;
    /** Deliveries whose acceptance reply was lost in that run: neither delivered nor failed. */
    unconfirmed?: number;
    error_class: string;
    started_at: string | null;
    finished_at: string | null;
  } | null;
  last_successful_run: NotificationDeliveryHealthResponse["last_run"];
  has_ever_run: boolean;
  email: {
    backend: string;
    configured: boolean;
    available: boolean;
    tls: boolean;
    from_address_configured: boolean;
    note: string;
  };
  counts: Record<string, number>;
  limitations: string[];
}

export interface NotificationDeliveryTopologyResponse {
  commands: { name: string; command: string; purpose: string }[];
  ordering: string;
  overlap_guard: string;
  exit_codes: Record<string, string>;
  scheduler_provided_by_platform: false;
  installed_vs_invoked: string;
}

export interface ProjectSummary {
  id: string;
  name: string;
  description: string;
  client_name?: string;
  domain?: string;
  source_locale: string;
  target_locale: string;
  source_rtl: boolean;
  target_rtl: boolean;
  status: string;
  segmentation_profile_version: string;
  primary_tm_id: string | null;
  primary_termbase_id: string | null;
  project_manager_id?: string | null;
  project_manager_name?: string | null;
  default_translator_id?: string | null;
  default_translator_name?: string | null;
  default_reviewer_id?: string | null;
  default_reviewer_name?: string | null;
  due_at?: string | null;
  archived_at?: string | null;
  is_overdue?: boolean;
  active_documents_count: number;
  superseded_versions_count: number;
  total_versions_count: number;
  failed_jobs_count: number;
  total_segments: number;
  confirmed_segments: number;
  reviewed_segments: number;
  total_words: number;
  confirmed_words: number;
  qa_open_errors: number;
  qa_open_warnings: number;
  completion_pct: number;
  created_at: string | null;
  updated_at: string | null;
}

export interface DocumentSummary {
  id: string;
  source_file_version_id: string;
  project_id: string;
  project_name?: string;
  client_name?: string;
  domain?: string;
  filename: string;
  format?: NativeDocumentFormat | string;
  filter_id?: string;
  version_number: number;
  version_state: string;
  workflow_status: DocumentWorkflowStatus;
  assigned_translator_id: string | null;
  assigned_translator_name: string | null;
  assigned_reviewer_id: string | null;
  assigned_reviewer_name: string | null;
  assignment_role?: "translator" | "reviewer" | "open";
  due_at: string | null;
  is_overdue?: boolean;
  source_locale: string;
  target_locale: string;
  source_rtl: boolean;
  target_rtl: boolean;
  source_sha256: string;
  parser_version: string;
  segmentation_version: string;
  total_segments: number;
  total_words: number;
  confirmed_words: number;
  status_counts: StatusCounts;
  blocking_qa_segments: number;
  open_qa_errors: number;
  open_qa_warnings: number;
  open_comments_count: number;
  pending_tracked_changes_count?: number;
  accepted_tracked_changes_count?: number;
  rejected_tracked_changes_count?: number;
  latest_review_decision?: DocumentReviewDecisionDto | null;
  lifecycle?: DocumentLifecycleSummaryDto;
  approved_revision_no?: number;
  approved_decision_id?: string | null;
  approved_by_name?: string | null;
  approved_at?: string | null;
  delivered_revision_no?: number;
  delivered_at?: string | null;
  acknowledged_at?: string | null;
  completion_pct: number;
  part_inventory: Array<{
    part_name: string;
    content_type?: string;
    role?: string;
    translatable?: boolean;
  }>;
  stats?: Record<string, unknown>;
  pdf_meta?: {
    page_count: number;
    overall_provenance: PdfExtractionProvenance | string;
    extraction_mode: PdfExtractionMode | string;
    native_pages_count: number;
    ocr_pages_count: number;
    hybrid_pages_count: number;
    unreadable_pages_count: number;
    ocr_confidence_mean?: number | null;
    output_tier: "pdf_translated_docx" | string;
  } | null;
  warnings: string[];
  created_at: string | null;
  updated_at: string | null;
}

export interface ProcessingJobSummary {
  id: string;
  job_type: string;
  state: string;
  current_stage: string;
  error_code: string | null;
  user_message: string;
  diagnostics: Record<string, unknown>;
  output_artifact_id: string | null;
  created_at: string | null;
}

export interface AuditEventItem {
  id: string;
  action: string;
  entity_type: string;
  entity_id: string;
  project_id?: string | null;
  project_name?: string | null;
  actor_id: string | null;
  actor_name?: string;
  actor_role?: string | null;
  summary: string;
  details?: Record<string, unknown>;
  metadata?: Record<string, unknown>;
  created_at: string | null;
}

export type QaRuleSeveritySetting = "error" | "warning" | "off";

export interface QaProfileSettings {
  preset?: "standard" | "strict" | "rapid" | "custom" | string;
  numbers_severity?: QaRuleSeveritySetting;
  forbidden_terms_severity?: QaRuleSeveritySetting;
  preferred_terms_severity?: QaRuleSeveritySetting;
  urls_emails_severity?: QaRuleSeveritySetting;
  repeated_words_severity?: QaRuleSeveritySetting;
  brackets_severity?: QaRuleSeveritySetting;
  whitespace_severity?: QaRuleSeveritySetting;
  punctuation_severity?: QaRuleSeveritySetting;
  unchanged_source_severity?: QaRuleSeveritySetting;
  inconsistency_severity?: QaRuleSeveritySetting;
  length_expansion_severity?: QaRuleSeveritySetting;
  max_length_expansion_pct?: number;
}

export interface ProjectTmBindingDto {
  tm_id: string;
  name: string;
  source_locale: string;
  target_locale: string;
  priority: number;
  is_writable: boolean;
  tm_allows_writes?: boolean;
  penalty: number;
  entry_count: number;
}

export interface ProjectTermbaseBindingDto {
  termbase_id: string;
  name: string;
  priority: number;
  concept_count: number;
}

export interface ProjectResourceBindings {
  tm_bindings: ProjectTmBindingDto[];
  termbase_bindings: ProjectTermbaseBindingDto[];
}

export interface ProjectDetail extends ProjectSummary {
  qa_settings: QaProfileSettings & Record<string, unknown>;
  resource_bindings?: ProjectResourceBindings;
  tm_entry_count: number;
  termbase_concept_count: number;
  documents: DocumentSummary[];
  version_history: DocumentSummary[];
  recent_jobs: ProcessingJobSummary[];
  audit_events: AuditEventItem[];
}

export interface InlineTagDto {
  tag_id: string;
  tag_type: "open" | "close" | "standalone" | "placeholder";
  pair_id: string | null;
  display_label: string;
  raw_placeholder: string | null;
}

export interface QaFindingDto {
  id: string;
  rule_id: string;
  severity: "error" | "warning" | "info";
  category: string;
  message: string;
  status: "open" | "overridden";
  can_override: boolean;
  overridden_reason: string | null;
}

export interface TrackedChangeDto {
  id: string;
  segment_id: string;
  document_id: string;
  ordinal_in_batch: number;
  change_type: "insert" | "delete" | "replace";
  before_fragment: string;
  after_fragment: string;
  before_plain: string;
  after_plain: string;
  token_start: number;
  token_end: number;
  status: "pending" | "accepted" | "rejected";
  based_on_revision_no: number;
  proposed_revision_no: number;
  decided_revision_no: number | null;
  author_id: string | null;
  author_name: string;
  author_role: string | null;
  decided_by_id: string | null;
  decided_by_name: string | null;
  decision_note: string;
  created_at: string | null;
  decided_at: string | null;
}

export interface DocumentReviewDecisionDto {
  id: string;
  document_id?: string;
  source_file_version_id?: string;
  decision: "approved" | "rejected" | "changes_requested" | "returned_for_revision";
  reviewer_id: string | null;
  reviewer_name: string;
  reviewer_role?: string | null;
  reason: string;
  blocking_qa_count: number;
  overridden_qa_count: number;
  pending_tracked_changes_count: number;
  unresolved_comments_count?: number;
  created_at: string | null;
}

export interface RevisionDiffHunkDto {
  op: "equal" | "insert" | "delete" | "replace";
  before_fragment: string;
  after_fragment: string;
  before_plain: string;
  after_plain: string;
}

export interface SegmentRevisionCompareDto {
  segment_id: string;
  ordinal: number;
  source_text: string;
  source_plain: string;
  from_revision: SegmentRevisionDto;
  to_revision: SegmentRevisionDto;
  identical: boolean;
  diff_hunks: RevisionDiffHunkDto[];
}

export interface DocumentRevisionTimelineItem {
  id: string;
  segment_id: string;
  segment_ordinal: number;
  revision_no: number;
  based_on_revision_no: number | null;
  target_text: string;
  target_plain: string;
  status: string;
  origin: string;
  author_id: string | null;
  author_name: string;
  comment: string;
  created_at: string | null;
}

export interface DocumentRevisionCompareDto {
  document_id: string;
  before_timestamp: string;
  after_timestamp: string;
  changed_segments_count: number;
  items: Array<{
    segment_id: string;
    ordinal: number;
    source_plain: string;
    before_revision_no: number;
    after_revision_no: number;
    before_text: string;
    after_text: string;
    before_status: string;
    after_status: string;
    after_author_name: string;
    diff_hunks: RevisionDiffHunkDto[];
  }>;
}

export interface ReviewerQueueSummaryResponse {
  summary: {
    assigned_to_me_in_review: number;
    awaiting_review_total: number;
    documents_with_pending_changes: number;
    documents_with_blocking_qa: number;
    recently_reviewed: number;
  };
  scope: string;
  items: DocumentSummary[];
}

export interface SegmentDto {
  id: string;
  document_id: string;
  node_id: string;
  ordinal: number;
  story_type: string;
  context_path: string;
  page_number?: number | null;
  pdf_bbox?: [number, number, number, number] | null;
  extraction_source?: "native" | "ocr" | string | null;
  ocr_confidence?: number | null;
  source_text: string;
  source_plain: string;
  target_text: string;
  target_plain: string;
  status: SegmentStatus;
  word_count: number;
  char_count: number;
  current_revision_no: number;
  has_blocking_qa: boolean;
  qa_warning_count: number;
  is_repetition: boolean;
  repetition_count?: number;
  open_comments_count: number;
  pending_tracked_changes_count?: number;
  accepted_tracked_changes_count?: number;
  rejected_tracked_changes_count?: number;
  tracked_changes?: TrackedChangeDto[];
  last_origin?: string;
  inline_tags: InlineTagDto[];
  qa_findings: QaFindingDto[];
  /**
   * Phase 21 — human MQM findings for this segment. Always present from the API (zeroed when nothing has
   * been evaluated); optional here so older fixtures and cached payloads remain valid. It is never merged
   * with `qa_findings`: machine findings and human findings are different claims.
   */
  linguistic_quality?: SegmentLinguisticQualityDto;
  lease_holder_id: string | null;
  lease_expires_at: string | null;
  updated_at: string | null;
}

export interface SegmentQueryResponse {
  total_in_document: number;
  matched_count: number;
  status_breakdown: Record<string, number>;
  offset: number;
  limit: number;
  items: SegmentDto[];
}

export interface TmDiffToken {
  op: "equal" | "delete" | "insert";
  text: string;
}

export interface TmMatchDto {
  entry_id: string;
  tm_id: string;
  tm_name?: string;
  is_writable_tm?: boolean;
  penalty_applied?: number;
  source_text: string;
  target_text: string;
  source_plain: string;
  target_plain: string;
  score: number;
  match_band?: "context_101" | "exact_100" | "exact_tag_mismatch" | "fuzzy";
  match_Tier: "context_101" | "exact_100" | "exact_tag_mismatch" | "fuzzy";
  origin: string;
  usage_count: number;
  updated_at: string;
  explanations?: string[];
  diff_tokens?: TmDiffToken[];
}

export interface TermHitDto {
  concept_id: string;
  termbase_id?: string;
  termbase_name?: string;
  domain: string;
  definition: string;
  source_term: string;
  matched_text?: string;
  spans?: Array<[number, number]>;
  source_status: string;
  target_terms: Array<{
    term_text: string;
    status: "preferred" | "admitted" | "forbidden";
    part_of_speech?: string;
    note: string;
  }>;
}

export interface DocumentLeverageBand {
  band: string;
  label: string;
  weight: number;
  segments: number;
  words: number;
  pct_words: number;
}

export interface DocumentLeverageAnalysis {
  document_id: string;
  source_file_version_id: string;
  filename: string;
  source_locale: string;
  target_locale: string;
  total_segments: number;
  total_words: number;
  confirmed_segments: number;
  confirmed_words: number;
  leveraged_words: number;
  tm_leverage_pct: number;
  weighted_effort_words: number;
  tm_bindings_used: Array<{
    tm_id: string;
    name: string;
    priority: number;
    penalty: number;
    is_writable: boolean;
  }>;
  bands: DocumentLeverageBand[];
}

export interface PretranslateDocumentResponse {
  document_id: string;
  min_score: number;
  segments_examined: number;
  segments_pretranslated: number;
  confirmed_count: number;
  draft_count: number;
  skipped_locked_or_confirmed: number;
}

export interface DocumentFindReplaceItem {
  segment_id: string;
  ordinal: number;
  match_count: number;
  status: string;
  skipped_locked?: boolean;
  preview_before: string;
  preview_after: string;
}

export interface DocumentFindReplaceResponse {
  document_id: string;
  preview_only: boolean;
  search_in: "source" | "target";
  matches_found: number;
  replacements_made: number;
  affected_segments_count: number;
  skipped_locked_count: number;
  items: DocumentFindReplaceItem[];
}

export interface ConcurrencyConflictState {
  segment_id: string;
  based_on_revision_no: number;
  current_revision_no: number;
  base_target_text: string;
  current_target_text: string;
  current_status: string;
  attempted_target_text: string;
}

export interface SegmentRevisionDto {
  revision_no: number;
  based_on_revision_no: number | null;
  target_text: string;
  target_plain: string;
  status: string;
  origin: string;
  author_id: string | null;
  author_name?: string;
  comment: string;
  created_at: string | null;
}

export interface SegmentAssistanceResponse {
  segment_id: string;
  tm_matches: TmMatchDto[];
  term_hits: TermHitDto[];
  revisions: SegmentRevisionDto[];
  tracked_changes?: TrackedChangeDto[];
}

export interface SegmentCommentItem {
  id: string;
  segment_id: string;
  segment_ordinal?: number | null;
  document_id: string;
  parent_comment_id?: string | null;
  author_id: string | null;
  author_name: string;
  author_role?: string | null;
  comment_kind: "comment" | "issue" | "review_feedback" | "return_for_correction";
  body: string;
  mentioned_user_ids?: string[];
  resolved: boolean;
  resolved_by_name?: string | null;
  resolved_at?: string | null;
  reopened_count?: number;
  reopened_by_name?: string | null;
  reopened_at?: string | null;
  created_at: string | null;
  replies?: SegmentCommentItem[];
}

export interface SaveSegmentResponse {
  segment: SegmentDto;
  tm_updated: boolean;
  propagated_segment_ids: string[];
  idempotent_replay: boolean;
}

export interface VerifiedPreviewBlock {
  node_id: string;
  story_kind: string;
  part_name: string;
  breadcrumb: string;
  style_name: string | null;
  block_kind:
    | "paragraph"
    | "heading"
    | "list_item"
    | "table_cell"
    | "textbox"
    | "sheet_cell"
    | "slide_text"
    | "key_value"
    | "attribute"
    | "blockquote";
  heading_level: number | null;
  table_coords: {
    table_index: number;
    row_index: number;
    cell_index: number;
    grid_span: number;
  } | null;
  segments: Array<{
    segment_id: string;
    ordinal: number;
    status: SegmentStatus;
    source_text: string;
    target_text: string;
    source_plain: string;
    target_plain: string;
    display_plain: string;
    display_tagged: string;
    is_translated: boolean;
    has_blocking_qa: boolean;
    qa_warning_count: number;
    inline_tags: Array<{
      tag_code: string;
      kind: string;
      pair_code: string | null;
      display_label: string;
      protected_text: string | null;
    }>;
  }>;
}

export type VisualFormatSupportStatus =
  | "supported_native"
  | "supported_via_adapter"
  | "unsupported";

export interface VisualFormatCapabilityDto {
  format: string;
  support_status: VisualFormatSupportStatus;
  supported: boolean;
  canonical_extension?: string;
  pdf_export_filter?: string | null;
  adapter_id: string | null;
  fidelity_tier: number | null;
  fidelity_label: string;
  honest_explanation: string;
  security_notes?: string[];
}

export interface VisualPreviewPageDto {
  page_number: number;
  artifact_id: string;
  width_px: number;
  height_px: number;
  sha256: string;
  size_bytes: number;
  pdf_width_pt?: number | null;
  pdf_height_pt?: number | null;
  image_url: string;
}

export interface VisualPreviewFontTelemetryDto {
  requested_document_fonts?: string[];
  available_document_fonts?: string[];
  missing_document_fonts?: string[];
  pdf_embedded_fonts?: string[];
  inferred_fallback_fonts?: string[];
  substitution_likely?: boolean;
  installed_families_count?: number;
  installed_families_sample?: string[];
  rtl_dari_pashto_font_available?: boolean;
  rtl_dari_pashto_capable_families?: string[];
  warnings?: string[];
  detection_limitations?: string[];
}

export interface VisualPreviewEnvironmentDto {
  sidecar_service?: string;
  sidecar_version?: string;
  libreoffice_available?: boolean;
  libreoffice_version?: string;
  pdf_rasterizer?: string;
  pdf_inspector?: string;
  platform?: string;
  running_as_non_root?: boolean;
}

export interface VisualPreviewRenderDto {
  render_id: string;
  processing_job_id: string;
  processing_job_state: string;
  processing_stage: string;
  document_id: string;
  source_file_version_id: string;
  render_mode: "target" | "source";
  source_format: string;
  support_status: VisualFormatSupportStatus;
  adapter_id: string | null;
  status: "queued" | "running" | "succeeded" | "failed";
  is_stale: boolean;
  content_watermark_sha256: string;
  input_candidate_sha256: string;
  dpi: number;
  page_count: number;
  duration_ms: number | null;
  pdf_artifact_id: string | null;
  pdf_download_url: string | null;
  pages: VisualPreviewPageDto[];
  warnings: string[];
  font_telemetry: VisualPreviewFontTelemetryDto;
  environment: VisualPreviewEnvironmentDto;
  error_code: string | null;
  error_message: string;
  retryable: boolean;
  created_at: string | null;
  started_at: string | null;
  completed_at: string | null;
}

export interface DocumentVisualPreviewState {
  document_id: string;
  source_file_version_id: string;
  filename: string;
  format: string;
  source_locale: string;
  target_locale: string;
  source_rtl: boolean;
  target_rtl: boolean;
  mode: "target" | "source";
  tier1_preserved: boolean;
  sidecar_configured: boolean;
  capability: VisualFormatCapabilityDto;
  current_content_watermark_sha256: string;
  latest_render: VisualPreviewRenderDto | null;
}

export interface OcrLanguagePackDto {
  code: string;
  bcp47_examples: string[];
  label: string;
  installed: boolean;
  traineddata_bytes?: number | null;
}

export interface OcrWorkerCapabilitiesDto {
  configured: boolean;
  available: boolean;
  engine_name: string | null;
  engine_version: string | null;
  installed_languages: string[];
  language_packs?: OcrLanguagePackDto[];
  unavailable_reason: string | null;
  limits?: {
    pdf_max_pages: number;
    pdf_ocr_default_dpi: number;
    pdf_ocr_max_dpi: number;
  };
}

export interface PdfOverlayRegionDto {
  node_id: string;
  block_kind: string;
  bbox: [number, number, number, number];
  extraction_source: "native" | "ocr" | string;
  ocr_confidence: number | null;
  segment_ordinals: number[];
  segment_ids: string[];
  first_segment_ordinal: number | null;
}

export interface PdfDocumentPageStateDto {
  page_index: number;
  page_number: number;
  width_pt: number;
  height_pt: number;
  rotation_deg: number;
  extraction_method: PdfExtractionProvenance | string;
  native_char_count: number;
  ocr_char_count: number;
  word_count: number;
  image_count: number;
  has_invisible_text_layer: boolean;
  duplicate_layer_suppressed: boolean;
  ocr_engine: string | null;
  ocr_engine_version: string | null;
  ocr_languages: string[];
  ocr_dpi: number | null;
  ocr_confidence_mean: number | null;
  ocr_confidence_min: number | null;
  preview_image_url: string;
  preview_cached: boolean;
  warnings: string[];
  diagnostics: Record<string, unknown>;
  regions: PdfOverlayRegionDto[];
}

export interface PdfDocumentStateResponse {
  document_id: string;
  source_file_version_id: string;
  version_number: number;
  filename: string;
  format: "pdf";
  source_locale: string;
  target_locale: string;
  source_rtl: boolean;
  target_rtl: boolean;
  workflow_status: DocumentWorkflowStatus;
  source_artifact_id: string;
  source_sha256: string;
  source_verified: boolean;
  bbox_coordinate_space: string;
  output_tier: {
    export_format: "pdf_translated_docx" | string;
    canonical_extension: ".docx" | string;
    label: string;
    honest_framing: string;
  };
  extraction_summary: {
    extraction_mode: PdfExtractionMode | string;
    overall_provenance: PdfExtractionProvenance | string;
    page_count: number;
    native_pages_count: number;
    ocr_pages_count: number;
    hybrid_pages_count: number;
    unreadable_pages_count: number;
    duplicate_suppressed_pages_count: number;
    ocr_confidence_mean: number | null;
    total_segments: number;
    total_words: number;
  };
  ocr_capabilities: OcrWorkerCapabilitiesDto;
  warnings: string[];
  pages: PdfDocumentPageStateDto[];
}

export interface ReprocessPdfOcrResponse {
  status: "reprocessed" | "idempotent_replay";
  previous_document_id?: string;
  previous_version_number?: number;
  carried_over_segments?: number;
  carried_over_confirmed?: number;
  document: DocumentSummary;
}

export interface VerifiedDocumentPreview {
  document_id: string;
  source_file_version_id: string;
  version_number: number;
  filename: string;
  format?: NativeDocumentFormat | string;
  workflow_status: DocumentWorkflowStatus;
  source_locale: string;
  target_locale: string;
  source_rtl: boolean;
  target_rtl: boolean;
  fidelity_tier: number;
  fidelity_label: string;
  visual_preview_capability?: VisualFormatCapabilityDto;
  artifact_verification: {
    verified: boolean;
    artifact_id: string;
    original_filename: string;
    sha256: string;
    size_bytes: number;
    media_type: string;
    part_inventory: Array<{
      part_name: string;
      content_type?: string;
      role?: string;
      translatable?: boolean;
    }>;
  };
  summary: {
    total_blocks: number;
    total_segments: number;
    translated_segments: number;
    confirmed_segments: number;
    blocking_qa_segments: number;
    completion_pct: number;
  };
  blocks: VerifiedPreviewBlock[];
}

export interface DocumentQaSummary {
  document_id: string;
  total_open_errors: number;
  total_open_warnings: number;
  export_ready: boolean;
  findings: Array<{
    id: string;
    segment_id: string;
    segment_ordinal: number;
    rule_id: string;
    severity: "error" | "warning" | "info";
    category: string;
    message: string;
    status: "open" | "overridden";
    can_override: boolean;
    overridden_reason: string | null;
  }>;
}

export interface ExportDocxResponse {
  export_format?: NativeDocumentFormat | string;
  export_artifact_id: string;
  export_filename: string;
  sha256?: string;
  export_sha256?: string;
  download_url: string;
  validation: {
    valid?: boolean;
    zip_valid?: boolean;
    xml_parts_checked?: number;
    checked_xml_parts?: number;
    segments_reconstructed?: number;
    untranslated_fallback_segments?: number;
    warnings?: string[];
  };
}

export interface ExportDeliveryItem {
  id: string;
  document_id: string;
  project_id: string;
  artifact_id: string;
  export_format: NativeDocumentFormat | "xliff12" | string;
  filename: string;
  sha256: string;
  size_bytes: number;
  exported_by?: string | null;
  exported_by_name: string;
  qa_errors_count: number;
  qa_warnings_count: number;
  validation: Record<string, unknown>;
  notes: string;
  download_url: string;
  created_at: string | null;
}

export interface TmResource {
  id: string;
  name: string;
  description: string;
  source_locale: string;
  target_locale: string;
  is_writable: boolean;
  entry_count: number;
  linked_projects?: Array<{ id: string; name: string }>;
  created_at?: string | null;
}

export interface TmEntryItem {
  id: string;
  source_locale: string;
  target_locale: string;
  source_text: string;
  target_text: string;
  source_plain: string;
  target_plain: string;
  status: string;
  origin: string;
  usage_count: number;
  updated_at: string | null;
}

export interface TermbaseResource {
  id: string;
  name: string;
  description: string;
  concept_count: number;
}

export interface TermConceptItem {
  id: string;
  domain: string;
  definition: string;
  terms: Array<{
    id: string;
    locale: string;
    term_text: string;
    status: "preferred" | "admitted" | "forbidden";
    part_of_speech?: string;
    note: string;
  }>;
}

export interface DashboardData {
  kpis: {
    active_projects_count: number;
    archived_projects_count: number;
    active_documents_count: number;
    my_assigned_documents_count: number;
    pending_reviews_count: number;
    overdue_documents_count: number;
    total_segments: number;
    confirmed_segments: number;
    total_words: number;
    confirmed_words: number;
    overall_completion_pct: number;
    open_qa_errors: number;
    open_qa_warnings: number;
  };
  recent_projects: ProjectSummary[];
  recent_documents: DocumentSummary[];
  recent_activity: AuditEventItem[];
}

export interface QaOverviewResponse {
  summary: {
    open_errors: number;
    open_warnings: number;
    overridden_count: number;
    by_rule: Record<string, number>;
  };
  findings: Array<{
    id: string;
    project_id: string;
    project_name: string;
    document_id: string;
    filename: string;
    segment_id: string;
    segment_ordinal: number;
    source_plain: string;
    target_plain: string;
    rule_id: string;
    severity: "error" | "warning" | "info";
    scope: string;
    message: string;
    status: "open" | "overridden";
    can_override: boolean;
    overridden_reason: string | null;
  }>;
}

export interface ReportsSummaryResponse {
  metric_definitions: {
    word_count_method: string;
    completion_pct_method: string;
  };
  projects: ProjectSummary[];
  team_workload: Array<{
    user_id: string;
    display_name: string;
    role: UserRole;
    job_title: string;
    assigned_translation_docs: number;
    assigned_review_docs: number;
    assigned_words: number;
    revisions_authored: number;
  }>;
  resources: {
    translation_memories: number;
    tm_entries: number;
    termbases: number;
    terms: number;
    exported_deliverables: number;
  };
}

export interface AdminDiagnosticsResponse {
  status: string;
  app_version: string;
  environment: string;
  database_dialect: string;
  storage_backend?: string;
  serverless_ephemeral: boolean;
  persist_artifacts_in_db: boolean;
  artifact_integrity: {
    total_registered: number;
    sampled_count?: number;
    verified_sha256_ok: number;
    remote_head_ok?: number;
    verification_mode?: string;
    issues: Array<{ artifact_id: string; kind: string; error_code: string }>;
  };
  job_states: Record<string, number>;
  security_limits: Record<string, number>;
  operational_warnings: string[];
}

export interface GlobalSearchResults {
  query: string;
  projects: Array<{ id: string; name: string; status: string; locale_pair: string }>;
  documents: Array<{
    document_id: string;
    project_id: string;
    project_name: string;
    filename: string;
    version_number: number;
    locale_pair: string;
  }>;
  segments: Array<{
    segment_id: string;
    ordinal: number;
    document_id: string;
    project_id: string;
    filename: string;
    source_plain: string;
    target_plain: string;
  }>;
  tm_entries: Array<{
    id: string;
    tm_id: string;
    source_plain: string;
    target_plain: string;
    locale_pair: string;
  }>;
  terms: Array<{
    id: string;
    termbase_id: string;
    term_text: string;
    locale: string;
    status: string;
  }>;
}

export interface ApiDiagnosticErrorPayload {
  error_code: string;
  stage: string;
  message: string;
  recovery_hint?: string | null;
  details?: Record<string, unknown>;
  diagnostics?: Record<string, unknown>;
}

export class ApiClientError extends Error {
  public readonly status: number;
  public readonly errorCode: string;
  public readonly stage: string;
  public readonly recoveryHint: string | null;
  public readonly details: Record<string, unknown>;

  constructor(status: number, payload: Partial<ApiDiagnosticErrorPayload>, fallbackMsg: string) {
    super(payload.message || fallbackMsg);
    this.name = "ApiClientError";
    this.status = status;
    this.errorCode = payload.error_code || `HTTP_${status}`;
    this.stage = payload.stage || "request";
    this.recoveryHint = payload.recovery_hint || null;
    this.details = payload.details || payload.diagnostics || {};
  }
}

/* ── Release 2 Increment 3: Delivery Management, Client Handover & Lifecycle ── */

export type DeliveryPackageStatus =
  | "prepared"
  | "ready"
  | "delivered"
  | "acknowledged"
  | "revised";

export interface DocumentLifecycleSummaryDto {
  stage: string;
  translation_completed: boolean;
  review_completed: boolean;
  is_approved: boolean;
  approved_revision_no: number;
  approved_decision_id: string | null;
  approved_at: string | null;
  is_delivered: boolean;
  delivered_revision_no: number;
  delivered_at: string | null;
  is_acknowledged: boolean;
  acknowledged_at: string | null;
  in_revision_cycle: boolean;
  eligible_for_delivery: boolean;
}

export interface DeliveryPackageItemDto {
  id: string;
  item_kind: "deliverable" | "xliff" | "supporting";
  document_id: string | null;
  source_file_version_id: string | null;
  approval_decision_id: string | null;
  artifact_id: string;
  logical_filename: string;
  deliverable_filename: string;
  archive_member_path: string;
  file_format: string;
  source_locale: string;
  target_locale: string;
  version_number: number;
  approved_revision_no: number;
  approved_content_sha256: string;
  approved_by_name: string;
  approved_at: string | null;
  total_segments: number;
  total_words: number;
  sha256: string;
  size_bytes: number;
  download_url: string;
}

export interface DeliveryLifecycleEventDto {
  id: string;
  event_type: string;
  from_state: string;
  to_state: string;
  actor_name: string;
  actor_role: string;
  client_visible?: boolean;
  summary: string;
  metadata?: Record<string, unknown>;
  created_at: string | null;
}

export interface DeliveryPackageDto {
  id: string;
  project_id: string;
  project_name: string;
  delivery_ref: string;
  revision_number: number;
  title: string;
  status: DeliveryPackageStatus;
  source_locale: string;
  target_locale: string;
  client_name: string;
  recipient: {
    user_id: string | null;
    name: string;
    email: string;
    organisation: string;
  };
  delivery_notes: string;
  internal_notes: string;
  include_xliff: boolean;
  document_count: number;
  total_words: number;
  package_artifact_id: string | null;
  package_filename: string;
  package_sha256: string;
  package_size_bytes: number;
  download_url: string | null;
  manifest_url: string;
  supersedes_package_id: string | null;
  supersedes_delivery_ref?: string | null;
  superseded_by_package_id: string | null;
  superseded_by_delivery_ref?: string | null;
  revision_reason: string;
  created_by_id: string | null;
  created_by_name: string;
  prepared_at: string | null;
  ready_at: string | null;
  ready_by_name: string | null;
  delivered_at: string | null;
  delivered_by_name: string | null;
  acknowledged_at: string | null;
  acknowledged_by_name: string | null;
  acknowledgement_note: string;
  revised_at: string | null;
  updated_at: string | null;
  items: DeliveryPackageItemDto[];
  manifest?: Record<string, unknown>;
  events?: DeliveryLifecycleEventDto[];
}

export interface ClientHandoverDeliverableDto {
  id: string;
  item_kind: "deliverable" | "xliff";
  original_filename: string;
  deliverable_filename: string;
  file_format: string;
  source_locale: string;
  target_locale: string;
  version_number: number;
  approved_revision_no: number;
  total_words: number;
  sha256: string;
  size_bytes: number;
  download_url: string | null;
}

export interface ClientHandoverSupportingFileDto {
  id: string;
  filename: string;
  file_format: string;
  sha256: string;
  size_bytes: number;
  download_url: string | null;
}

export interface ClientHandoverPackageDto {
  id: string;
  delivery_ref: string;
  revision_number: number;
  title: string;
  status: DeliveryPackageStatus;
  handover_category: "pending" | "completed";
  project_id: string;
  project_name: string;
  client_name: string;
  source_locale: string;
  target_locale: string;
  recipient_name: string;
  recipient_organisation: string;
  delivery_notes: string;
  document_count: number;
  total_words: number;
  package_filename: string | null;
  package_sha256: string | null;
  package_size_bytes: number;
  download_url: string | null;
  manifest_url: string | null;
  supersedes_delivery_ref?: string | null;
  superseded_by_delivery_ref?: string | null;
  revision_reason: string;
  ready_at: string | null;
  delivered_at: string | null;
  acknowledged_at: string | null;
  acknowledged_by_name: string | null;
  acknowledgement_note: string;
  revised_at: string | null;
  can_acknowledge: boolean;
  /** Schema version of the stored delivery manifest ("1.0" for pre-Phase-14 packages). */
  manifest_schema_version?: string;
  /** True when the stored manifest carries a schema-1.1 evidence summary. */
  evidence_available?: boolean;
  /** Read-only evidence endpoint, or null while the package is not yet released. */
  evidence_url?: string | null;
  deliverables: ClientHandoverDeliverableDto[];
  supporting_files: ClientHandoverSupportingFileDto[];
  timeline?: Array<{
    id: string;
    event_type: string;
    to_state: string;
    summary: string;
    created_at: string | null;
  }>;
}

/* ── Phase 14: delivery verification evidence (read-only, sanitized) ─────── */

export type EvidenceStatus = "passed" | "failed" | "warning" | "skipped" | "unavailable";

export interface DeliveryEvidenceCheck {
  id: string;
  category: string;
  label: string;
  status: EvidenceStatus;
  summary: string;
  /** Persisted fields this check was derived from (absent when nothing was recorded). */
  recorded_in?: string[];
  observations?: Record<string, unknown>;
}

export interface DeliveryEvidenceCategory {
  id: string;
  label: string;
  description: string;
  status: EvidenceStatus;
  checks: string[];
  counts: DeliveryEvidenceCounts;
}

export interface DeliveryEvidenceCounts {
  total: number;
  passed: number;
  failed: number;
  warning: number;
  skipped: number;
  unavailable: number;
}

export interface DeliveryEvidenceBlock {
  evidence_schema_version: string;
  status: EvidenceStatus;
  available: boolean;
  reason_code: string | null;
  reason: string | null;
  counts: DeliveryEvidenceCounts;
  categories: DeliveryEvidenceCategory[];
  checks: DeliveryEvidenceCheck[];
  characteristics: Record<string, unknown>;
  provenance?: {
    source: string;
    recorded_at: string | null;
    export_format?: string | null;
  };
}

export interface DeliveryEvidenceDocument {
  deliverable_id: string;
  document_name: string;
  deliverable_filename: string;
  file_format: string;
  source_locale: string;
  target_locale: string;
  sha256: string;
  size_bytes: number;
  approved_revision_no: number;
  evidence: DeliveryEvidenceBlock;
}

export interface DeliveryEvidenceResponse {
  delivery_ref: string;
  revision_number: number;
  title: string;
  status: DeliveryPackageStatus;
  project_name: string;
  source_locale: string;
  target_locale: string;
  delivered_at: string | null;
  acknowledged_at: string | null;
  manifest_schema_version: string;
  evidence_schema_version: string;
  overall_status: EvidenceStatus;
  summary: DeliveryEvidenceCounts & {
    evidence_schema_version: string;
    overall_status: EvidenceStatus;
    documents_total: number;
    documents_with_evidence: number;
    documents_without_evidence: number;
  };
  package: {
    filename: string | null;
    sha256: string | null;
    size_bytes: number;
    checks: DeliveryEvidenceCheck[];
  };
  documents: DeliveryEvidenceDocument[];
  notes: string[];
  /** Phase 16 — signed delivery evidence. Additive: everything above is unchanged. */
  attestation: DeliveryAttestationBlock;
  read_only: boolean;
}

/* ── Phase 16: signed delivery attestations (read-only, sanitized) ───────── */

/**
 * Server-derived signature state.
 *
 * ``verified`` means the platform re-verified the stored bytes against its own trusted key on this
 * request — never merely that an attestation file exists. ``untrusted_key`` means the document
 * names a signing key this installation does not trust; ``failed`` means verification ran and
 * did not succeed.
 */
export type DeliveryAttestationStatus = "verified" | "failed" | "untrusted_key" | "unavailable";

export interface DeliveryAttestationBlock {
  available: boolean;
  signature_status: DeliveryAttestationStatus;
  reason_code: string;
  reason: string;
  algorithm: string;
  attestation_schema_version: string;
  attestation_path: string;
  issuer?: string;
  key_id?: string;
  attested_at?: string;
  bound_delivery_ref?: string;
  bound_revision_number?: number;
  bound_package_id?: string;
  manifest_sha256?: string;
  manifest_schema_version?: string;
  signed_member_count?: number;
  signed_total_size_bytes?: number;
  stored_attestation_sha256?: string;
  stored_attestation_size_bytes?: number;
  download_url: string | null;
  public_key_url: string | null;
  verification_steps: string[];
}

export interface DeliveryAttestationPublicKeyResponse {
  available: boolean;
  reason_code: string;
  reason: string;
  delivery_ref?: string;
  revision_number?: number;
  keys: Array<{
    key_id: string;
    algorithm: string;
    public_key_b64: string;
    status: "active" | "historical";
    issuer?: string;
    attestation_sha256?: string;
  }>;
  registry?: { keys: Array<{ key_id: string; algorithm: string; public_key_b64: string }> };
  trust_notice?: string;
}

export interface ClientHandoverListResponse {
  summary: {
    total: number;
    pending_handover: number;
    awaiting_acknowledgement: number;
    acknowledged: number;
  };
  items: ClientHandoverPackageDto[];
}

export interface ProjectClientAccessResponse {
  project_id: string;
  memberships: Array<{
    user_id: string;
    display_name: string;
    email: string;
    can_acknowledge: boolean;
    created_at: string | null;
  }>;
  available_client_users: Array<{
    id: string;
    display_name: string;
    email: string;
    job_title: string;
  }>;
}

export interface DocumentLifecycleResponse {
  document: DocumentSummary;
  current_content_sha256: string;
  segment_revision_summary: {
    segment_count: number;
    head_revision_sum: number;
  };
  approval_is_current: boolean;
  needs_reapproval: boolean;
  versions: Array<{
    source_file_version_id: string;
    document_id: string | null;
    version_number: number;
    state: string;
    workflow_status: string;
    approved_revision_no: number;
    approved_by_name: string | null;
    approved_at: string | null;
    delivered_revision_no: number;
    delivered_at: string | null;
    acknowledged_at: string | null;
    created_at: string | null;
  }>;
  approval_history: Array<{
    id: string;
    decision: string;
    from_workflow_status: string;
    to_workflow_status: string;
    approved_revision_no: number;
    content_sha256: string;
    reviewer_name: string;
    reason: string;
    reviewed_segments: number;
    total_segments: number;
    created_at: string | null;
  }>;
  deliveries: Array<{
    package_id: string;
    delivery_ref: string;
    revision_number: number;
    package_status: DeliveryPackageStatus;
    version_number: number;
    approved_revision_no: number;
    approved_content_sha256: string;
    deliverable_filename: string;
    sha256: string;
    prepared_at: string | null;
    delivered_at: string | null;
    acknowledged_at: string | null;
    acknowledged_by_name: string | null;
  }>;
  lifecycle_events: DeliveryLifecycleEventDto[];
}

export interface DeliveryOperationsReportResponse {
  kpis: {
    total_packages: number;
    pending_deliveries: number;
    completed_deliveries: number;
    awaiting_acknowledgement: number;
    acknowledged_deliveries: number;
    revised_deliveries: number;
    approved_undelivered_documents: number;
    avg_upload_to_delivery_hours: number | null;
    avg_delivery_to_ack_hours: number | null;
  };
  project_handover_progress: Array<{
    project_id: string;
    project_name: string;
    client_name: string;
    source_locale: string;
    target_locale: string;
    ready_documents: number;
    approved_documents: number;
    delivered_documents: number;
    acknowledged_documents: number;
    approved_undelivered_documents: number;
    handover_completion_pct: number;
  }>;
  packages: Array<{
    id: string;
    delivery_ref: string;
    revision_number: number;
    title: string;
    status: DeliveryPackageStatus;
    project_id: string;
    project_name: string;
    client_name: string;
    source_locale: string;
    target_locale: string;
    recipient_name: string;
    recipient_email: string;
    document_count: number;
    total_words: number;
    created_by_name: string;
    delivered_by_name: string | null;
    prepared_at: string | null;
    ready_at: string | null;
    delivered_at: string | null;
    acknowledged_at: string | null;
    acknowledged_by_name: string | null;
  }>;
  document_audit_trail: Array<{
    item_id: string;
    package_id: string;
    delivery_ref: string;
    package_status: DeliveryPackageStatus;
    project_id: string;
    project_name: string;
    client_name: string;
    document_id: string | null;
    filename: string;
    deliverable_filename: string;
    source_locale: string;
    target_locale: string;
    version_number: number;
    approved_revision_no: number;
    approved_by_name: string;
    approved_at: string | null;
    sha256: string;
    total_words: number;
    delivered_at: string | null;
    acknowledged_at: string | null;
    acknowledged_by_name: string | null;
  }>;
}


// ── Phase 5 — Enterprise MT/LLM Gateway ───────────────────────────────────────

export interface MtProviderHealthDto {
  provider_id: string;
  status: string; // healthy | degraded | unavailable | disabled | not_probed
  detail: string;
  latency_ms: number;
  checked_at: string | null;
}

export interface MtLanguagePairDto {
  source: string;
  target: string;
}

export interface MtProviderDto {
  provider_id: string;
  display_name: string;
  kind: string;
  models: string[];
  supported_pairs: "any" | MtLanguagePairDto[];
  supports_batch: boolean;
  supports_usage_metadata: boolean;
  requires_network: boolean;
  enabled: boolean;
  configured: boolean;
  detail: string;
  health: MtProviderHealthDto;
}

export interface MtProvidersResponse {
  default_provider: string;
  fallback_providers: string[];
  rate_limit_per_minute: number;
  max_batch_segments: number;
  max_text_chars: number;
  providers: MtProviderDto[];
}

export interface MtSuggestionDto {
  text: string;
  origin: "mt";
  provider_id: string;
  model_id: string;
  fallback_from: string | null;
  source_locale: string;
  target_locale: string;
}

export interface MtUsageSummaryDto {
  latency_ms: number;
  input_tokens: number | null;
  output_tokens: number | null;
  char_count: number;
  protected_tags?: number;
  protected_placeholders?: number;
}

export interface MtTranslateResponse {
  segment_id: string;
  correlation_id: string;
  cached: boolean;
  suggestion: MtSuggestionDto;
  usage: MtUsageSummaryDto;
}

export interface MtBatchItemDto {
  segment_id: string;
  ordinal: number;
  status: "suggested" | "applied" | "skipped" | "failed";
  provider_id?: string;
  model_id?: string;
  fallback_from?: string | null;
  target_text?: string;
  based_on_revision_no?: number;
  error_code?: string;
  error_message?: string;
}

export interface MtBatchResponse {
  correlation_id: string;
  document_id: string;
  mode: "suggest" | "apply_drafts";
  provider_id: string;
  model_id: string | null;
  counts: {
    selected: number;
    examined: number;
    succeeded: number;
    applied: number;
    suggested: number;
    skipped: number;
    failed: number;
  };
  items: MtBatchItemDto[];
  usage: {
    segments: number;
    char_count: number;
    latency_ms_total: number;
    input_tokens: number | null;
    output_tokens: number | null;
  };
}

export interface ProjectMtConfigDto {
  project_id: string;
  provider_id: string | null;
  model_id: string | null;
  enabled: boolean;
  default_provider: string;
  available_providers: string[];
}

/* ── Phase 17: Enterprise Workflow Orchestration ──────────────────────────── */

export type WorkflowStageType =
  | "preparation"
  | "translation"
  | "review"
  | "qa"
  | "approval"
  | "handover"
  | "custom";

export type WorkflowCompletionCriterion =
  | "manual"
  | "all_segments_translated"
  | "all_segments_reviewed"
  | "no_blocking_qa"
  | "documents_approved"
  | "delivery_released";

export type WorkflowInstanceStatus =
  | "active"
  | "paused"
  | "blocked"
  | "completed"
  | "cancelled";

export type WorkflowExecutionStatus =
  | "pending"
  | "active"
  | "completed"
  | "skipped"
  | "returned"
  | "not_started";

export type WorkflowSlaState =
  | "on_track"
  | "warning"
  | "overdue"
  | "met"
  | "missed"
  | "not_applicable";

export type WorkflowTransitionAction =
  | "advance"
  | "return"
  | "skip"
  | "pause"
  | "resume"
  | "block"
  | "cancel";

export interface WorkflowStageDefinitionDto {
  stage_key: string;
  display_name: string;
  stage_type: WorkflowStageType;
  sequence: number;
  completion_criteria: WorkflowCompletionCriterion;
  completion_criteria_label?: string;
  is_mandatory: boolean;
  allow_skip: boolean;
  responsible_roles: string[];
  predecessor_keys: string[];
  rework_target_key?: string | null;
  sla_target_minutes?: number | null;
  instructions?: string;
  skip_authorized_roles?: string[];
  sla_warning_pct?: number;
}

export interface WorkflowTemplateSummary {
  id: string;
  template_key: string;
  name: string;
  description: string;
  state: "active" | "archived";
  is_default: boolean;
  archived_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  version_count: number;
  draft_version_count: number;
  published_version_count: number;
  latest_published_version_id?: string | null;
  latest_published_version_number?: number | null;
  latest_version_id?: string | null;
  latest_version_status?: "draft" | "published" | "archived" | null;
  live_instance_count: number;
  total_instance_count: number;
}

export interface WorkflowTemplateVersionSummary {
  id: string;
  template_id: string;
  version_number: number;
  status: "draft" | "published" | "archived";
  stage_count: number;
  definition_sha256: string;
  change_note: string;
  validation_problems: string[];
  published_at?: string | null;
  published_by_id?: string | null;
  archived_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  definition?: WorkflowStageDefinitionDto[];
}

export interface WorkflowSlaPolicyDto {
  id: string;
  policy_key: string;
  name: string;
  target_minutes: number;
  warning_threshold_pct: number;
  description: string;
  is_active: boolean;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface WorkflowTemplateListResponse {
  items: WorkflowTemplateSummary[];
  pagination: PaginationDto;
}

export interface WorkflowTemplateDetailResponse {
  template: WorkflowTemplateSummary;
  versions: WorkflowTemplateVersionSummary[];
  sla_policies: WorkflowSlaPolicyDto[];
}

export interface WorkflowExecutionDto {
  id: string;
  stage_key: string;
  stage_sequence: number;
  attempt: number;
  status: WorkflowExecutionStatus;
  display_name: string;
  stage_type: WorkflowStageType;
  responsible_roles: string[];
  completion_criteria: WorkflowCompletionCriterion;
  is_mandatory: boolean;
  allow_skip: boolean;
  instructions: string;
  assignee_id?: string | null;
  assignee_name?: string | null;
  assigned_by_id?: string | null;
  entered_at?: string | null;
  completed_at?: string | null;
  completed_by_id?: string | null;
  completed_by_name?: string | null;
  due_at?: string | null;
  sla_target_minutes?: number | null;
  sla_warning_pct: number;
  sla_state: WorkflowSlaState;
  elapsed_seconds: number;
  paused_seconds: number;
  override_count: number;
  skipped_by_id?: string | null;
  skip_reason: string;
  returned_at?: string | null;
  return_reason: string;
  /** Phase 18 — which clock the stage's SLA was measured on, frozen at stage entry. */
  sla_mode?: SlaMode;
  sla_timezone?: string | null;
  sla_calendar_id?: string | null;
  sla_calendar_version_id?: string | null;
  sla_warning_at?: string | null;
  /** Working seconds of completed pauses, accumulated against the pinned calendar version. */
  sla_paused_business_seconds?: number;
  /** Full explainable evaluation (business minutes, calendar version, pause credit, due/warning). */
  sla_explanation?: SlaEvaluationDto | null;
}

export interface WorkflowCompletionGate {
  criterion: WorkflowCompletionCriterion | null;
  satisfied: boolean;
  reasons: string[];
  evidence: Record<string, number>;
}

export interface WorkflowInstanceDto {
  id: string;
  project_id: string;
  project_name?: string | null;
  template_id: string;
  template_name?: string | null;
  template_key?: string | null;
  template_version_id: string;
  template_version_number: number;
  definition_sha256: string;
  status: WorkflowInstanceStatus;
  current_stage_key: string;
  current_stage: WorkflowExecutionDto & { status: WorkflowExecutionStatus };
  revision: number;
  rework_count: number;
  paused_reason: string;
  blocked_reason: string;
  cancelled_reason: string;
  paused_at?: string | null;
  paused_total_seconds: number;
  started_at?: string | null;
  due_at?: string | null;
  completed_at?: string | null;
  cancelled_at?: string | null;
  is_live: boolean;
  stages: WorkflowStageDefinitionDto[];
  executions: WorkflowExecutionDto[];
  completion_gate: WorkflowCompletionGate;
  predecessors: Array<{ stage_key: string; satisfied: boolean }>;
  updated_at?: string | null;
}

export interface WorkflowProjectResponse {
  project_id: string;
  project_name: string;
  project_status: string;
  live_instance: WorkflowInstanceDto | null;
  history: Array<{
    id: string;
    status: WorkflowInstanceStatus;
    template_version_number: number;
    current_stage_key: string;
    started_at?: string | null;
    completed_at?: string | null;
    cancelled_at?: string | null;
    rework_count: number;
  }>;
}

export interface WorkflowHistoryEntry {
  kind: "transition" | "assignment";
  id: string;
  action: string;
  stage_key?: string | null;
  from_stage_key?: string | null;
  to_stage_key?: string | null;
  from_status?: string;
  to_status?: string;
  previous_assignee_id?: string | null;
  previous_assignee_name?: string | null;
  assignee_id?: string | null;
  assignee_name?: string | null;
  actor_id?: string | null;
  actor_name?: string;
  actor_role?: string;
  reason: string;
  revision_before?: number;
  revision_after?: number;
  created_at?: string | null;
}

export interface WorkflowHistoryResponse {
  instance_id: string;
  items: WorkflowHistoryEntry[];
  pagination: PaginationDto;
}

export interface WorkflowDashboardItem {
  instance_id: string;
  project_id: string;
  project_name?: string | null;
  template_name?: string | null;
  template_version_number: number;
  status: WorkflowInstanceStatus;
  stage_key: string;
  stage_name: string;
  stage_type: WorkflowStageType;
  stage_status: WorkflowExecutionStatus;
  assignee_id?: string | null;
  assignee_name?: string | null;
  is_unassigned: boolean;
  sla_state: WorkflowSlaState;
  due_at?: string | null;
  entered_at?: string | null;
  elapsed_seconds: number;
  rework_count: number;
  blocked_reason: string;
  paused_reason: string;
  revision: number;
  updated_at?: string | null;
  sla_mode?: SlaMode;
  sla_timezone?: string | null;
  sla_calendar_id?: string | null;
  sla_warning_at?: string | null;
  sla_elapsed_business_minutes?: number | null;
  sla_remaining_business_minutes?: number | null;
}

export interface WorkflowDashboardResponse {
  generated_at?: string | null;
  scope: string;
  kpis: {
    live_instance_count: number;
    active_count: number;
    paused_count: number;
    blocked_count: number;
    overdue_count: number;
    warning_count: number;
    unassigned_count: number;
    rework_total: number;
    completed_stage_count: number;
    business_hours_sla_count?: number;
    wall_clock_sla_count?: number;
    escalations_open?: number;
    escalations_unacknowledged?: number;
  };
  sla?: SlaDashboardSummaryDto;
  by_status: Record<string, number>;
  by_stage: Record<string, number>;
  by_stage_type: Record<string, number>;
  items: WorkflowDashboardItem[];
  workload: Array<{
    assignee_id?: string | null;
    assignee_name: string;
    active_count: number;
    overdue_count: number;
    warning_count: number;
  }>;
  stage_throughput: Array<{
    stage_key: string;
    completed_count: number;
    total_elapsed_seconds: number;
    missed_count: number;
    average_elapsed_seconds: number;
  }>;
  throughput_window_days: number;
  truncated: boolean;
  pagination: PaginationDto;
  limitations: string[];
}

export interface WorkflowMyTasksResponse {
  items: Array<{
    instance_id: string;
    project_id: string;
    project_name?: string | null;
    stage_key: string;
    stage_name: string;
    stage_type: WorkflowStageType;
    execution_status: WorkflowExecutionStatus;
    instance_status: WorkflowInstanceStatus;
    can_advance_roles: string[];
    sla_state: WorkflowSlaState;
    due_at?: string | null;
    revision: number;
    updated_at?: string | null;
  }>;
  pagination: PaginationDto;
}

export interface WorkflowEligibleAssignee {
  id: string;
  display_name: string;
  role: string;
}

export interface WorkflowStageInput {
  stage_key: string;
  display_name: string;
  stage_type: WorkflowStageType;
  sequence: number;
  responsible_roles: string[];
  predecessor_keys?: string[];
  completion_criteria?: WorkflowCompletionCriterion;
  is_mandatory?: boolean;
  allow_skip?: boolean;
  skip_authorized_roles?: string[];
  sla_target_minutes?: number | null;
  sla_warning_pct?: number;
  rework_target_key?: string | null;
  instructions?: string;
}

/** Shared pagination envelope used by Phase 17 list endpoints. */
export interface PaginationDto {
  page: number;
  page_size: number;
  total: number;
  total_pages: number;
}

/* ═══════════════════════════════════════════════════════════════════════════
   Phase 18 — business calendars, SLA evaluation, escalation governance
   ═══════════════════════════════════════════════════════════════════════════ */

/**
 * Which clock a stage attempt's SLA is measured on. `wall_clock` is the Phase 17 behaviour and is
 * what every historical execution keeps; `business_hours` only applies when a published calendar was
 * resolved at stage entry.
 */
export type SlaMode = "wall_clock" | "business_hours";

export type BusinessCalendarState = "active" | "archived";
export type BusinessCalendarVersionStatus = "draft" | "published" | "archived";

export interface BusinessCalendarIntervalInput {
  start: string;
  end: string;
}

export interface BusinessCalendarDefinitionInput {
  timezone: string;
  weekdays: Partial<
    Record<"mon" | "tue" | "wed" | "thu" | "fri" | "sat" | "sun", { intervals: BusinessCalendarIntervalInput[] }>
  >;
  holidays?: string[];
  exceptions?: Array<{
    date: string;
    intervals: BusinessCalendarIntervalInput[];
    name?: string;
    is_working?: boolean;
  }>;
}

/** What `CalendarDefinition.describe()` reports for a published version. */
export interface BusinessCalendarSummaryDto {
  timezone: string;
  weekly_working_minutes: number;
  working_weekdays: string[];
  holiday_count: number;
  working_exception_count: number;
}

export interface BusinessCalendarVersionDto {
  id: string;
  calendar_id: string;
  version_number: number;
  status: BusinessCalendarVersionStatus;
  timezone: string;
  definition_sha256: string;
  change_note: string;
  validation_problems: string[];
  summary?: BusinessCalendarSummaryDto;
  definition?: BusinessCalendarDefinitionInput | Record<string, unknown>;
  published_at?: string | null;
  published_by_id?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface BusinessCalendarAssignmentsDto {
  template_id: string;
  template_name?: string | null;
  calendar_version_id: string;
  calendar_version_number?: number | null;
  reason?: string;
  created_at?: string | null;
}

export interface BusinessCalendarDto {
  id: string;
  calendar_key: string;
  name: string;
  description: string;
  state: BusinessCalendarState;
  is_org_default: boolean;
  revision: number;
  current_published_version_id?: string | null;
  timezone?: string | null;
  published_version_number?: number | null;
  draft_version_id?: string | null;
  has_unpublished_changes: boolean;
  summary?: BusinessCalendarSummaryDto;
  versions?: BusinessCalendarVersionDto[];
  assignments?: BusinessCalendarAssignmentsDto[];
  created_at?: string | null;
  updated_at?: string | null;
}

export interface BusinessCalendarListResponse {
  items: BusinessCalendarDto[];
  pagination: PaginationDto;
}

/** The explicit starter calendar: Monday-Friday 09:00-17:00 UTC, never applied implicitly. */
export interface BusinessCalendarReferenceResponse {
  reference_calendar: BusinessCalendarDefinitionInput;
  note: string;
}

export interface SlaCalendarExplanationDto {
  id?: string | null;
  version_id?: string | null;
  definition_sha256?: string | null;
  timezone?: string | null;
}

/**
 * Pause credit actually applied to one evaluation. `mode` says which unit the credit is measured in:
 * business attempts credit only working-time overlap of a pause (weekends, holidays and closed hours
 * contribute nothing) and extend the business-time budget; wall-clock attempts credit the Phase 17
 * wall-clock total. `is_paused` is true while the instance is paused and `ongoing_*` covers the
 * still-open interval up to `evaluated_at`.
 */
export interface SlaPauseCreditDto {
  is_paused: boolean;
  started_at?: string | null;
  mode: "business_seconds" | "wall_clock_seconds";
  completed_wall_clock_seconds: number;
  completed_business_seconds: number;
  ongoing_wall_clock_seconds: number;
  ongoing_business_seconds: number;
  credited_seconds: number;
  credited_business_minutes?: number | null;
  calendar_version_id?: string | null;
  applied_to: string;
  explain: string;
}

export interface SlaEvaluationDto {
  state: WorkflowSlaState;
  mode: SlaMode;
  requested_mode: SlaMode;
  is_business_hours: boolean;
  degraded: boolean;
  degraded_reason?: string | null;
  timezone?: string | null;
  calendar_version_number?: number | null;
  calendar?: SlaCalendarExplanationDto | null;
  target_minutes?: number | null;
  warning_pct: number;
  budget_business_minutes?: number | null;
  elapsed_business_minutes?: number | null;
  remaining_business_minutes?: number | null;
  overdue_business_minutes?: number | null;
  elapsed_seconds: number;
  paused_adjustment_seconds: number;
  paused_adjustment_mode: string;
  pause_credit?: SlaPauseCreditDto | null;
  sla_paused_business_seconds?: number;
  due_at?: string | null;
  warning_at?: string | null;
  evaluated_at: string;
  explain: string;
  [key: string]: unknown;
}

export type EscalationTrigger = "warning" | "overdue" | "overdue_extension";
export type EscalationSeverity = "info" | "low" | "medium" | "high" | "critical";
export type EscalationState = "open" | "acknowledged" | "resolved" | "suppressed";
export type EscalationRecipientStrategy =
  | "assignee"
  | "project_manager"
  | "org_admins"
  | "roles"
  | "users";

export interface EscalationRuleInput {
  trigger: EscalationTrigger;
  level: number;
  severity: EscalationSeverity;
  recipient_strategy: EscalationRecipientStrategy;
  offset_minutes?: number;
  roles?: string[];
  user_ids?: string[];
  is_active?: boolean;
  label?: string;
}

export interface EscalationPolicyDefinitionInput {
  rules: EscalationRuleInput[];
  notes?: string;
}

export interface EscalationPolicyVersionDto {
  id: string;
  policy_id: string;
  version_number: number;
  status: BusinessCalendarVersionStatus;
  definition_sha256: string;
  change_note: string;
  validation_problems: string[];
  definition: EscalationPolicyDefinitionInput;
  published_at?: string | null;
  created_at?: string | null;
}

export interface EscalationPolicyDto {
  id: string;
  policy_key: string;
  name: string;
  description: string;
  state: BusinessCalendarState;
  is_org_default: boolean;
  revision: number;
  current_published_version_id?: string | null;
  published_version_number?: number | null;
  draft_version_id?: string | null;
  has_unpublished_changes: boolean;
  rule_count?: number;
  versions?: EscalationPolicyVersionDto[];
  created_at?: string | null;
  updated_at?: string | null;
}

export interface EscalationPolicyListResponse {
  items: EscalationPolicyDto[];
  pagination: PaginationDto;
}

export interface SlaEscalationRecipientDto {
  user_id: string;
  display_name: string;
}

export interface SlaEscalationDto {
  id: string;
  instance_id: string;
  project_id: string;
  project_name?: string | null;
  stage_execution_id: string;
  stage_key: string;
  trigger: EscalationTrigger;
  level: number;
  severity: EscalationSeverity;
  state: EscalationState;
  recipient_strategy: EscalationRecipientStrategy;
  recipients: SlaEscalationRecipientDto[];
  policy_id: string;
  policy_version_id: string;
  calendar_version_id?: string | null;
  snapshot: Record<string, unknown>;
  detected_at: string;
  threshold_at?: string | null;
  detection_lag_seconds: number;
  acknowledged_at?: string | null;
  acknowledged_by_name?: string;
  acknowledgement_note: string;
  resolved_at?: string | null;
  resolved_by_name?: string;
  resolution_note: string;
  created_at?: string | null;
  evaluation_run_id?: string | null;
  lease_attempt?: number | null;
}

export interface SlaEscalationListResponse {
  items: SlaEscalationDto[];
  pagination: PaginationDto;
  counts_by_severity?: Record<string, number>;
}

export interface SlaWorkerRunDto {
  id: string;
  worker_id: string;
  mode: string;
  status: "running" | "succeeded" | "failed";
  scanned: number;
  discovered: number;
  claimed: number;
  processed: number;
  skipped: number;
  escalated: number;
  retried: number;
  failed: number;
  closed: number;
  error_class: string;
  started_at?: string | null;
  finished_at?: string | null;
  duration_ms: number;
}

export interface SlaWorkerHealthDto {
  scheduler_provided_by_platform: false;
  invocation: string;
  last_run?: SlaWorkerRunDto | null;
  last_successful_run?: SlaWorkerRunDto | null;
  has_ever_run: boolean;
  failed_leases: number;
  due_leases: number;
  open_escalations: number;
  limitations: string[];
}

export interface SlaDashboardSummaryDto {
  escalations_by_severity: Record<string, number>;
  escalations_open: number;
  escalations_unacknowledged: number;
  severity_ceiling?: EscalationSeverity | null;
  scheduler: {
    provided_by_platform: false;
    invocation: string;
    last_run_at?: string | null;
    last_run_status: string;
    last_successful_run_at?: string | null;
    has_ever_run: boolean;
    stalled: boolean;
  };
  limitations: string[];
}

/* ── Phase 20: managed operations scheduling ──────────────────────────────── */

/** Execution states the platform can prove. `claimed`/`running` are live; `missed` is reported, not run. */
export type SchedulingExecutionStatus =
  | "claimed"
  | "running"
  | "succeeded"
  | "failed"
  | "abandoned"
  | "skipped_overlap"
  | "missed";

export type SchedulingExecutionTrigger = "scheduled" | "catch_up" | "operator_retry";

/** Honest schedule state: "never_run" and "missed" are deliberately distinct from "idle". */
export type SchedulingScheduleState =
  | "never_run"
  | "idle"
  | "due"
  | "running"
  | "failing"
  | "missed"
  | "disabled";

export type SchedulingCadence = "interval" | "daily";

export interface SchedulingExecutionDto {
  id: string;
  schedule_id: string;
  schedule_version: number;
  window_key: string;
  window_start_at: string | null;
  scheduled_for: string | null;
  trigger: SchedulingExecutionTrigger | string;
  status: SchedulingExecutionStatus | string;
  attempt_count: number;
  max_attempts: number;
  next_attempt_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number;
  exit_code: number | null;
  error_class: string;
  sla_status: string;
  delivery_status: string;
  sla_summary: Record<string, unknown>;
  delivery_summary: Record<string, unknown>;
  created_at: string | null;
}

export interface SchedulingWindowDto {
  window_key: string;
  window_start_at: string;
  scheduled_for: string;
}

export interface SchedulingScheduleDto {
  id: string;
  schedule_key: string;
  name: string;
  description: string;
  enabled: boolean;
  state: SchedulingScheduleState | string;
  cadence: SchedulingCadence | string;
  timezone: string;
  interval_minutes: number | null;
  daily_at: string | null;
  weekdays: number[];
  anchor_at: string | null;
  catch_up_policy: string;
  grace_seconds: number;
  max_catchup_hours: number;
  max_attempts: number;
  retry_base_seconds: number;
  retry_max_seconds: number;
  cycle_batch_size: number;
  version: number;
  created_at: string | null;
  updated_at: string | null;
  disabled_at: string | null;
  last_enabled_at: string | null;
  latest_window: SchedulingWindowDto | null;
  next_window: SchedulingWindowDto | null;
  next_window_at: string | null;
  last_execution: SchedulingExecutionDto | null;
  live_execution_id: string | null;
  missed_windows: number;
  oldest_missed_window_at: string | null;
  next_attempt_at: string | null;
}

/** `GET /schedules/{id}` adds the recent execution and event history. */
export interface SchedulingScheduleDetailDto extends SchedulingScheduleDto {
  executions: SchedulingExecutionDto[];
  events: SchedulingEventDto[];
}

export interface SchedulingEventDto {
  id: string;
  schedule_id: string | null;
  execution_id?: string | null;
  event_type: string;
  actor_role: string;
  summary: string;
  metadata: Record<string, unknown>;
  created_at: string | null;
}

export interface SchedulingProviderDto {
  key: string;
  label: string;
  kind: string;
  available_on_current_hosting: boolean | null;
  requires_external_service: boolean;
  cost_assumption: string;
  invocation: string;
  notes: string;
}

export interface SchedulingProviderCatalogueResponse {
  default: string;
  items: SchedulingProviderDto[];
  note: string;
}

export interface SchedulingHeartbeatTickDto {
  id: string;
  status: string;
  mode: string;
  provider: string;
  worker_id: string;
  started_at: string | null;
  finished_at: string | null;
  executions_claimed: number;
  executions_completed: number;
  executions_failed: number;
}

export interface SchedulingHealthHeartbeatDto {
  /** A heartbeat row exists at all — the command *was* invoked (a dry run counts). */
  has_ever_run: boolean;
  /** Only ever true for a recent, non-dry-run, successful tick. */
  is_fresh: boolean;
  age_seconds: number | null;
  stale_after_seconds: number;
  /** Mode of the most recent invocation: "once" (a real tick) or "dry_run". */
  mode: string | null;
  is_dry_run: boolean;
  verified: boolean;
  verified_definition: string;
  has_operational_tick: boolean;
  operational_age_seconds: number | null;
  last_operational_tick: SchedulingHeartbeatTickDto | null;
  last: {
    id: string;
    status: string;
    mode: string;
    is_dry_run: boolean;
    provider: string;
    worker_id: string;
    started_at: string | null;
    finished_at: string | null;
    duration_ms: number;
    executions_claimed: number;
    executions_completed: number;
    executions_failed: number;
    missed_windows: number;
    stale_recovered: number;
    error_class: string;
  } | null;
}

export interface SchedulingHealthResponse {
  generated_at: string | null;
  organisation_id: string;
  provider: {
    configured: boolean;
    key: string | null;
    label: string | null;
    kind: string | null;
    problem: string;
    verified: boolean;
    available_on_current_hosting: boolean | null;
    cost_assumption: string;
    notes: string;
  };
  invocation: {
    command: string;
    mode: string;
    scheduler_installed_by_platform: false;
    ordering: string[];
  };
  heartbeat: SchedulingHealthHeartbeatDto;
  schedules: SchedulingScheduleDto[];
  executions_last_24h: Record<string, number>;
  backlog: { pending_notification_deliveries: number; sla_leases_due: number };
  guidance: string[];
}

export interface SchedulingScheduleCreatePayload {
  schedule_key: string;
  name: string;
  reason: string;
  description?: string;
  cadence?: SchedulingCadence;
  timezone?: string;
  interval_minutes?: number | null;
  daily_at?: string | null;
  weekdays?: number[] | null;
  enabled?: boolean;
  catch_up_policy?: string;
  grace_seconds?: number;
  max_catchup_hours?: number;
  max_attempts?: number | null;
  retry_base_seconds?: number | null;
  retry_max_seconds?: number | null;
  cycle_batch_size?: number;
}

export interface SchedulingScheduleUpdatePayload extends Partial<SchedulingScheduleCreatePayload> {
  reason: string;
}

/* ── Phase 21 — linguistic quality (MQM) ──────────────────────────────────── */

export type QualitySeverity = "critical" | "major" | "minor" | "neutral";
export type QualityEvaluationState = "draft" | "submitted" | "locked" | "reopened" | "superseded";
export type QualityOutcome = "pass" | "fail" | "pending";
export type QualityFindingResolution = "open" | "accepted" | "rejected" | "resolved" | "withdrawn";

/**
 * The human linguistic-quality signal a segment carries, kept deliberately *separate* from the
 * deterministic QA fields (`has_blocking_qa`, `qa_warning_count`, `qa_findings`). Zero everywhere means
 * "nothing has been evaluated", which is not the same statement as "this segment is clean".
 */
export interface SegmentLinguisticQualityDto {
  open_findings: number;
  critical: number;
  major: number;
  minor: number;
  neutral: number;
  max_severity: QualitySeverity | null;
}

export interface QualityFrameworkCategoryDto {
  key?: string;
  id?: string;
  label?: string;
  name?: string;
  base?: boolean;
  custom?: boolean;
  subcategories?: unknown;
}

export interface QualityFrameworkVersionDto {
  id: string;
  framework_id: string;
  version_number: number;
  status: string;
  definition: {
    categories?: QualityFrameworkCategoryDto[];
    [key: string]: unknown;
  };
  definition_sha256: string;
  category_count: number;
  version_note: string;
  published_at: string | null;
  created_at: string | null;
}

export interface QualityFrameworkDto {
  id: string;
  framework_key: string;
  name: string;
  description: string;
  state: string;
  created_at: string | null;
  updated_at: string | null;
  published_version: QualityFrameworkVersionDto | null;
  versions: QualityFrameworkVersionDto[];
}

export interface QualityFrameworksResponse {
  items: QualityFrameworkDto[];
  severities: QualitySeverity[];
  base_categories: QualityFrameworkCategoryDto[];
}

export interface QualityScoringProfileVersionDto {
  id: string;
  profile_id: string;
  framework_version_id: string;
  version_number: number;
  status: string;
  normalisation: string;
  weights: Record<string, Partial<Record<QualitySeverity, number>>>;
  definition: Record<string, unknown>;
  definition_sha256: string;
  fail_above_milli: number;
  fail_above: number;
  critical_limit: number | null;
  major_limit: number | null;
  version_note: string;
  published_at: string | null;
  created_at: string | null;
}

export interface QualityScoringProfileDto {
  id: string;
  profile_key: string;
  name: string;
  description: string;
  state: string;
  created_at: string | null;
  updated_at: string | null;
  published_version: QualityScoringProfileVersionDto | null;
  versions: QualityScoringProfileVersionDto[];
}

export interface QualityScoringProfilesResponse {
  items: QualityScoringProfileDto[];
  normalisations: string[];
  weight_defaults: Record<QualitySeverity, number>;
}

export interface QualityFindingDto {
  id: string;
  evaluation_id: string;
  document_id: string;
  segment_id: string;
  segment_ordinal: number;
  revision_no: number;
  category: string;
  subcategory: string | null;
  severity: QualitySeverity;
  explanation: string;
  evidence_source_text: string;
  evidence_target_text: string;
  resolution: QualityFindingResolution;
  resolution_note: string;
  resolved_at: string | null;
  resolved_by_id: string | null;
  reviewer_id: string | null;
  created_at: string | null;
  updated_at: string | null;
  /** Present only for internal roles; never serialised for a client account. */
  internal_note?: string;
}

export interface QualityEvaluationPermissionsDto {
  can_edit: boolean;
  can_submit: boolean;
  can_lock: boolean;
  can_reopen: boolean;
}

export interface QualityEvaluationDto {
  id: string;
  project_id: string;
  document_id: string;
  reviewer_id: string | null;
  reviewer_name: string | null;
  framework_version_id: string;
  framework_version_number: number | null;
  framework_sha256: string;
  scoring_profile_version_id: string;
  scoring_profile_version_number: number | null;
  profile_sha256: string;
  evaluation_unit: "segment" | "document" | string;
  segments_evaluated: number;
  words_evaluated: number;
  state: QualityEvaluationState;
  final: boolean;
  version: number;
  counts: Record<string, Record<string, number>>;
  weighted_points: number;
  normalised_score_milli: number;
  normalised_score: number;
  threshold_milli: number;
  threshold: number;
  outcome: QualityOutcome;
  severity_totals: Record<QualitySeverity, number>;
  calculation: Record<string, unknown>;
  submitted_at: string | null;
  locked_at: string | null;
  locked_by_id: string | null;
  reopen_count: number;
  reopened_at: string | null;
  reopened_by_id: string | null;
  reopen_reason: string;
  created_at: string | null;
  updated_at: string | null;
  permissions: QualityEvaluationPermissionsDto;
  findings: QualityFindingDto[];
}

export interface QualityEvaluationsResponse {
  items: QualityEvaluationDto[];
  total: number;
  offset: number;
  limit: number;
}

export interface QualitySegmentFindingsResponse {
  segment_id: string;
  ordinal: number;
  source_text: string;
  target_text: string;
  revision_no: number;
  items: Array<
    QualityFindingDto & { reviewer_name: string | null; evaluation_state: QualityEvaluationState | string }
  >;
  evidence: Array<
    QualityFindingDto & { reviewer_name: string | null; evaluation_state: QualityEvaluationState | string }
  >;
  quality: QualityDocumentIndex;
}

export interface QualityDocumentIndex {
  segments: Record<string, SegmentLinguisticQualityDto>;
  document: {
    evaluation_count: number;
    states: Record<string, number>;
    has_final: boolean;
    final_outcome: QualityOutcome | null;
    final_score: number | null;
    final_threshold: number | null;
    latest_state: QualityEvaluationState | null;
    latest_outcome: QualityOutcome | null;
    latest_score: number | null;
    latest_threshold: number | null;
    disagreement_possible: boolean;
  };
}

export interface QualityAnalyticsSummaryDto {
  evaluations: number;
  locked_evaluations: number;
  passing_evaluations: number;
  failing_evaluations: number;
  threshold_breaches: number;
  average_normalised_score_milli: number | null;
  average_normalised_score: number | null;
  severity_totals: Record<QualitySeverity, number>;
  scoped_projects: number;
}

export interface QualityCategoryRowDto {
  category: string;
  severities: Partial<Record<QualitySeverity, number>>;
  defects: number;
}

export interface QualityTrendPointDto {
  bucket: string;
  evaluations: number;
  average_normalised_score_milli: number | null;
  average_normalised_score: number | null;
  threshold_breaches: number;
}

export interface QualityProjectRowDto {
  project_id: string;
  project_name?: string;
  language_pair: string;
  evaluations: number;
  failing: number;
  average_normalised_score_milli: number | null;
}

export interface QualityAnalyticsResponse {
  level: string;
  generated_at: string | null;
  summary: QualityAnalyticsSummaryDto;
  categories: {
    items: QualityCategoryRowDto[];
    dominant: Array<{ category: string; severity: QualitySeverity; count: number }>;
  };
  trends: { bucket: string; items: QualityTrendPointDto[] };
  improvement: { items: Array<Record<string, unknown>> };
  role_visible_identities: boolean;
  projects?: QualityProjectRowDto[];
  language_pairs?: Array<Record<string, unknown>>;
  reviewers?: Array<Record<string, unknown>>;
  translators?: Array<Record<string, unknown>>;
  documents?: Array<Record<string, unknown>>;
}

export interface QualityCalibrationSubmissionDto {
  id: string;
  reviewer_id: string | null;
  reviewer_name: string | null;
  evaluation_id: string;
  exact_agreement_milli: number | null;
  adjacent_agreement_milli: number | null;
  kappa_milli: number | null;
  unavailable_reason: string;
  agreement: Record<string, unknown>;
  created_at: string | null;
}

export interface QualityCalibrationExerciseDto {
  id: string;
  project_id: string;
  document_id: string;
  name: string;
  instructions: string;
  state: string;
  framework_version_id: string | null;
  scoring_profile_version_id: string | null;
  reference_evaluation_id: string | null;
  participant_ids: string[];
  closed_at: string | null;
  created_at: string | null;
  submissions: QualityCalibrationSubmissionDto[];
}

/* ═══════════════════════════════════════════════════════════════════════════
   PHASE 22 — ENTERPRISE REPORTING & BUSINESS INTELLIGENCE
   The shapes below mirror the payloads `app/services/reporting_service.py`
   actually returns. Everything except the snapshot fields is read-only output.
   ═══════════════════════════════════════════════════════════════════════════ */

/** One calendar period, already resolved to half-open UTC instants by the backend. */
export interface ReportWindowDto {
  preset: string;
  timezone: string;
  start: string;
  end: string;
  start_date?: string;
  end_date?: string;
  days?: number;
  interval: string;
}

export interface ReportSectionCatalogueEntry {
  name: string;
  label: string;
}

export interface ReportKindCatalogueEntry {
  kind: string;
  label: string;
  sections: ReportSectionCatalogueEntry[];
  drill_down_sections: string[];
}

export interface ReportingCatalogueResponse {
  role: string;
  report_kinds: ReportKindCatalogueEntry[];
  window_presets: string[];
  export_formats: string[];
  default_timezone: string;
  max_window_days: number;
  identities_visible: boolean;
  time_window_contract: string;
}

export interface ReportGeneratedByDto {
  user_id?: string | null;
  role: string;
}

/** A report payload. Section bodies are typed as loose records on purpose: the catalogue is the
 *  authority on which sections exist, and every figure carries a `metric_definitions` entry. */
export interface ReportPayload {
  report_kind: string;
  report_label: string;
  generated_at: string;
  generated_by: ReportGeneratedByDto;
  scope: string;
  project_id: string | null;
  window: ReportWindowDto;
  sections_included: string[];
  sections_available_for_kind: string[];
  sections: Record<string, Record<string, unknown>>;
  metric_definitions: Record<string, string>;
  content_sha256: string;
}

export interface ReportSnapshotDto {
  id: string;
  organisation_id: string;
  project_id: string | null;
  report_kind: string;
  title: string;
  note: string;
  status: "final" | "revoked";
  sections: string[];
  window: ReportWindowDto;
  content_sha256: string;
  generated_at: string;
  generated_by: ReportGeneratedByDto;
  generated_by_id?: string | null;
  generated_by_role?: string;
  revoked_at: string | null;
  revoked_reason: string;
  /** Present only on a single-snapshot read; verified against `content_sha256` server-side. */
  integrity?: "verified" | "mismatch";
  payload?: ReportPayload;
}

export interface ReportSnapshotListResponse {
  items: ReportSnapshotDto[];
  total: number;
  offset: number;
  limit: number;
}

export interface ReportDrillDownResponse {
  report_kind: string;
  section: string;
  items: Array<Record<string, unknown>>;
  total: number;
  offset: number;
  limit: number;
  scope?: string;
  identities_visible?: boolean;
  window: ReportWindowDto;
}

export interface ReportQueryParams {
  projectId?: string | null;
  windowPreset?: string | null;
  startDate?: string | null;
  endDate?: string | null;
  timezone?: string | null;
  sections?: string[];
  bucket?: string;
}

/* ── Phase 23 — scheduled reporting, subscription governance & automated distribution ───────────────
 *
 * The types mirror the API exactly, including its honesty: there is no `sent` boolean anywhere, because a
 * channel has a *state* (`deferred`, `suppressed`, `delivered`, …) and a UI that reduced that to a boolean
 * would be able to claim a message was sent when the transport was disabled.
 */

export type ReportSubscriptionStatus = "active" | "paused" | "revoked";

/** Delivery state vocabulary. `deferred` is a first-class outcome, not an error. */
export type ReportDeliveryState =
  | "not_run"
  | "pending"
  | "processing"
  | "delivered"
  | "retryable_failed"
  | "failed"
  | "suppressed"
  | "unknown"
  | "deferred"
  | "disabled"
  | "withheld"
  | "partial";

export interface ReportChannelState {
  channel: string;
  state: ReportDeliveryState;
  label: string;
  counts?: Record<string, number>;
  /** Why the channel is in this state, in words. Empty when the state speaks for itself. */
  detail?: string;
}

export interface ReportDeliverySummary {
  state: ReportDeliveryState;
  label: string;
  channels: Record<string, ReportChannelState> | ReportChannelState[];
}

export interface ReportRecipientVerdict {
  user_id: string;
  display_name: string;
  role: string;
  verdict: string;
  verdict_label: string;
  authorized: boolean;
  email_eligible: boolean;
}

export interface ReportAudienceSummary {
  requested: number;
  authorized: number;
  denied: number;
  verdict_counts: Record<string, number>;
  denied_by_verdict: Record<string, number>;
  recipients: Array<{ user_id: string; display_name: string; email_eligible: boolean }>;
}

export interface ReportSubscriptionExecutionDto {
  id: string;
  subscription_id: string;
  subscription_version: number;
  report_window_key: string;
  window_start_at: string;
  scheduled_for: string;
  trigger: string;
  status: string;
  attempt_count: number;
  max_attempts: number;
  next_attempt_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number;
  snapshot_id: string | null;
  generation_status: string;
  delivery_status: string;
  error_class: string;
  requested_by_id: string | null;
  recipients: Array<{ user_id: string; display_name: string; email_eligible: boolean }>;
  recipient_counts: {
    requested: number;
    authorized: number;
    denied: number;
    denied_by_verdict: Record<string, number>;
  };
  channel_outcomes: Record<string, Record<string, number>>;
  delivery: ReportDeliverySummary;
  created_at: string;
}

export interface ReportSubscriptionDto {
  id: string;
  subscription_key: string;
  name: string;
  description: string;
  status: ReportSubscriptionStatus;
  status_label: string;
  report_kind: string;
  report_label: string;
  project_id: string | null;
  sections: string[];
  period: {
    window_preset: string;
    window_days: number;
    window_end_offset_days: number;
    description: string;
  };
  cadence: string;
  cadence_summary: string | null;
  timezone: string;
  next_window: { window_key: string; window_start_at: string; scheduled_for: string } | null;
  next_window_at: string | null;
  latest_window: { window_key: string; window_start_at: string; scheduled_for: string } | null;
  day_clamped?: boolean | null;
  channels: string[];
  email_configured: boolean;
  channels_detail: ReportChannelState[];
  recipient_mode: string;
  recipients: string[];
  last_execution: ReportSubscriptionExecutionDto | null;
  delivery: ReportDeliverySummary;
  running: boolean;
  retry: {
    execution_id: string;
    attempt_count: number;
    max_attempts: number;
    next_attempt_at: string | null;
    error_class: string;
  } | null;
  condition: string;
  version: number;
  paused_at: string | null;
  revoked_at: string | null;
  revoked_reason: string;
  created_by_id: string | null;
  updated_by_id: string | null;
  created_at: string;
  updated_at: string;
  audience?: ReportAudienceSummary;
  audience_detail?: ReportRecipientVerdict[];
}

export interface ReportSubscriptionListResponse {
  items: ReportSubscriptionDto[];
  total: number;
  offset: number;
  limit: number;
}

export interface ReportSubscriptionCatalogueResponse {
  report_kinds: Array<{
    key: string;
    label: string;
    project_scoped: boolean;
    manager_audience: boolean;
    client_visible: boolean;
    default_sections: string[];
    sections: string[];
    authorable: boolean;
  }>;
  cadences: string[];
  window_presets: string[];
  timezones: string[];
  channels: string[];
  recipient_modes: string[];
  role_tokens: Array<{ key: string; label: string }>;
  catch_up_policies: string[];
  limits: {
    max_recipients: number;
    max_sections: number;
    max_name_length: number;
    max_attempts: number;
    max_catchup_hours: number;
    min_reason_length: number;
  };
  authority: {
    role: string;
    allowed_kinds: string[];
    can_manage_project_scoped: boolean;
    can_manage_organisation_wide: boolean;
    can_manually_run: boolean;
    can_pause_resume_revoke: boolean;
    can_read: boolean;
  };
  honesty: { scheduler: string; email: string; clients: string };
}

export interface ReportSubscriptionPreviewWindow {
  window_key: string;
  window_start_at: string;
  scheduled_for: string;
  report_period: {
    start_date: string;
    end_date: string;
    days: number;
    timezone: string;
    description: string;
  };
}

export interface ReportSubscriptionPreviewResponse {
  draft: boolean;
  status: string;
  definition: Record<string, unknown>;
  cadence_summary: string;
  windows: ReportSubscriptionPreviewWindow[];
  audience: ReportAudienceSummary;
  audience_detail: ReportRecipientVerdict[];
  channel_plan: ReportChannelState[];
  would_run: boolean;
  notes: string[];
}

export interface ReportSubscriptionHealthResponse {
  provider: Record<string, unknown> | null;
  provider_problem: string;
  invocation: string;
  scheduler_running: boolean;
  /** Explicit: the platform installs and starts no scheduler for reports. */
  scheduler_installed: boolean;
  /** The most recent *real* reporting pass, or `null` if none has happened. */
  last_tick: ReportSubscriptionInvocationDto | null;
  /** The most recent dry run, kept separate so it can never be mistaken for a real pass. */
  last_dry_run: ReportSubscriptionInvocationDto | null;
  /** The newest invocation of either kind — the honest answer to "when did anything last run?". */
  last_invocation: ReportSubscriptionInvocationDto | null;
  /** True only for a recent, successful, non-dry-run pass. */
  verified: boolean;
  heartbeat_stale_after_seconds: number;
  subscriptions: Record<string, number>;
  execution_counts: Record<string, number>;
  executions_total: number;
  email_configured: boolean;
  email_channel_state: ReportDeliveryState;
  email_channel_label: string;
  notes: string[];
}

export interface ReportSubscriptionInvocationDto {
  id: string;
  mode: string;
  status: string;
  worker_id: string;
  started_at: string | null;
  finished_at: string | null;
  age_seconds: number | null;
  stale: boolean;
  executed: boolean;
  executions_claimed: number;
  executions_completed: number;
  executions_failed: number;
  missed_windows: number;
  error_class: string;
  is_dry_run: boolean;
  verified: boolean;
  verified_definition: string;
}

export interface ReportSubscriptionEventDto {
  id: string;
  event: string;
  summary: string;
  actor_id: string | null;
  execution_id: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface ReportSubscriptionEventListResponse {
  items: ReportSubscriptionEventDto[];
  total: number;
  offset: number;
  limit: number;
}

export interface ReportSubscriptionDefinitionPayload {
  subscription_key?: string;
  name?: string;
  description?: string;
  report_kind?: string;
  project_id?: string | null;
  sections?: string[] | null;
  window_preset?: string | null;
  window_days?: number | null;
  window_end_offset_days?: number | null;
  cadence?: string | null;
  timezone?: string | null;
  interval_minutes?: number | null;
  daily_at?: string | null;
  weekdays?: number[] | null;
  day_of_month?: number | null;
  channels?: string[] | null;
  recipient_mode?: string | null;
  recipients?: string[] | null;
  catch_up_policy?: string | null;
  grace_seconds?: number | null;
  max_catchup_hours?: number | null;
  max_attempts?: number | null;
  retry_base_seconds?: number | null;
  retry_max_seconds?: number | null;
}

/* ═══════════════════════════════════════════════════════════════════════════
   PHASE 24 — IDENTITY FEDERATION (SSO & SCIM)

   The shapes below mirror `backend/app/api/identity_admin_routes.py` exactly. Two properties of those
   shapes are load-bearing in the UI and must not be "helpfully" widened here:

   * there is **no** client-secret field on a provider DTO — only `has_client_secret` and
     `client_secret_key_version`, so no component can render a secret even by accident;
   * a provisioning token's raw value exists on exactly one response (`ScimTokenIssuedDto.token`), which is
     returned once at creation and never listed.
   ═══════════════════════════════════════════════════════════════════════════ */

export type IdentityProviderStatus = "active" | "disabled";
export type IdentityLinkPolicy = "disabled" | "existing_only" | "verified_email" | "auto_provision";
export type IdentityMfaRequirement = "inherit" | "require" | "off";

export interface IdentityProviderDto {
  id: string;
  provider_key: string;
  display_name: string;
  issuer: string;
  client_id: string;
  scopes: string;
  status: IdentityProviderStatus | string;
  link_policy: IdentityLinkPolicy | string;
  email_claim: string;
  name_claim: string;
  subject_claim: string;
  require_verified_email: boolean;
  mfa_requirement: IdentityMfaRequirement | string;
  allow_local_fallback: boolean;
  version: number;
  has_client_secret: boolean;
  client_secret_key_version: number | null;
  secret_needs_rotation: boolean;
  disabled_at: string | null;
  created_at: string | null;
  updated_at: string | null;
  callback_path: string;
}

export interface IdentityProviderListResponse {
  providers: IdentityProviderDto[];
  sso_available: boolean;
}

export interface IdentityProviderPayload {
  provider_key: string;
  display_name?: string;
  issuer: string;
  client_id: string;
  /** Write-only. Never echoed by the API, never stored in component state beyond the form. */
  client_secret?: string | null;
  scopes?: string;
  link_policy?: string;
  email_claim?: string;
  name_claim?: string;
  subject_claim?: string;
  mfa_requirement?: string;
  allow_local_fallback?: boolean;
  require_verified_email?: boolean;
}

export interface IdentityProviderDiagnosticCheck {
  name: string;
  status: "ok" | "failed" | "skipped" | string;
  detail: string;
}

export interface IdentityProviderDiagnosisDto {
  provider_id: string;
  provider_key: string;
  issuer: string;
  ready: boolean;
  blocking_problem: string | null;
  callback_url: string;
  authorization_endpoint: string;
  token_endpoint: string;
  jwks_uri: string;
  signing_algorithms: string[];
  jwks_key_count: number;
  checked_at: string | null;
  checks: IdentityProviderDiagnosticCheck[];
}

export interface IdentityLinkDto {
  id: string;
  provider_id: string;
  provider_key: string;
  user_id: string;
  user_email: string;
  user_display_name: string;
  issuer: string;
  subject: string;
  email_at_link: string | null;
  created_at: string | null;
  last_login_at: string | null;
  revoked_at: string | null;
  revoked_reason: string | null;
  active: boolean;
}

export interface IdentityLinkListResponse {
  links: IdentityLinkDto[];
}

export interface ScimTokenDto {
  id: string;
  label: string;
  token_prefix: string;
  status: "active" | "revoked" | string;
  expires_at: string | null;
  last_used_at: string | null;
  created_at: string | null;
  revoked_at: string | null;
  revoked_reason: string | null;
}

/** The one response that carries the raw provisioning token. There is no read-back for it. */
export interface ScimTokenIssuedDto extends ScimTokenDto {
  token: string;
  warning: string;
}

export interface ScimTokenListResponse {
  tokens: ScimTokenDto[];
}

export interface ScimGroupDto {
  id: string;
  display_name: string;
  external_id: string | null;
  role_mapping: string | null;
  member_count: number;
  updated_at: string | null;
}

export interface ScimGroupListResponse {
  groups: ScimGroupDto[];
  assignable_roles: string[];
  reserved_roles_note: string;
}

/** What `GET /api/v1/auth/sso/availability` discloses, which is deliberately almost nothing. */
export interface SsoAvailabilityDto {
  available: boolean;
  provider_key: string | null;
  display_name: string | null;
  requires_provider_key?: boolean;
}

export interface SsoStartResponse {
  authorization_url: string;
  state: string;
  expires_at: string;
  display_name: string;
}

/** The callback either issues a session or a challenge; it never issues both. */
export interface SsoCallbackResponse {
  status: "authenticated" | "mfa_required" | "mfa_enrollment_required" | string;
  mfa_required: boolean;
  mfa_enrollment_required: boolean;
  access_token?: string;
  token_type?: string;
  session_id?: string;
  expires_at?: string;
  idle_expires_at?: string;
  challenge_token?: string;
  challenge_expires_at?: string | null;
  expires_in_seconds?: number;
  methods?: string[];
  return_path: string;
  user_created: boolean;
  linked_existing: boolean;
  user?: AuthMeResponse;
}

/* ═══════════════════════════════════════════════════════════════════════════
   PHASE 25 — Enterprise API platform (`/admin/api-platform`)

   Mirrors the server's Pydantic models exactly (`ApiCredentialView`, `EndpointView`, and the two reveal
   responses). Two invariants are encoded in the types rather than left to discipline:

   1. `ApiCredentialDto` has **no** field for the token or its hash, and `WebhookEndpointDto` has none for the
      signing secret. A list response cannot leak one, because there is no field to hold it.
   2. The raw values exist only on `ApiCredentialIssuedDto.token`, `WebhookSecretIssuedDto.secret` and
      `WebhookEndpointUpdatedDto.secret` — the three one-time reveal responses.
   ═══════════════════════════════════════════════════════════════════════════ */

export type ApiCredentialStatus = "active" | "revoked";

export interface ApiCredentialDto {
  id: string;
  label: string;
  token_prefix: string;
  scopes: string[];
  status: ApiCredentialStatus | string;
  expires_at: string | null;
  last_used_at: string | null;
  created_at: string | null;
  revoked_at: string | null;
  revoked_reason: string;
}

/** The one response that carries a usable credential. There is no read-back for it. */
export interface ApiCredentialIssuedDto {
  credential: ApiCredentialDto;
  token: string;
  token_notice: string;
}

export interface ApiCredentialListDto {
  credentials: ApiCredentialDto[];
  available_scopes: string[];
}

export type WebhookEndpointStatus = "active" | "disabled";

/** What an integrator must build against. Stated by the server so the UI cannot drift from the contract. */
export interface WebhookDeliverySemanticsDto {
  delivery: string;
  ordering: string;
  signature: string;
  timestamp_header: string;
  dedupe_on: string;
}

export interface WebhookEndpointDto {
  id: string;
  url: string;
  description: string;
  event_types: string[];
  status: WebhookEndpointStatus | string;
  /** The non-secret discriminator. The secret itself is never in this shape. */
  secret_prefix: string;
  created_at: string | null;
  disabled_at: string | null;
  delivery_semantics: WebhookDeliverySemanticsDto;
  delivery_counts?: Record<string, number> | null;
}

export interface WebhookEndpointListDto {
  endpoints: WebhookEndpointDto[];
  available_event_types: string[];
}

/** The one-time disclosure of a signing secret, at creation and at rotation. */
export interface WebhookSecretIssuedDto {
  endpoint: WebhookEndpointDto;
  secret: string;
  secret_notice: string;
}

export type WebhookDeliveryStatus =
  | "pending"
  | "delivering"
  | "delivered"
  | "retryable_failed"
  | "dead_letter";

export interface WebhookDeliveryDto {
  id: string;
  endpoint_id: string;
  event_id: string;
  event_type: string;
  status: WebhookDeliveryStatus | string;
  attempt_count: number;
  next_attempt_at: string | null;
  last_error: string;
  created_at: string | null;
  delivered_at: string | null;
  is_terminal: boolean;
}

export interface WebhookDeliveryListDto {
  deliveries: WebhookDeliveryDto[];
  statuses: string[];
}

export interface WebhookDeliveryAttemptDto {
  attempt_number: number;
  outcome: "delivered" | "retryable_failure" | "terminal_failure" | string;
  response_status: number | null;
  error: string;
  attempted_at: string | null;
}

export interface WebhookDeliveryAttemptsDto {
  delivery_id: string;
  status: string;
  attempts: WebhookDeliveryAttemptDto[];
}

export interface ApiCredentialCreatePayload {
  label: string;
  scopes: string[];
  expires_in_days?: number | null;
}

export interface WebhookEndpointCreatePayload {
  url: string;
  description: string;
  event_types: string[];
}
