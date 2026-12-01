#!/usr/bin/env python3
"""Fail the CI step unless the live PostgreSQL 16 migration suite really ran.

`pytest` exits 0 when a test is *skipped*, and the PostgreSQL 16 suite skips itself when
neither `TMU_CAT_TEST_POSTGRES_URL` nor `pgserver` is available. A green step that only
skipped its tests would be a false claim of migration evidence, so this checker reads the
JUnit XML produced by the run and fails on any skip, failure, empty run, or a missing
migration-0020/0021/0022/0023/0024/0025/0026/0027/0028/0029/0030/0031/0032/0033/0034/0035, the Phase 18,
the Phase 19, the Phase 20 or the Phase 21 test case.

Usage: verify_pg16_migrations.py <junit.xml> [required-test-substring ...]
"""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET

DEFAULT_REQUIRED = (
    "test_pg16_migration_0020_sdlxliff_constraint_and_downgrade_guard",
    "test_pg16_migration_0021_xliff2_constraint_and_downgrade_guard",
    "test_pg16_migration_0022_mqxliff_constraint_and_downgrade_guard",
    "test_pg16_migration_0023_mxliff_constraint_and_downgrade_guard",
    "test_pg16_migration_0024_txlf_constraint_and_downgrade_guard",
    "test_pg16_migration_0025_xliff21_constraint_and_downgrade_guard",
    "test_pg16_migration_0026_xliff22_constraint_and_downgrade_guard",
    "test_pg16_migration_0027_android_resources_constraint_and_downgrade_guard",
    "test_pg16_migration_0028_apple_localization_constraint_and_downgrade_guard",
    "test_pg16_migration_0029_delivery_attestation_kind_fk_and_downgrade_guard",
    "test_pg16_migration_0030_workflow_orchestration_constraints_and_downgrade_guard",
    "test_pg16_migration_0031_upgrade_downgrade_and_fail_closed_guard",
    "test_pg16_notification_delivery_migration_and_fail_closed_downgrade",
    "test_pg16_migration_chain_from_phase18_head_applies_cleanly",
    "test_pg16_delivery_constraints_are_enforced_by_the_database",
    "test_pg16_concurrent_workers_claim_each_delivery_once",
    "test_pg16_operational_lock_prevents_overlapping_cycles",
    "test_pg16_database_constraints_reject_duplicate_identity_and_bad_state",
    "test_pg16_concurrent_workers_are_disjoint_and_never_double_escalate",
    "test_pg16_concurrent_discovery_creates_exactly_one_lease_per_stage",
    "test_pg16_tenant_isolation_of_calendars_and_escalations",
    "test_pg16_scheduling_migration_and_fail_closed_downgrade",
    "test_pg16_migration_chain_from_phase19_head_applies_cleanly",
    "test_pg16_one_execution_per_window_is_enforced_by_the_database",
    "test_pg16_concurrent_ticks_claim_each_window_exactly_once",
    "test_pg16_retry_claim_is_atomic_and_keeps_one_row",
    "test_pg16_tenant_isolation_is_structural",
    # Phase 20 reliability corrections: leases, conditional recovery and the recovery race.
    "test_pg16_just_in_time_lease_covers_execution_and_renewal_is_owner_fenced",
    "test_pg16_recovery_leaves_alone_a_window_whose_worker_finishes_first",
    "test_pg16_concurrent_recovery_transitions_each_execution_exactly_once",
    # Follow-up review: tick-lock renewal, dry-run non-mutation and global-vs-tenant exclusion.
    "test_pg16_tick_lock_renewal_is_owner_fenced",
    "test_pg16_a_renewed_tick_lock_keeps_a_concurrent_tick_out",
    "test_pg16_a_dry_run_never_recovers_claims_or_touches_an_expired_execution",
    "test_pg16_a_global_tick_defers_a_scope_a_tenant_tick_holds",
    "test_pg16_a_tenant_tick_is_refused_for_a_scope_a_global_tick_holds",
    "test_pg16_concurrent_global_and_tenant_ticks_never_duplicate_work_or_recovery",
    # Final P1: an expired scope lease is never renewable, not even by its own owner.
    "test_pg16_an_expired_scope_lease_can_never_be_renewed_by_its_own_owner",
    "test_pg16_concurrent_renewal_after_expiry_yields_exactly_one_owner",
    # Phase 21: linguistic quality (MQM) migration, constraints, concurrency and tenant isolation.
    "test_pg16_quality_migration_and_fail_closed_downgrade",
    "test_pg16_migration_chain_from_phase20_head_applies_cleanly",
    "test_pg16_quality_constraints_are_enforced_by_the_database",
    "test_pg16_concurrent_evaluation_updates_advance_the_version_exactly_once",
    "test_pg16_quality_tenant_isolation_is_structural",
    # Phase 21 review corrections: canonical pair identity, a real merged outcome, document-level scope.
    "test_pg16_adjudication_pair_migration_is_additive_and_fails_closed",
    "test_pg16_analytics_scope_is_document_level_not_project_level",
    # Phase 21 acceptance correction: the editor badge counts *open* findings only, and the click-through
    # panel and the badge are derived from the same SQL predicate.
    "test_pg16_editor_signal_counts_only_open_findings",
    # Phase 21 P2 correction: the editor window aggregates only the requested segment ids.
    "test_pg16_window_scope_aggregates_only_the_requested_segments",
    # Phase 22: reproducible report snapshots, their constraints, concurrency and tenant isolation.
    "test_pg16_report_snapshot_migration_is_additive_and_fails_closed",
    "test_pg16_report_snapshot_migration_chain_from_phase21_head_applies_cleanly",
    "test_pg16_report_snapshot_constraints_are_enforced_by_the_database",
    "test_pg16_stored_payload_round_trips_so_the_hash_still_verifies",
    "test_pg16_concurrent_snapshots_of_one_period_all_commit_with_the_same_digest",
    "test_pg16_reporting_tenant_isolation_is_structural",
    # Phase 22 review corrections: the stage-authorisation predicate and the mixed-package aggregate must be
    # PostgreSQL SQL, not SQLite-shaped SQL — the NULL-assignee semantics in particular only fail on a server.
    "test_pg16_reporting_stage_and_package_scopes_run_on_postgresql",
    # Phase 23: subscriptions are policy, executions are ledger, and the report stays a Phase 22 snapshot.
    # Only a server can prove the additive 0037 migration, the exactly-one-report-per-window guarantee under
    # two concurrent ticks, the fail-closed downgrade and the structural tenant isolation.
    "test_pg16_report_subscription_migration_is_additive_and_fails_closed",
    "test_pg16_report_subscription_migration_chain_from_phase22_head_applies_cleanly",
    "test_pg16_one_window_can_never_produce_two_executions",
    "test_pg16_one_execution_can_never_produce_two_reports",
    "test_pg16_concurrent_ticks_claim_a_window_once",
    "test_pg16_report_subscription_tenant_isolation_is_structural",
    # Phase 23 review: crash atomicity. The provenance must be committed with the snapshot's INSERT, and a
    # worker that died between that commit and finalisation must be *reconciled* (one snapshot, one ledger
    # event, even with two recoverers racing) rather than regenerated or abandoned.
    "test_pg16_snapshot_provenance_is_present_in_the_same_statement_as_the_insert",
    "test_pg16_recovery_reconciles_a_snapshot_committed_before_finalisation",
    # Phase 23 review, third round: recovery must *finish* the window, not only adopt its report.
    "test_pg16_recovery_resumes_distribution_exactly_once_per_recipient_and_channel",
    # Phase 24: identity federation. Only a server proves the additive 0038 migration (88 -> 95 tables), the
    # fail-closed downgrade while a link or a provider is still live, the per-tenant uniqueness of a subject,
    # the single-use authorization state and the idempotent SCIM create under concurrency.
    "test_pg16_identity_federation_migration_is_additive_and_fails_closed",
    "test_pg16_identity_link_uniqueness_is_scoped_per_tenant",
    "test_pg16_one_issuer_per_tenant_and_one_active_provider_key",
    "test_pg16_external_ids_are_unique_per_tenant_and_per_user",
    "test_pg16_concurrent_callbacks_consume_an_authorization_state_exactly_once",
    # Review round 1: the authorization state is bound to the browser that started it, and the binding is
    # enforced by the consuming query — a wrong or missing binding is refused *without* consuming the state.
    "test_pg16_a_authorization_state_is_bound_to_one_browser",
    "test_pg16_concurrent_scim_creates_are_idempotent_by_external_id",
    # A role mapping and the provider/token state machines are closed vocabularies, and both are wider than
    # SQLite would ever complain about — the 20-character token prefix only overflowed on PostgreSQL.
    "test_pg16_a_group_mapping_cannot_store_a_reserved_or_unknown_role",
    "test_pg16_provider_and_token_vocabularies_are_server_side",
    # Tenant isolation is structural, revocation must reach sessions, and the secret ciphertext must be bound
    # to its own row by AAD so a copied value cannot be decrypted elsewhere.
    "test_pg16_tenant_scoping_is_structural_in_sql",
    "test_pg16_deactivation_revokes_sessions_and_unlink_does_too",
    "test_pg16_provider_secret_ciphertext_is_bound_to_its_row",
    "test_pg16_scim_token_columns_never_hold_the_raw_value",
    # Review round 2: the approved deployment serves the application and the API from two different origins, so
    # the callback URL must come from the API's origin and no single setting may stand in for both.
    "test_pg16_the_public_origins_are_validated_by_the_server_deployment_settings",
    # Phase 25: the API platform. Only a server proves the additive 0039 migration (six tables, nothing retyped),
    # both fail-closed downgrade guards live and inert, the closed scope vocabulary enforced by a CHECK the
    # application can never bypass, an increment that is atomic under real concurrent connections (a
    # read-modify-write was measured losing updates and allowing every request against a limit of five), the
    # `SKIP LOCKED` bidding that makes concurrent webhook runners take disjoint batches, and structural tenancy.
    "test_pg16_the_0039_api_platform_migration_is_additive_and_fails_closed",
    "test_pg16_an_inert_endpoint_does_not_block_a_downgrade",
    "test_pg16_the_scope_vocabulary_is_closed_in_the_database",
    "test_pg16_concurrent_rate_limit_increments_lose_no_counts",
    "test_pg16_concurrent_webhook_claims_are_disjoint",
    "test_pg16_api_tenancy_is_structural_in_sql",
    "test_pg16_the_idempotency_key_is_unique_per_credential",
    # Phase 25 remediation: the event publisher is only correct if a real server enforces the fan-out constraint.
    # Two concurrent transactions publishing one business fact must produce one delivery (the duplicate is absorbed
    # through a savepoint), tenancy must be structural in the query, and the credential key *generation* must be a
    # real column that keeps a live credential verifiable across a rotation.
    "test_pg16_concurrent_publishes_of_one_event_create_one_delivery_per_endpoint",
    "test_pg16_publishing_is_tenant_scoped_in_sql",
    "test_pg16_the_key_generation_is_stored_and_survives_a_rotation",
)


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("usage: verify_pg16_migrations.py <junit.xml> [required-substring ...]")
        return 2
    report_path = argv[1]
    required = argv[2:] or list(DEFAULT_REQUIRED)

    try:
        root = ET.parse(report_path).getroot()
    except (OSError, ET.ParseError) as exc:
        print(f"::error::Cannot read JUnit report {report_path}: {exc}")
        return 1

    suites = root if root.tag == "testsuites" else [root]
    tests = sum(int(suite.get("tests", 0)) for suite in suites)
    skipped = sum(int(suite.get("skipped", 0)) for suite in suites)
    failed = sum(int(suite.get("failures", 0)) for suite in suites) + sum(
        int(suite.get("errors", 0)) for suite in suites
    )
    print(f"PostgreSQL 16 suite: tests={tests} failed={failed} skipped={skipped}")

    if failed or skipped or tests == 0:
        print("::error::PostgreSQL 16 suite must not fail, skip or run empty.")
        return 1

    names = [case.get("name") or "" for case in root.iter("testcase")]
    missing = [name for name in required if not any(name in case for case in names)]
    if missing:
        print(f"::error::Required PostgreSQL 16 test(s) did not run: {', '.join(missing)}")
        return 1

    print(
        "0020_sdlxliff_format, 0021_xliff2_format, 0022_mqxliff_format, "
        "0023_mxliff_format, 0024_txlf_format, 0025_xliff21_format, "
        "0026_xliff22_format, 0027_android_resources_format, "
        "0028_apple_localization_format .. 0035_quality_adjudication_pair migration evidence "
        "(including the Phase 18 downgrade guard, constraint, concurrency and tenant-isolation "
        "checks, the Phase 19 fail-closed downgrade guard, outbox constraints, concurrent "
        "claim disjointness and operational-cycle lock, and the Phase 20 fail-closed downgrade "
        "guard, exactly-one-execution-per-window uniqueness, concurrent tick claim, atomic retry "
        "claim and structural tenant isolation, and the Phase 21 fail-closed downgrade guard, "
        "server-enforced MQM constraints, conditional-version concurrency and structural tenant "
        "isolation, plus the review corrections — canonical adjudication pair identity, a genuinely "
        "merged outcome and document-level analytics scope): present, executed and passing."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
