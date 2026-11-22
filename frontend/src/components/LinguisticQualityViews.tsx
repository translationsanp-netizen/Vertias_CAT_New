import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  BarChart3,
  ClipboardCheck,
  RefreshCw,
  Scale,
  ShieldAlert,
  Users,
} from "lucide-react";
import { api } from "../api/client";
import { ApiClientError } from "../types/cat";
import type {
  QualityAnalyticsResponse,
  QualityCalibrationExerciseDto,
  QualityCategoryRowDto,
  QualityEvaluationDto,
  QualityFrameworkDto,
  QualityScoringProfileDto,
  QualitySeverity,
  QualitySegmentFindingsResponse,
} from "../types/cat";

/* ── Presentation helpers (exported for tests) ────────────────────────────── */

export const MQM_SEVERITIES: QualitySeverity[] = ["critical", "major", "minor", "neutral"];

/** Severity ordering used for "worst first" lists. Never used as a score. */
export const SEVERITY_ORDER: Record<QualitySeverity, number> = {
  critical: 0,
  major: 1,
  minor: 2,
  neutral: 3,
};

/**
 * How a score is described to a human.
 *
 * A score is *penalty points*: **lower is better**, and a threshold is a ceiling. Calling a low number
 * "bad" or a high number "good" is the single most common way an MQM dashboard lies, so the wording says
 * "penalty" everywhere and never "quality percentage".
 */
export function scoreLabel(
  milli: number | null | undefined,
  thresholdMilli: number | null | undefined
): string {
  if (milli == null) return "Not scored yet";
  const score = (milli / 1000).toFixed(3);
  if (thresholdMilli == null) return score;
  return `${score} / threshold ${(thresholdMilli / 1000).toFixed(3)}`;
}

export function outcomeBadgeClass(outcome: string | null | undefined): string {
  switch (outcome) {
    case "pass":
      return "badge badge-success";
    case "fail":
      return "badge badge-danger";
    case "pending":
      return "badge badge-warning";
    default:
      return "badge";
  }
}

export function evaluationStateLabel(state: string | null | undefined): string {
  switch (state) {
    case "draft":
      return "Draft (not submitted)";
    case "submitted":
      return "Submitted";
    case "locked":
      return "Locked";
    case "reopened":
      return "Reopened";
    case "superseded":
      return "Superseded evidence";
    default:
      return "Unknown";
  }
}

export function evaluationStateBadgeClass(state: string | null | undefined): string {
  switch (state) {
    case "locked":
      return "badge badge-navy";
    case "submitted":
      return "badge badge-blue";
    case "reopened":
      return "badge badge-warning";
    case "superseded":
      return "badge";
    case "draft":
      return "badge badge-warning";
    default:
      return "badge";
  }
}

/**
 * The threshold verdict, stated as the comparison the engine actually performs.
 *
 * Equality **passes**: the rule is "fail when the score exceeds the threshold", so a score exactly at the
 * threshold is a pass. Rendering "at threshold" as a failure would contradict the stored outcome.
 */
export function thresholdVerdict(
  milli: number | null | undefined,
  thresholdMilli: number | null | undefined
): string {
  if (milli == null || thresholdMilli == null) return "No threshold to compare";
  if (milli > thresholdMilli) return `Over the ceiling by ${((milli - thresholdMilli) / 1000).toFixed(3)}`;
  if (milli === thresholdMilli) return "Exactly at the ceiling (equal passes)";
  return `Under the ceiling by ${((thresholdMilli - milli) / 1000).toFixed(3)}`;
}

/**
 * Human-readable normalisation. The score means nothing without it: 26 points over 25 words and over
 * 25 000 words are not the same finding.
 */
export function normalisationLabel(normalisation: string | null | undefined): string {
  switch (normalisation) {
    case "per_1000_words":
      return "Penalty points per 1 000 words";
    case "per_1000_segments":
      return "Penalty points per 1 000 segments";
    case "per_segment":
      return "Penalty points per segment";
    case "raw":
      return "Raw penalty points (not normalised)";
    default:
      return normalisation ? normalisation : "Normalisation not declared";
  }
}

/** Agreement is only reported when it exists; a missing κ is never rendered as 1.0 or 0.0. */
export function agreementLabel(milli: number | null | undefined, reason: string | null | undefined): string {
  if (milli == null) {
    return reason
      ? `Not computable — ${reason.replace(/_/g, " ")}`
      : "Not computable from the submissions recorded";
  }
  return (milli / 1000).toFixed(3);
}

export function describeQualityError(err: unknown): string {
  if (err instanceof ApiClientError) return err.message;
  return err instanceof Error ? err.message : "The request failed.";
}

/** Frameworks and profiles are configuration, so only managers may write them. */
export function canConfigureQuality(role: string): boolean {
  return role === "admin" || role === "pm" || role === "platform_admin";
}

/**
 * Whether to offer the reviewer workspace actions.
 *
 * A reviewer records findings on *their own* evaluation; a manager may lock, reopen and adjudicate. The
 * server enforces this too — the flag only decides whether a button is worth showing.
 */
export function canReviewQuality(role: string): boolean {
  return role === "reviewer" || role === "pm" || role === "admin" || role === "platform_admin";
}

export function mayAdjudicate(role: string): boolean {
  return role === "pm" || role === "admin" || role === "platform_admin";
}

/**
 * Reading the quality record is an internal-workspace right, mirroring the server's ``require_view``.
 *
 * Calibration rounds are readable by every internal role — a participant has to see the round they were
 * invited to — but *identities* in them are a manager-only detail, decided server-side and mirrored here by
 * ``role_visible_identities``.
 */
export function canReadQuality(role: string): boolean {
  return role !== "client";
}

/** Total defect count (critical+major+minor). Neutrals are observations, not defects. */
export function defectTotal(row: QualityCategoryRowDto): number {
  return (
    (row.severities?.critical ?? 0) + (row.severities?.major ?? 0) + (row.severities?.minor ?? 0)
  );
}

/* ── Sub-views ────────────────────────────────────────────────────────────── */

const SectionCard: React.FC<{
  title: string;
  subtitle?: string;
  icon?: React.ReactNode;
  testId?: string;
  children: React.ReactNode;
}> = ({ title, subtitle, icon, testId, children }) => (
  <section className="card" data-testid={testId}>
    <div className="card-header">
      <h2 className="card-title">
        {icon}
        {title}
      </h2>
      {subtitle && <span className="kpi-meta">{subtitle}</span>}
    </div>
    <div className="card-body">{children}</div>
  </section>
);

const EvaluationRow: React.FC<{
  evaluation: QualityEvaluationDto;
  onSelect?: (evaluation: QualityEvaluationDto) => void;
}> = ({ evaluation, onSelect }) => (
  <tr
    data-testid={`quality-evaluation-row-${evaluation.id}`}
    style={{ cursor: onSelect ? "pointer" : undefined }}
    onClick={onSelect ? () => onSelect(evaluation) : undefined}
  >
    <td>
      {evaluation.reviewer_name ?? "Unassigned"}
      {evaluation.final && (
        <span className="badge badge-navy" style={{ marginLeft: 6, fontSize: 10 }}>
          FINAL
        </span>
      )}
    </td>
    <td>
      <span className={evaluationStateBadgeClass(evaluation.state)}>
        {evaluationStateLabel(evaluation.state)}
      </span>
    </td>
    <td>{scoreLabel(evaluation.normalised_score_milli, evaluation.threshold_milli)}</td>
    <td>
      <span className={outcomeBadgeClass(evaluation.outcome)}>{evaluation.outcome}</span>
    </td>
    <td>{evaluation.weighted_points}</td>
    <td style={{ whiteSpace: "nowrap" }}>
      {MQM_SEVERITIES.map((severity) =>
        evaluation.severity_totals?.[severity] ? (
          <span
            key={severity}
            className={`badge mqm-badge mqm-${severity}`}
            style={{ marginRight: 4, fontSize: 10 }}
          >
            {evaluation.severity_totals[severity]} {severity}
          </span>
        ) : null
      )}
    </td>
    <td style={{ whiteSpace: "nowrap" }}>v{evaluation.version}</td>
  </tr>
);

const CATEGORY_COLUMNS: QualitySeverity[] = ["critical", "major", "minor", "neutral"];

export const QualityAnalyticsPanel: React.FC<{ analytics: QualityAnalyticsResponse | null }> = ({
  analytics,
}) => {
  if (!analytics) {
    return <p className="kpi-meta">No quality analytics have been loaded.</p>;
  }
  const { summary, categories, trends, improvement } = analytics;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }} data-testid="quality-analytics">
      <div className="kpi-grid">
        <div className="kpi-card">
          <span className="kpi-label">Evaluations</span>
          <strong className="kpi-value">{summary.evaluations}</strong>
          <span className="kpi-meta">{summary.locked_evaluations} locked</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Passing</span>
          <strong className="kpi-value">{summary.passing_evaluations}</strong>
          <span className="kpi-meta">{summary.failing_evaluations} failing</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Average penalty</span>
          <strong className="kpi-value">
            {summary.average_normalised_score_milli == null
              ? "—"
              : (summary.average_normalised_score_milli / 1000).toFixed(3)}
          </strong>
          <span className="kpi-meta">lower is better</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Critical findings</span>
          <strong className="kpi-value">{summary.severity_totals?.critical ?? 0}</strong>
          <span className="kpi-meta">{summary.severity_totals?.major ?? 0} major</span>
        </div>
      </div>

      <SectionCard
        title="Rejected categories (dominant defects)"
        subtitle={`${categories?.items?.length ?? 0} categories with recorded defects`}
        testId="quality-categories"
      >
        {categories?.items?.length ? (
          <table className="data-table">
            <thead>
              <tr>
                <th>Category</th>
                {CATEGORY_COLUMNS.map((severity) => (
                  <th key={severity}>{severity}</th>
                ))}
                <th>Defects</th>
              </tr>
            </thead>
            <tbody>
              {categories.items.map((row) => (
                <tr key={row.category}>
                  <td>{row.category}</td>
                  {CATEGORY_COLUMNS.map((severity) => (
                    <td key={severity}>{row.severities?.[severity] ?? 0}</td>
                  ))}
                  <td>
                    <strong>{defectTotal(row)}</strong>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p className="kpi-meta">
            No defects have been recorded yet. An empty list means nothing was evaluated — not that the
            translation is clean.
          </p>
        )}
      </SectionCard>

      <SectionCard
        title="Penalty trend"
        subtitle={`Bucket: ${trends?.bucket ?? "month"} · a mean of one evaluation is not a trend`}
        testId="quality-trends"
      >
        {trends?.items?.length ? (
          <table className="data-table">
            <thead>
              <tr>
                <th>Period</th>
                <th>Evaluations</th>
                <th>Average penalty</th>
                <th>Threshold breaches</th>
              </tr>
            </thead>
            <tbody>
              {trends.items.map((point) => (
                <tr key={point.bucket}>
                  <td>{point.bucket}</td>
                  <td>{point.evaluations}</td>
                  <td>
                    {point.average_normalised_score_milli == null
                      ? "—"
                      : (point.average_normalised_score_milli / 1000).toFixed(3)}
                  </td>
                  <td>{point.threshold_breaches}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p className="kpi-meta">No submitted evaluations in the window.</p>
        )}
      </SectionCard>

      <SectionCard
        title="Is quality improving?"
        subtitle="First vs latest evaluation of the same document — only comparable when there are two"
        testId="quality-improvement"
      >
        {improvement?.items?.length ? (
          <table className="data-table">
            <thead>
              <tr>
                <th>Document</th>
                <th>Evaluations</th>
                <th>First</th>
                <th>Latest</th>
                <th>Change</th>
              </tr>
            </thead>
            <tbody>
              {improvement.items.map((row) => {
                const item = row as Record<string, unknown>;
                const comparable = item.comparable === true;
                return (
                  <tr key={String(item.document_id)}>
                    <td style={{ fontFamily: "var(--font-mono)", fontSize: 11 }}>
                      {String(item.document_id).slice(0, 8)}…
                    </td>
                    <td>{String(item.evaluations ?? 0)}</td>
                    <td>{((Number(item.first_score_milli ?? 0)) / 1000).toFixed(3)}</td>
                    <td>{((Number(item.last_score_milli ?? 0)) / 1000).toFixed(3)}</td>
                    <td>
                      {comparable ? (
                        <span
                          className={
                            item.improved === true
                              ? "badge badge-success"
                              : item.improved === false
                                ? "badge badge-warning"
                                : "badge"
                          }
                        >
                          {Number(item.delta_milli) === 0
                            ? "unchanged"
                            : `${Number(item.delta_milli) > 0 ? "+" : ""}${(
                                Number(item.delta_milli) / 1000
                              ).toFixed(3)}`}
                        </span>
                      ) : (
                        <span className="kpi-meta">not comparable (one evaluation)</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        ) : (
          <p className="kpi-meta">No submitted evaluations yet.</p>
        )}
      </SectionCard>
    </div>
  );
};

/**
 * The main Phase 21 console: configuration, evaluations and analytics for one organisation.
 *
 * Three deliberate omissions:
 *
 * * no "quality score" without its normalisation — a bare number would invite comparing a per-segment
 *   penalty with a per-1 000-word penalty;
 * * no automatic adjudication button — a disagreement is settled by a named human with a reason;
 * * no client-facing figures here — client visibility is a separate, policy-gated summary endpoint.
 */
export const LinguisticQualityView: React.FC<{ currentRole: string }> = ({ currentRole }) => {
  const [frameworks, setFrameworks] = useState<QualityFrameworkDto[]>([]);
  const [profiles, setProfiles] = useState<QualityScoringProfileDto[]>([]);
  const [analytics, setAnalytics] = useState<QualityAnalyticsResponse | null>(null);
  const [calibration, setCalibration] = useState<QualityCalibrationExerciseDto[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const canConfigure = canConfigureQuality(currentRole);
  const canRead = canReadQuality(currentRole);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [frameworkRes, profileRes, analyticsRes, calibrationRes] = await Promise.all([
        api.listQualityFrameworks(),
        api.listQualityScoringProfiles(),
        api.getQualityAnalytics({ level: "project" }),
        canReadQuality(currentRole)
          ? api.listQualityCalibrationExercises()
          : Promise.resolve({ items: [] as QualityCalibrationExerciseDto[] }),
      ]);
      setFrameworks(frameworkRes.items);
      setProfiles(profileRes.items);
      setAnalytics(analyticsRes);
      setCalibration(calibrationRes.items);
    } catch (err) {
      setError(describeQualityError(err));
    } finally {
      setLoading(false);
    }
  }, [currentRole]);

  useEffect(() => {
    void load();
  }, [load]);

  const publishedFrameworks = useMemo(
    () => frameworks.filter((row) => row.published_version),
    [frameworks]
  );

  return (
    <div className="view-container" data-testid="linguistic-quality">
      <div className="view-header">
        <div>
          <h1 className="view-title">
            <ShieldAlert size={20} aria-hidden="true" /> Linguistic quality (MQM)
          </h1>
          <p className="kpi-meta">
            Human evaluation of translation quality, weighted by an explicit organisation policy. Scores
            are penalty points — lower is better — and are never blended with the deterministic QA gate.
          </p>
        </div>
        <button type="button" className="btn" onClick={() => void load()} data-testid="quality-refresh">
          <RefreshCw size={14} aria-hidden="true" /> Refresh
        </button>
      </div>

      {error && (
        <div className="banner banner-error" role="alert" data-testid="quality-error">
          <AlertTriangle size={15} aria-hidden="true" /> {error}
        </div>
      )}
      {loading && <p className="kpi-meta">Loading quality configuration and analytics…</p>}

      <SectionCard
        title="Evaluation frameworks"
        subtitle={`${frameworks.length} framework(s) · ${publishedFrameworks.length} published`}
        icon={<ClipboardCheck size={16} aria-hidden="true" />}
        testId="quality-frameworks"
      >
        {frameworks.length === 0 ? (
          <p className="kpi-meta">
            No framework has been configured. A framework is a closed, versioned taxonomy of categories and
            severities; publishing one is what makes it usable by an evaluation.
          </p>
        ) : (
          <table className="data-table">
            <thead>
              <tr>
                <th>Framework</th>
                <th>Key</th>
                <th>Published version</th>
                <th>Categories</th>
                <th>Definition digest</th>
              </tr>
            </thead>
            <tbody>
              {frameworks.map((row) => (
                <tr key={row.id} data-testid={`quality-framework-${row.framework_key}`}>
                  <td>{row.name}</td>
                  <td style={{ fontFamily: "var(--font-mono)", fontSize: 11 }}>{row.framework_key}</td>
                  <td>
                    {row.published_version ? (
                      <span className="badge badge-success">
                        v{row.published_version.version_number} published
                      </span>
                    ) : (
                      <span className="badge badge-warning">no published version</span>
                    )}
                  </td>
                  <td>{row.published_version?.category_count ?? "—"}</td>
                  <td style={{ fontFamily: "var(--font-mono)", fontSize: 10 }}>
                    {row.published_version
                      ? `${row.published_version.definition_sha256.slice(0, 12)}…`
                      : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {canConfigure && (
          <p className="kpi-meta" style={{ marginBottom: 0 }}>
            Published versions are immutable. Changing a weight or a category means publishing a new
            version; existing evaluations keep the version they were scored with.
          </p>
        )}
      </SectionCard>

      <SectionCard
        title="Scoring profiles"
        subtitle={`${profiles.length} profile(s) · weights, normalisation and thresholds`}
        icon={<Scale size={16} aria-hidden="true" />}
        testId="quality-profiles"
      >
        {profiles.length === 0 ? (
          <p className="kpi-meta">
            No scoring profile has been configured. Without one, a finding has no weight and no evaluation
            can be scored.
          </p>
        ) : (
          <table className="data-table">
            <thead>
              <tr>
                <th>Profile</th>
                <th>Version</th>
                <th>Normalisation</th>
                <th>Fail above</th>
                <th>Critical / major limits</th>
              </tr>
            </thead>
            <tbody>
              {profiles.map((row) => (
                <tr key={row.id} data-testid={`quality-profile-${row.profile_key}`}>
                  <td>{row.name}</td>
                  <td>
                    {row.published_version ? (
                      <span className="badge badge-success">v{row.published_version.version_number}</span>
                    ) : (
                      <span className="badge badge-warning">unpublished</span>
                    )}
                  </td>
                  <td>{normalisationLabel(row.published_version?.normalisation)}</td>
                  <td>
                    {row.published_version
                      ? (row.published_version.fail_above_milli / 1000).toFixed(3)
                      : "—"}
                  </td>
                  <td>
                    {row.published_version
                      ? `${row.published_version.critical_limit ?? "no limit"} / ${
                          row.published_version.major_limit ?? "no limit"
                        }`
                      : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </SectionCard>

      <SectionCard
        title="Analytics"
        subtitle={
          analytics
            ? `${analytics.summary.evaluations} evaluation(s) across ${analytics.summary.scoped_projects} project(s)`
            : "Not loaded"
        }
        icon={<BarChart3 size={16} aria-hidden="true" />}
        testId="quality-analytics-section"
      >
        <QualityAnalyticsPanel analytics={analytics} />
      </SectionCard>

      {canRead && (
        <SectionCard
          title="Reviewer calibration"
          subtitle={
            analytics?.role_visible_identities === true
              ? "Named participants (manager view)"
              : "Participants are anonymised for your role"
          }
          icon={<Users size={16} aria-hidden="true" />}
          testId="quality-calibration"
        >
          {calibration.length === 0 ? (
            <p className="kpi-meta">
              No calibration round has been opened. Calibration compares several reviewers on the same
              reference work; with a single rater, agreement is reported as not computable rather than as
              perfect agreement.
            </p>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              {calibration.map((exercise) => (
                <div key={exercise.id} data-testid={`quality-calibration-${exercise.id}`}>
                  <strong>{exercise.name}</strong>{" "}
                  <span className="badge">{exercise.state}</span>
                  <table className="data-table" style={{ marginTop: 6 }}>
                    <thead>
                      <tr>
                        <th>Reviewer</th>
                        <th>Exact agreement</th>
                        <th>Adjacent agreement</th>
                        <th>κ</th>
                      </tr>
                    </thead>
                    <tbody>
                      {exercise.submissions.map((submission) => (
                        <tr key={submission.id}>
                          <td>
                            {analytics?.role_visible_identities === true && submission.reviewer_name
                              ? submission.reviewer_name
                              : "Anonymised reviewer"}
                          </td>
                          <td>
                            {submission.exact_agreement_milli == null
                              ? "—"
                              : (submission.exact_agreement_milli / 1000).toFixed(3)}
                          </td>
                          <td>
                            {submission.adjacent_agreement_milli == null
                              ? "—"
                              : (submission.adjacent_agreement_milli / 1000).toFixed(3)}
                          </td>
                          <td>{agreementLabel(submission.kappa_milli, submission.unavailable_reason)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ))}
            </div>
          )}
        </SectionCard>
      )}

      <p className="kpi-meta" data-testid="quality-scope-note">
        Deterministic QA findings remain a separate signal. A passing MQM evaluation never clears a blocking
        QA error, and a clean QA run is never presented as evidence of linguistic quality.
      </p>
    </div>
  );
};

/* ── Document-level panel (used by the editor's MQM dock tab) ─────────────── */

export const DocumentQualityPanel: React.FC<{
  documentId: string;
  currentRole: string;
  onEvaluationsLoaded?: (evaluations: QualityEvaluationDto[]) => void;
}> = ({ documentId, currentRole, onEvaluationsLoaded }) => {
  const [evaluations, setEvaluations] = useState<QualityEvaluationDto[]>([]);
  const [selected, setSelected] = useState<QualityEvaluationDto | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.listDocumentEvaluations(documentId);
      setEvaluations(res.items);
      onEvaluationsLoaded?.(res.items);
      setSelected((prev) => res.items.find((row) => row.id === prev?.id) ?? null);
    } catch (err) {
      setError(describeQualityError(err));
    } finally {
      setLoading(false);
    }
  }, [documentId, onEvaluationsLoaded]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div data-testid="document-quality-panel">
      {error && (
        <div className="banner banner-error" role="alert" data-testid="document-quality-error">
          <AlertTriangle size={14} aria-hidden="true" /> {error}
        </div>
      )}
      {loading && <p className="kpi-meta">Loading quality evaluations…</p>}
      {!loading && evaluations.length === 0 && (
        <p className="kpi-meta">
          This document has no human quality evaluation. An MQM score only exists once a reviewer records
          findings and submits — nothing is inferred from the deterministic QA result.
        </p>
      )}
      {evaluations.length > 0 && (
        <table className="data-table">
          <thead>
            <tr>
              <th>Reviewer</th>
              <th>State</th>
              <th>Penalty / threshold</th>
              <th>Outcome</th>
              <th>Points</th>
              <th>Severities</th>
              <th>Version</th>
            </tr>
          </thead>
          <tbody>
            {evaluations.map((row) => (
              <EvaluationRow key={row.id} evaluation={row} onSelect={setSelected} />
            ))}
          </tbody>
        </table>
      )}
      {selected && (
        <div style={{ marginTop: 10 }} data-testid="document-quality-selected">
          <p className="kpi-meta" style={{ marginTop: 0 }}>
            {evaluationStateLabel(selected.state)} · {thresholdVerdict(
              selected.normalised_score_milli,
              selected.threshold_milli
            )}{" "}
            · {selected.segments_evaluated} segment(s) / {selected.words_evaluated} word(s) evaluated
            {canReviewQuality(currentRole) ? "" : " (read-only for your role)"}
          </p>
        </div>
      )}
    </div>
  );
};

/* ── Segment finding panel (click-through from the editor badge) ──────────── */

export const SegmentQualityFindingsPanel: React.FC<{
  segmentId: string;
  findings: QualitySegmentFindingsResponse | null;
  loading?: boolean;
  error?: string | null;
}> = ({ segmentId, findings, loading = false, error = null }) => {
  if (error) {
    return (
      <div className="banner banner-error" role="alert" data-testid="segment-quality-error">
        <AlertTriangle size={14} aria-hidden="true" /> {error}
      </div>
    );
  }
  if (loading) {
    return <p className="kpi-meta">Loading human findings…</p>;
  }
  if (!findings || findings.segment_id !== segmentId) {
    return (
      <p className="kpi-meta">
        Select a segment to see its human linguistic-quality findings.
      </p>
    );
  }
  const document = findings.quality?.document;
  return (
    <div className="mqm-panel" data-testid="segment-quality-findings">
      <div>
        <strong>Segment #{findings.ordinal}</strong>{" "}
        <span className="badge">r{findings.revision_no}</span>{" "}
        {document?.latest_state && (
          <span className={evaluationStateBadgeClass(document.latest_state)}>
            {evaluationStateLabel(document.latest_state)}
          </span>
        )}
      </div>
      {document?.latest_score != null && (
        <p className="kpi-meta" style={{ margin: 0 }}>
          Document penalty {scoreLabel(document.latest_score * 1000, (document.latest_threshold ?? 0) * 1000)}{" "}
          · {thresholdVerdict((document.latest_score ?? 0) * 1000, (document.latest_threshold ?? 0) * 1000)}
        </p>
      )}
      {findings.items.length === 0 && (
        <p className="kpi-meta" style={{ margin: 0 }}>
          {findings.evidence.length > 0
            ? // The segment has history: something *was* recorded and has since been settled by a
              // superseded evaluation. Saying "no reviewer recorded one" here would be false.
              `No open human finding on this segment. ${findings.evidence.length} finding(s) were recorded and are retained below as evidence of a dispute that was settled — a settled finding is not outstanding work, and it is not a certification that the segment is correct.`
            : "No open human finding on this segment. That means no reviewer recorded one — it is not a certification that the segment is correct."}
        </p>
      )}
      {findings.items.map((finding) => (
        <article
          key={finding.id}
          className={`mqm-panel-item mqm-${finding.severity}`}
          data-testid={`segment-quality-finding-${finding.id}`}
        >
          <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
            <span className={`badge mqm-badge mqm-${finding.severity}`}>{finding.severity}</span>
            <strong style={{ fontSize: 12 }}>
              {finding.category}
              {finding.subcategory ? ` / ${finding.subcategory}` : ""}
            </strong>
            <span
              className={
                finding.resolution === "open"
                  ? "badge mqm-badge"
                  : "badge mqm-badge mqm-settled"
              }
              data-testid={`segment-quality-resolution-${finding.id}`}
              title={
                finding.resolution === "open"
                  ? "Outstanding: this finding still needs a decision."
                  : "Settled: retained as evidence, not counted in the editor badge."
              }
            >
              {finding.resolution}
            </span>
            <span className="kpi-meta" style={{ marginLeft: "auto" }}>
              {finding.reviewer_name ?? "Reviewer"} · {finding.evaluation_state}
            </span>
          </div>
          <p style={{ margin: "6px 0 0", fontSize: 12 }}>{finding.explanation}</p>
          <div style={{ marginTop: 6, fontSize: 11, color: "var(--text-muted)" }}>
            <div>
              <em>Source evidence:</em> {finding.evidence_source_text || "(empty)"}
            </div>
            <div>
              <em>Target evidence:</em> {finding.evidence_target_text || "(empty)"}
            </div>
            {finding.internal_note ? (
              <div data-testid={`segment-quality-internal-note-${finding.id}`}>
                <em>Internal note (never shared with a client):</em> {finding.internal_note}
              </div>
            ) : null}
          </div>
        </article>
      ))}
      {findings.evidence.length > 0 && (
        <details data-testid="segment-quality-evidence">
          <summary style={{ cursor: "pointer", fontSize: 11.5 }}>
            Superseded evidence ({findings.evidence.length}) — retained, not actionable
          </summary>
          <ul style={{ margin: "6px 0 0 16px", fontSize: 11.5 }}>
            {findings.evidence.map((finding) => (
              <li key={finding.id}>
                {finding.severity} · {finding.category} · {finding.explanation}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
};
