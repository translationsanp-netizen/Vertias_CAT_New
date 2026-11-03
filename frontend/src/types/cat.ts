export type UserRole = "admin" | "pm" | "translator" | "reviewer";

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
  | "delivered";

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
  unread_notifications_count: number;
  security_mode: {
    require_authenticated_session: boolean;
    dev_quick_switch_enabled: boolean;
  };
}

export interface LoginResponse {
  access_token: string;
  token_type: "bearer" | string;
  expires_at: string;
  user: UserProfile;
}

export function formatUserRoleLabel(role: UserRole | string): string {
  switch (role) {
    case "admin":
      return "Administrator";
    case "pm":
      return "Project Manager";
    case "reviewer":
      return "Reviewer / QA";
    case "translator":
      return "Translator";
    default:
      return role;
  }
}

export interface NotificationItem {
  id: string;
  kind: string;
  title: string;
  body: string;
  link_path: string;
  is_read: boolean;
  created_at: string | null;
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
  status_counts: Record<string, number>;
  blocking_qa_segments: number;
  open_qa_errors: number;
  open_qa_warnings: number;
  open_comments_count: number;
  completion_pct: number;
  part_inventory: Array<{
    part_name: string;
    content_type?: string;
    role?: string;
    translatable?: boolean;
  }>;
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

export interface ProjectDetail extends ProjectSummary {
  qa_settings: Record<string, unknown>;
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

export interface SegmentDto {
  id: string;
  document_id: string;
  node_id: string;
  ordinal: number;
  story_type: string;
  context_path: string;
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
  open_comments_count: number;
  inline_tags: InlineTagDto[];
  qa_findings: QaFindingDto[];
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

export interface TmMatchDto {
  entry_id: string;
  tm_id: string;
  source_text: string;
  target_text: string;
  source_plain: string;
  target_plain: string;
  score: number;
  match_Tier: "context_101" | "exact_100" | "fuzzy";
  origin: string;
  usage_count: number;
  updated_at: string;
}

export interface TermHitDto {
  concept_id: string;
  domain: string;
  definition: string;
  source_term: string;
  source_status: string;
  target_terms: Array<{
    term_text: string;
    status: "preferred" | "admitted" | "forbidden";
    note: string;
  }>;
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
}

export interface SegmentCommentItem {
  id: string;
  segment_id: string;
  document_id: string;
  author_id: string | null;
  author_name: string;
  author_role?: string | null;
  comment_kind: "comment" | "issue" | "review_feedback" | "return_for_correction";
  body: string;
  resolved: boolean;
  resolved_by_name?: string | null;
  resolved_at?: string | null;
  created_at: string | null;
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
  block_kind: "paragraph" | "heading" | "list_item" | "table_cell" | "textbox";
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

export interface VerifiedDocumentPreview {
  document_id: string;
  source_file_version_id: string;
  version_number: number;
  filename: string;
  workflow_status: DocumentWorkflowStatus;
  source_locale: string;
  target_locale: string;
  source_rtl: boolean;
  target_rtl: boolean;
  fidelity_tier: number;
  fidelity_label: string;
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
  export_artifact_id: string;
  export_filename: string;
  sha256: string;
  download_url: string;
  validation: {
    zip_valid: boolean;
    xml_parts_checked: number;
    segments_reconstructed: number;
    untranslated_fallback_segments: number;
    warnings: string[];
  };
}

export interface ExportDeliveryItem {
  id: string;
  document_id: string;
  project_id: string;
  artifact_id: string;
  export_format: "docx" | "xliff12";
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
    this.details = payload.details || {};
  }
}
