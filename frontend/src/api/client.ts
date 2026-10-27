import type {
  ActorSummary,
  DocumentSummary,
  ExportResult,
  InlineTagDto,
  PreviewResponse,
  ProgressStats,
  ProjectDetail,
  ProjectSummary,
  QaFindingDto,
  SegmentAssistanceResponse,
  SegmentDto,
  SegmentListResponse,
  SegmentStatus,
  TextDirection,
  TmHitDto,
} from "../types/cat";

export class ApiClientError extends Error {
  public readonly status: number;
  public readonly errorCode: string;
  public readonly stage: string;
  public readonly recoveryHint: string | null;
  public readonly diagnostics: Record<string, unknown>;

  constructor(
    status: number,
    message: string,
    errorCode = "HTTP_ERROR",
    stage = "api",
    recoveryHint: string | null = null,
    diagnostics: Record<string, unknown> = {}
  ) {
    super(message);
    this.name = "ApiClientError";
    this.status = status;
    this.errorCode = errorCode;
    this.stage = stage;
    this.recoveryHint = recoveryHint;
    this.diagnostics = diagnostics;
  }
}

let activeActorId: string | null = null;

export function setActiveActorId(actorId: string | null): void {
  activeActorId = actorId;
}

const RTL_LANG_PREFIXES = new Set(["ar", "fa", "ps", "prs", "ur", "he", "yi", "ckb", "sd", "ug"]);

function inferDirection(locale: string, explicitRtl?: boolean): TextDirection {
  if (typeof explicitRtl === "boolean") {
    return explicitRtl ? "rtl" : "ltr";
  }
  const primary = (locale || "").toLowerCase().split("-")[0];
  return RTL_LANG_PREFIXES.has(primary) ? "rtl" : "ltr";
}

function mapProgress(raw: Record<string, unknown> | undefined): ProgressStats {
  const total = Number(raw?.total_segments ?? 0);
  const confirmed = Number(raw?.confirmed_segments ?? 0);
  const translated = Number(raw?.translated_or_confirmed_segments ?? raw?.translated_segments ?? confirmed);
  return {
    total_segments: total,
    confirmed_segments: confirmed,
    translated_segments: translated,
    untranslated_segments: Math.max(0, total - translated),
    blocking_qa_segments: Number(raw?.segments_with_blocking_qa ?? raw?.blocking_qa_segments ?? 0),
  };
}

function mapDocument(raw: Record<string, unknown>): DocumentSummary {
  return {
    id: String(raw.id),
    project_id: String(raw.project_id),
    version_id: String(raw.source_file_version_id ?? raw.version_id ?? ""),
    version_number: Number(raw.version_number ?? 1),
    filename: String(raw.filename ?? "document.docx"),
    source_format: String(raw.format ?? raw.source_format ?? "docx"),
    ingest_status: String(raw.state ?? raw.ingest_status ?? "ready"),
    warnings: (raw.warnings as DocumentSummary["warnings"]) || [],
    progress: mapProgress(raw.progress as Record<string, unknown> | undefined),
    source_sha256: String(raw.source_sha256 ?? ""),
    created_at: String(raw.created_at ?? ""),
  };
}

function mapProjectSummary(raw: Record<string, unknown>): ProjectSummary {
  const srcLoc = String(raw.source_locale ?? "en-US");
  const tgtLoc = String(raw.target_locale ?? "fr-FR");
  return {
    id: String(raw.id),
    name: String(raw.name),
    description: (raw.description as string | null) ?? null,
    source_locale: srcLoc,
    target_locale: tgtLoc,
    source_direction: inferDirection(srcLoc, raw.source_rtl as boolean | undefined),
    target_direction: inferDirection(tgtLoc, raw.target_rtl as boolean | undefined),
    status: String(raw.status ?? "active"),
    primary_tm_id: (raw.primary_tm_id as string | null) ?? null,
    primary_termbase_id: (raw.primary_termbase_id as string | null) ?? null,
    document_count: Number(raw.active_documents_count ?? raw.document_count ?? 0),
    created_at: String(raw.created_at ?? ""),
  };
}

function mapSegment(raw: Record<string, unknown>): SegmentDto {
  const rawTags = (raw.inline_tags as Array<Record<string, unknown>>) || [];
  const tags: InlineTagDto[] = rawTags.map((t) => ({
    tag_id: String(t.tag_code ?? t.tag_id ?? ""),
    tag_type: (t.kind ?? t.tag_type ?? "standalone") as InlineTagDto["tag_type"],
    pair_id: (t.pair_code as string | null) ?? null,
    display_label: String(t.display_label ?? ""),
    raw_placeholder: (t.protected_text as string | null) ?? null,
  }));

  const rawFindings = (raw.qa_findings as Array<Record<string, unknown>>) || [];
  const qaFindings: QaFindingDto[] = rawFindings.map((f) => ({
    id: String(f.id),
    rule_id: String(f.rule_id),
    severity: (f.severity as QaFindingDto["severity"]) || "warning",
    category: String(f.scope ?? f.category ?? "segment"),
    message: String(f.message ?? ""),
    status: f.overridden ? "overridden" : "open",
    can_override: Boolean(f.can_override),
    overridden_reason: (f.override_reason as string | null) ?? null,
  }));

  const leaseObj = raw.lease as Record<string, unknown> | null;
  return {
    id: String(raw.id),
    document_version_id: String(raw.document_id ?? ""),
    document_node_id: String(raw.node_id ?? ""),
    ordinal: Number(raw.ordinal ?? 1),
    natural_key: String(raw.natural_key ?? ""),
    story_kind: String(raw.story_kind ?? "body"),
    breadcrumb: String(raw.breadcrumb ?? ""),
    source_text: String(raw.source_text ?? ""),
    source_plain: String(raw.source_plain ?? ""),
    target_text: String(raw.target_text ?? ""),
    target_plain: String(raw.target_plain ?? ""),
    status: (raw.status as SegmentStatus) || "untranslated",
    match_Score: null,
    current_revision_no: Number(raw.current_revision_no ?? 0),
    has_blocking_qa: Boolean(raw.has_blocking_qa),
    is_repetition: Boolean(raw.is_repetition),
    source_hash: String(raw.source_hash ?? ""),
    context_hash: String(raw.context_hash ?? ""),
    tags,
    qa_findings: qaFindings,
    lease_actor_id: leaseObj ? String(leaseObj.user_id ?? "") : null,
    lease_active: Boolean(leaseObj),
    updated_at: String(raw.updated_at ?? ""),
  };
}

const CONFIGURED_API_BASE = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");

export function resolveApiUrl(path: string): string {
  if (!path.startsWith("/")) return path;
  return `${CONFIGURED_API_BASE}${path}`;
}

async function requestJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers || {});
  if (activeActorId) {
    headers.set("X-TMU-Actor-Id", activeActorId);
  }
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(resolveApiUrl(path), { ...init, headers });
  if (!res.ok) {
    let payload: Record<string, unknown> | null = null;
    try {
      payload = (await res.json()) as Record<string, unknown>;
    } catch {
      payload = null;
    }
    const msg =
      (payload?.message as string) ||
      (payload?.detail as string) ||
      `Request failed with HTTP ${res.status}`;
    throw new ApiClientError(
      res.status,
      msg,
      (payload?.error_code as string) || "HTTP_ERROR",
      (payload?.stage as string) || "api",
      (payload?.recovery_hint as string) || null,
      (payload?.diagnostics as Record<string, unknown>) || {}
    );
  }
  return (await res.json()) as T;
}

export const catApi = {
  getHealth: () =>
    requestJson<{ status: string; app_name: string; version: string; database_dialect: string }>(
      "/api/v1/health"
    ),

  listActors: async (): Promise<ActorSummary[]> => {
    const res = await requestJson<{ items: ActorSummary[] }>("/api/v1/actors");
    return res.items || [];
  },

  listProjects: async (): Promise<ProjectSummary[]> => {
    const res = await requestJson<{ items: Array<Record<string, unknown>> }>("/api/v1/projects");
    return (res.items || []).map(mapProjectSummary);
  },

  createProject: async (body: {
    name: string;
    description?: string;
    source_locale: string;
    target_locale: string;
  }): Promise<ProjectSummary> => {
    const raw = await requestJson<Record<string, unknown>>("/api/v1/projects", {
      method: "POST",
      body: JSON.stringify(body),
    });
    return mapProjectSummary(raw);
  },

  getProject: async (projectId: string): Promise<ProjectDetail> => {
    const raw = await requestJson<Record<string, unknown>>(`/api/v1/projects/${projectId}`);
    const summary = mapProjectSummary(raw);
    const docs = ((raw.documents as Array<Record<string, unknown>>) || []).map(mapDocument);
    const jobs = ((raw.recent_jobs as Array<Record<string, unknown>>) || []).map((j) => ({
      id: String(j.id),
      job_type: String(j.job_type),
      state: String(j.state),
      stage: String(j.current_stage ?? j.stage ?? ""),
      error_code: (j.error_code as string | null) ?? null,
      error_message: (j.user_message as string | null) ?? null,
      diagnostics: (j.diagnostics as Record<string, unknown>) || {},
      created_at: String(j.created_at ?? ""),
    }));
    return {
      ...summary,
      documents: docs,
      recent_jobs: jobs,
    };
  },

  uploadDocument: async (projectId: string, file: File): Promise<DocumentSummary> => {
    const fd = new FormData();
    fd.append("file", file);
    const raw = await requestJson<Record<string, unknown>>(
      `/api/v1/projects/${projectId}/documents`,
      { method: "POST", body: fd }
    );
    return mapDocument(raw);
  },

  generateSampleDocx: async (projectId: string): Promise<DocumentSummary> => {
    const raw = await requestJson<Record<string, unknown>>(
      `/api/v1/projects/${projectId}/sample-docx`,
      { method: "POST" }
    );
    return mapDocument(raw);
  },

  listSegments: async (
    documentId: string,
    params: {
      search?: string;
      status?: string;
      only_qa_issues?: boolean;
      story_kind?: string;
      offset?: number;
      limit?: number;
    } = {}
  ): Promise<SegmentListResponse> => {
    const qs = new URLSearchParams();
    if (params.search) qs.set("search", params.search);
    if (params.status && params.status !== "all") qs.set("status", params.status);
    if (params.only_qa_issues) qs.set("qa", "any_issue");
    if (params.story_kind && params.story_kind !== "all") qs.set("story", params.story_kind);
    qs.set("offset", String(params.offset ?? 0));
    qs.set("limit", String(params.limit ?? 500));

    const [docMeta, segRes] = await Promise.all([
      requestJson<Record<string, unknown>>(`/api/v1/documents/${documentId}`),
      requestJson<Record<string, unknown>>(`/api/v1/documents/${documentId}/segments?${qs.toString()}`),
    ]);
    const srcLoc = String(docMeta.source_locale ?? "en-US");
    const tgtLoc = String(docMeta.target_locale ?? "fr-FR");
    const items = ((segRes.items as Array<Record<string, unknown>>) || []).map(mapSegment);
    return {
      document_id: documentId,
      version_id: String(docMeta.source_file_version_id ?? ""),
      source_locale: srcLoc,
      target_locale: tgtLoc,
      source_direction: inferDirection(srcLoc),
      target_direction: inferDirection(tgtLoc),
      total: Number(segRes.total_matching ?? items.length),
      offset: Number(segRes.offset ?? 0),
      limit: Number(segRes.limit ?? 500),
      progress: mapProgress(docMeta.progress as Record<string, unknown> | undefined),
      items,
    };
  },

  acquireLease: (segmentId: string) =>
    requestJson<{ segment_id: string; lease_expires_at: string; current_revision_no: number }>(
      `/api/v1/segments/${segmentId}/lease`,
      { method: "POST" }
    ),

  saveSegmentTarget: async (
    segmentId: string,
    body: {
      target_text: string;
      status: SegmentStatus;
      based_on_revision_no: number;
      idempotency_key: string;
      propagate_repetitions?: boolean;
    }
  ) => {
    const raw = await requestJson<Record<string, unknown>>(`/api/v1/segments/${segmentId}/target`, {
      method: "PUT",
      body: JSON.stringify(body),
    });
    const seg = mapSegment(raw.segment as Record<string, unknown>);
    const docMeta = await requestJson<Record<string, unknown>>(`/api/v1/documents/${seg.document_version_id}`);
    return {
      segment: seg,
      idempotent_replay: Boolean(raw.idempotent_replay),
      propagated_segment_ids: (raw.propagated_segment_ids as string[]) || [],
      progress: mapProgress(docMeta.progress as Record<string, unknown> | undefined),
    };
  },

  getSegmentAssistance: async (segmentId: string): Promise<SegmentAssistanceResponse> => {
    const raw = await requestJson<Record<string, unknown>>(
      `/api/v1/segments/${segmentId}/assistance`
    );
    const revs = ((raw.revisions as Array<Record<string, unknown>>) || []).map((r) => ({
      revision_no: Number(r.revision_no),
      target_text: String(r.target_text ?? ""),
      status: String(r.status ?? ""),
      change_kind: String(r.origin ?? r.change_kind ?? "manual"),
      created_by_id: (r.author_id as string | null) ?? null,
      created_at: String(r.created_at ?? ""),
    }));
    return {
      segment_id: String(raw.segment_id ?? segmentId),
      tm_matches: (raw.tm_matches as TmHitDto[]) || [],
      recognized_terms: (raw.recognized_terms as SegmentAssistanceResponse["recognized_terms"]) || [],
      revisions: revs,
    };
  },

  getDocumentQa: (documentId: string) =>
    requestJson<{
      document_id: string;
      total_open_errors: number;
      total_open_warnings: number;
      export_ready: boolean;
      findings: Array<{
        id: string;
        segment_id: string;
        segment_ordinal: number;
        rule_id: string;
        severity: string;
        category: string;
        message: string;
        status: string;
        can_override: boolean;
        overridden_reason: string | null;
      }>;
    }>(`/api/v1/documents/${documentId}/qa`),

  overrideQaFinding: (findingId: string, reason: string) =>
    requestJson<Record<string, unknown>>(`/api/v1/qa-findings/${findingId}/override`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),

  getDocumentPreview: async (documentId: string): Promise<PreviewResponse> => {
    const [docMeta, raw] = await Promise.all([
      requestJson<Record<string, unknown>>(`/api/v1/documents/${documentId}`),
      requestJson<Record<string, unknown>>(`/api/v1/documents/${documentId}/preview`),
    ]);
    const blocks = ((raw.blocks as Array<Record<string, unknown>>) || []).map((b) => ({
      node_id: String(b.node_id),
      story_kind: String(b.story_kind ?? "body"),
      node_type: String(b.block_kind ?? "paragraph"),
      style_name: b.heading_level ? `Heading ${b.heading_level}` : null,
      breadcrumb: String(b.breadcrumb ?? ""),
      table_coord: (b.table_coords as Record<string, number> | null) ?? null,
      segments: ((b.segments as Array<Record<string, unknown>>) || []).map((s) => ({
        segment_id: String(s.segment_id),
        ordinal: Number(s.ordinal),
        status: (s.status as SegmentStatus) || "untranslated",
        display_text: String(s.display_plain ?? s.source_plain ?? ""),
        source_plain: String(s.source_plain ?? ""),
        target_plain: String(s.target_plain ?? ""),
        has_blocking_qa: Boolean(s.has_blocking_qa),
      })),
    }));
    return {
      document_id: documentId,
      version_id: String(docMeta.source_file_version_id ?? ""),
      fidelity_tier: Number(raw.fidelity_tier ?? 1),
      fidelity_label: String(raw.fidelity_label ?? "Tier 1 — Structural Preview"),
      source_direction: inferDirection(String(docMeta.source_locale ?? "en-US")),
      target_direction: inferDirection(String(docMeta.target_locale ?? "fr-FR")),
      blocks,
    };
  },

  exportDocx: async (documentId: string, requireAllConfirmed = false): Promise<ExportResult> => {
    const raw = await requestJson<Record<string, unknown>>(
      `/api/v1/documents/${documentId}/export`,
      {
        method: "POST",
        body: JSON.stringify({ require_all_confirmed: requireAllConfirmed }),
      }
    );
    const val = (raw.validation as Record<string, unknown>) || {};
    return {
      artifact_id: String(raw.export_artifact_id ?? ""),
      filename: String(raw.export_filename ?? "export.docx"),
      sha256: String(raw.export_sha256 ?? ""),
      size_bytes: Number(val.archive_size_bytes ?? raw.size_bytes ?? 0),
      modified_parts: (raw.modified_parts as string[]) || [],
      validation: {
        valid: Boolean(val.valid ?? true),
        checked_parts: Number(val.xml_parts_parsed ?? 0),
        untouched_parts_verified: Number(raw.untouched_parts_count ?? 0),
        errors: (val.errors as string[]) || [],
      },
      download_url: resolveApiUrl(String(raw.download_url ?? "")),
    };
  },

  exportXliff: async (documentId: string): Promise<ExportResult> => {
    const raw = await requestJson<Record<string, unknown>>(
      `/api/v1/documents/${documentId}/export-xliff`,
      { method: "POST" }
    );
    return {
      artifact_id: String(raw.export_artifact_id ?? ""),
      filename: String(raw.export_filename ?? "export.xlf"),
      sha256: String(raw.sha256 ?? ""),
      size_bytes: 0,
      download_url: resolveApiUrl(String(raw.download_url ?? "")),
    };
  },

  getAuditLog: async (projectId: string) => {
    const raw = await requestJson<{
      items: Array<{
        id: string;
        action: string;
        entity_type: string;
        entity_id: string;
        actor_id: string | null;
        summary?: string;
        details: Record<string, unknown>;
        created_at: string;
      }>;
    }>(`/api/v1/projects/${projectId}/audit`);
    return raw.items || [];
  },

  searchConcordance: async (tmId: string, query: string): Promise<TmHitDto[]> => {
    const raw = await requestJson<{ items: TmHitDto[] }>(
      `/api/v1/tms/${tmId}/concordance?q=${encodeURIComponent(query)}`
    );
    return raw.items || [];
  },

  importTmx: (tmId: string, file: File, conflictPolicy: string) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("conflict_policy", conflictPolicy);
    return requestJson<{
      total_tus_read: number;
      inserted: number;
      updated: number;
      exact_duplicates_skipped: number;
      conflicts_detected: number;
    }>(`/api/v1/tms/${tmId}/import-tmx`, { method: "POST", body: fd });
  },

  addConcept: (
    tbId: string,
    body: {
      domain?: string;
      definition?: string;
      terms: Array<{ locale: string; term_text: string; status: string }>;
    }
  ) =>
    requestJson<{ concept_id: string }>(
      `/api/v1/termbases/${tbId}/concepts`,
      { method: "POST", body: JSON.stringify(body) }
    ),

  importTermbase: (tbId: string, file: File, sourceLocale: string, targetLocale: string) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("source_locale", sourceLocale);
    fd.append("target_locale", targetLocale);
    return requestJson<{ concepts_imported: number; terms_imported: number }>(
      `/api/v1/termbases/${tbId}/import`,
      { method: "POST", body: fd }
    );
  },
};
