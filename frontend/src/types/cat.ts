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
  pending_tracked_changes_count?: number;
  accepted_tracked_changes_count?: number;
  rejected_tracked_changes_count?: number;
  latest_review_decision?: DocumentReviewDecisionDto | null;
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
