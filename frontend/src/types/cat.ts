export type TextDirection = "ltr" | "rtl";

export type SegmentStatus =
  | "untranslated"
  | "draft"
  | "translated"
  | "confirmed"
  | "reviewed"
  | "locked";

export type SaveUiState =
  | "saved"
  | "dirty"
  | "saving"
  | "error"
  | "conflict"
  | "qa_blocked";

export interface ActorSummary {
  id: string;
  email: string;
  display_name: string;
  role: string;
}

export interface ProjectSummary {
  id: string;
  name: string;
  description: string | null;
  source_locale: string;
  target_locale: string;
  source_direction: TextDirection;
  target_direction: TextDirection;
  status: string;
  primary_tm_id: string | null;
  primary_termbase_id: string | null;
  document_count: number;
  created_at: string;
}

export interface ProgressStats {
  total_segments: number;
  confirmed_segments: number;
  translated_segments: number;
  untranslated_segments: number;
  blocking_qa_segments: number;
}

export interface DocumentSummary {
  id: string;
  project_id: string;
  version_id: string;
  version_number: number;
  filename: string;
  source_format: string;
  ingest_status: string;
  warnings: Array<{ code?: string; message?: string; part_uri?: string }>;
  progress: ProgressStats;
  source_sha256: string;
  created_at: string;
}

export interface ProcessingJobInfo {
  id: string;
  job_type: string;
  state: string;
  stage: string;
  error_code: string | null;
  error_message: string | null;
  diagnostics: Record<string, unknown>;
  created_at: string;
}

export interface ProjectDetail extends ProjectSummary {
  documents: DocumentSummary[];
  recent_jobs: ProcessingJobInfo[];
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
  status: "open" | "overridden" | "resolved";
  can_override: boolean;
  overridden_reason: string | null;
}

export interface SegmentDto {
  id: string;
  document_version_id: string;
  document_node_id: string;
  ordinal: number;
  natural_key: string;
  story_kind: string;
  breadcrumb: string;
  source_text: string;
  source_plain: string;
  target_text: string;
  target_plain: string;
  status: SegmentStatus;
  match_Score: number | null;
  current_revision_no: number;
  has_blocking_qa: boolean;
  is_repetition: boolean;
  source_hash: string;
  context_hash: string;
  tags: InlineTagDto[];
  qa_findings: QaFindingDto[];
  lease_actor_id: string | null;
  lease_active: boolean;
  updated_at: string;
}

export interface SegmentListResponse {
  document_id: string;
  version_id: string;
  source_locale: string;
  target_locale: string;
  source_direction: TextDirection;
  target_direction: TextDirection;
  total: number;
  offset: number;
  limit: number;
  progress: ProgressStats;
  items: SegmentDto[];
}

export interface TmHitDto {
  entry_id: string;
  score: number;
  match_band: string;
  source_text: string;
  target_text: string;
  source_plain: string;
  target_plain: string;
  origin: string;
  approved: boolean;
  explanations: string[];
}

export interface TermHitDto {
  concept_id: string;
  source_term: string;
  preferred_targets: string[];
  admitted_targets: string[];
  forbidden_targets: string[];
  domain: string | null;
  definition: string | null;
}

export interface RevisionDto {
  revision_no: number;
  target_text: string;
  status: string;
  change_kind: string;
  created_by_id: string | null;
  created_at: string;
}

export interface SegmentAssistanceResponse {
  segment_id: string;
  tm_matches: TmHitDto[];
  recognized_terms: TermHitDto[];
  revisions: RevisionDto[];
}

export interface PreviewBlock {
  node_id: string;
  story_kind: string;
  node_type: string;
  style_name: string | null;
  breadcrumb: string;
  table_coord: Record<string, number> | null;
  segments: Array<{
    segment_id: string;
    ordinal: number;
    status: SegmentStatus;
    display_text: string;
    source_plain: string;
    target_plain: string;
    has_blocking_qa: boolean;
  }>;
}

export interface PreviewResponse {
  document_id: string;
  version_id: string;
  fidelity_tier: number;
  fidelity_label: string;
  source_direction: TextDirection;
  target_direction: TextDirection;
  blocks: PreviewBlock[];
}

export interface ExportResult {
  artifact_id: string;
  filename: string;
  sha256: string;
  size_bytes: number;
  modified_parts?: string[];
  validation?: {
    valid: boolean;
    checked_parts: number;
    untouched_parts_verified: number;
    errors: string[];
  };
  download_url: string;
}

export interface ConflictPayload {
  segment_id: string;
  based_on_revision_no: number;
  current_revision_no: number;
  base_target_text: string;
  current_target_text: string;
  current_status: SegmentStatus;
  attempted_target_text: string;
}
