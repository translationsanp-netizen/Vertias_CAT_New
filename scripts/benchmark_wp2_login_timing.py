#!/usr/bin/env python3
"""Reproducible P0-B WP-2 login timing, `scrypt` & `User`-lookup benchmark (`WP2-F03`, `WP2-F05`).

Measures interleaved `POST /api/v1/auth/login` response latencies, exact `hashlib.scrypt`
call counts, and exact `users`-table SQL query counts across:
  A) Externally timing-equalized failure conditions (where third-party enumeration / status
     oracles must be prevented):
       1. `unknown_account`
       2. `wrong_password`
       3. `deactivated_valid_pw`
       4. `ineligible_empty_hash`
       5. `out_of_policy_weak_hash` (`WP2-F02`: `N=16` rejected -> dummy `scrypt`)
       6. `out_of_policy_excessive_hash` (`WP2-F02`: `N=1048576` rejected -> dummy `scrypt`)
       7. `account_only_restricted_clean_ip` (`WP2-F01`: global `account` cooldown probed once
          per clean observer IP -> `1` `scrypt` call, zero cross-IP status timing leak)
  B) Caller-scoped (`ip` / `account_ip`) already-restricted traffic (`WP2-F01`, `WP2-F05`):
       8. `account_ip_restricted_existing` (`0` `scrypt` calls, `0` `users` SQL lookups)
       9. `account_ip_restricted_deactivated` (`0` `scrypt` calls, `0` `users` SQL lookups)
      10. `account_ip_restricted_unknown` (`0` `scrypt` calls, `0` `users` SQL lookups)
      11. `ip_restricted_existing` (`0` `scrypt` calls, `0` `users` SQL lookups)
      12. `ip_restricted_deactivated` (`0` `scrypt` calls, `0` `users` SQL lookups)
      13. `ip_restricted_unknown` (`0` `scrypt` calls, `0` `users` SQL lookups)

Reproducible CLI commands (run from repository root):
  ./backend/.venv/bin/python scripts/benchmark_wp2_login_timing.py --engine postgres16 --rounds 40
  ./backend/.venv/bin/python scripts/benchmark_wp2_login_timing.py --engine sqlite --rounds 20
"""

from __future__ import annotations

import argparse
from datetime import timedelta
import hashlib
import json
import os
from pathlib import Path
import shutil
import statistics
import sys
import tempfile
import time
from typing import Any
from unittest.mock import patch
import uuid

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, event, text  # noqa: E402
from sqlalchemy.engine import Engine, make_url  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.config import Settings  # noqa: E402
from app.db.models import LoginRateLimitBucket, User, utcnow  # noqa: E402
from app.db.session import create_db_engine  # noqa: E402
from app.main import create_app  # noqa: E402
from app.security.auth import hash_password  # noqa: E402
from app.services.login_abuse_service import compute_login_bucket_keys  # noqa: E402


SECRET_A = "a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c6d7e8f90"
SECRET_B = "f0e1d2c3b4a5968778695a4b3c2d1e0ff0e1d2c3b4a5968778695a4b3c2d1e0f"
SECRET_C = "99887766554433221100ffeeddccbbaa99887766554433221100ffeeddccbbaa"
BENCH_PW = "CorrectHorseBatteryStaple!2026"
TRUSTED_PROXY_IP = "10.10.0.5"


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, int(round((pct / 100.0) * (len(sorted_vals) - 1)))))
    return sorted_vals[idx]


def _run_alembic_upgrade_head(database_url: str) -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    command.upgrade(cfg, "head")


def _build_weak_raw_hash(password: str) -> str:
    salt = b"0123456789abcdef"
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16, r=8, p=1, dklen=32)
    return f"scrypt$16$8$1${salt.hex()}${digest.hex()}"


def run_benchmark(*, engine_kind: str, rounds: int, warmup_rounds: int) -> dict[str, Any]:
    tmp_dir = Path(tempfile.mkdtemp(prefix=f"wp2_bench_{engine_kind}_"))
    pg_server = None
    admin_engine = None
    pg_db_name = None

    try:
        pg_version_banner = "sqlite3"
        if engine_kind == "postgres16":
            env_pg_url = os.environ.get("TMU_CAT_TEST_POSTGRES_URL", "").strip()
            if env_pg_url:
                base_pg_url = (
                    "postgresql+psycopg://" + env_pg_url[len("postgresql://") :]
                    if env_pg_url.startswith("postgresql://")
                    else env_pg_url
                )
            else:
                import pgserver

                pg_data = tmp_dir / "pgdata"
                pg_server = pgserver.get_server(str(pg_data))
                raw_uri = pg_server.get_uri()
                base_pg_url = (
                    "postgresql+psycopg://" + raw_uri[len("postgresql://") :]
                    if raw_uri.startswith("postgresql://")
                    else raw_uri
                )

            pg_db_name = f"wp2_bench_{uuid.uuid4().hex[:10]}"
            admin_url = make_url(base_pg_url).set(database="postgres")
            admin_engine = create_engine(
                admin_url.render_as_string(hide_password=False),
                isolation_level="AUTOCOMMIT",
            )
            with admin_engine.connect() as conn:
                pg_version_banner = str(conn.execute(text("SHOW server_version")).scalar_one())
                conn.execute(text(f'CREATE DATABASE "{pg_db_name}"'))
            db_url = make_url(base_pg_url).set(database=pg_db_name).render_as_string(
                hide_password=False
            )
        elif engine_kind == "sqlite":
            db_url = f"sqlite:///{(tmp_dir / 'bench.db').as_posix()}"
        else:
            raise ValueError(f"Unsupported engine_kind: {engine_kind}")

        _run_alembic_upgrade_head(db_url)

        settings = Settings(
            environment="staging",
            database_url=db_url,
            storage_root=tmp_dir / "storage",
            session_secret=SECRET_A,
            security_audit_hmac_secret=SECRET_B,
            login_rate_limit_hmac_secret=SECRET_C,
            require_authenticated_session=True,
            allow_dev_actor_header=False,
            default_demo_password=BENCH_PW,
            cors_origins="https://tmu-cat-staging-frontend.pages.dev",
            trust_proxy_headers=True,
            trusted_proxy_cidrs="10.10.0.0/16",
            # High thresholds for equalized measurement buckets so N rounds do not cross lockout
            login_account_ip_max_attempts=5000,
            login_account_ip_elevated_max_attempts=5000,
            login_ip_max_attempts=5000,
            login_account_max_attempts=5000,
            login_account_elevated_threshold=4000,
        )
        app = create_app(settings)
        engine = create_db_engine(db_url)

        canonical_hash = hash_password(BENCH_PW)
        weak_hash = _build_weak_raw_hash(BENCH_PW)
        excessive_hash = f"scrypt$1048576$8$1${'ab' * 16}${'cd' * 32}"

        locked_acct_only_email = "account_only_locked@tmu.local"
        locked_acct_ip_existing_email = "acct_ip_locked@tmu.local"
        locked_acct_ip_unknown_email = "acct_ip_nonexistent@tmu.local"
        locked_acct_ip_source = "198.51.100.201"
        locked_ip_source = "198.51.100.202"

        equalized_names = [
            "unknown_account",
            "wrong_password",
            "deactivated_valid_pw",
            "ineligible_empty_hash",
            "out_of_policy_weak_hash",
            "out_of_policy_excessive_hash",
            "account_only_restricted_clean_ip",
        ]
        fast_reject_names = [
            "account_ip_restricted_existing",
            "account_ip_restricted_deactivated",
            "account_ip_restricted_unknown",
            "ip_restricted_existing",
            "ip_restricted_deactivated",
            "ip_restricted_unknown",
        ]
        all_names = equalized_names + fast_reject_names

        samples_ms: dict[str, list[float]] = {k: [] for k in all_names}
        scrypt_calls: dict[str, int] = {k: 0 for k in all_names}
        user_lookup_queries: dict[str, int] = {k: 0 for k in all_names}
        real_scrypt = hashlib.scrypt
        active_label = ""

        def spy_scrypt(*args: Any, **kwargs: Any) -> bytes:
            if active_label:
                scrypt_calls[active_label] += 1
            return real_scrypt(*args, **kwargs)

        def _on_before_cursor_execute(
            conn: Any,
            cursor: Any,
            statement: str,
            parameters: Any,
            context: Any,
            executemany: bool,
        ) -> None:
            if active_label:
                normalized_sql = " ".join(statement.lower().split())
                if " from users " in normalized_sql or " from \"users\" " in normalized_sql:
                    user_lookup_queries[active_label] += 1

        event.listen(Engine, "before_cursor_execute", _on_before_cursor_execute)

        def build_round_cases(r_idx: int) -> list[tuple[str, str, str, str]]:
            clean_observer_ip = f"198.18.{r_idx // 250}.{(r_idx % 250) + 1}"
            return [
                ("unknown_account", f"nobody_{r_idx}@tmu.local", "WrongPass!2026", "203.0.113.10"),
                ("wrong_password", "active_bench@tmu.local", "WrongPass!2026", "203.0.113.11"),
                ("deactivated_valid_pw", "deactivated_bench@tmu.local", BENCH_PW, "203.0.113.12"),
                ("ineligible_empty_hash", "ineligible_bench@tmu.local", BENCH_PW, "203.0.113.13"),
                ("out_of_policy_weak_hash", "weak_hash_bench@tmu.local", BENCH_PW, "203.0.113.14"),
                (
                    "out_of_policy_excessive_hash",
                    "excessive_hash_bench@tmu.local",
                    BENCH_PW,
                    "203.0.113.15",
                ),
                (
                    "account_only_restricted_clean_ip",
                    locked_acct_only_email,
                    "WrongPass!2026",
                    clean_observer_ip,
                ),
                (
                    "account_ip_restricted_existing",
                    locked_acct_ip_existing_email,
                    BENCH_PW,
                    locked_acct_ip_source,
                ),
                (
                    "account_ip_restricted_deactivated",
                    "deactivated_bench@tmu.local",
                    BENCH_PW,
                    locked_acct_ip_source,
                ),
                (
                    "account_ip_restricted_unknown",
                    locked_acct_ip_unknown_email,
                    BENCH_PW,
                    locked_acct_ip_source,
                ),
                (
                    "ip_restricted_existing",
                    "active_bench@tmu.local",
                    BENCH_PW,
                    locked_ip_source,
                ),
                (
                    "ip_restricted_deactivated",
                    "deactivated_bench@tmu.local",
                    BENCH_PW,
                    locked_ip_source,
                ),
                (
                    "ip_restricted_unknown",
                    "ip_nonexistent@tmu.local",
                    BENCH_PW,
                    locked_ip_source,
                ),
            ]

        try:
            with TestClient(app, client=(TRUSTED_PROXY_IP, 50000)) as client:
                now = utcnow()
                lock_until = now + timedelta(minutes=30)
                exp_until = now + timedelta(hours=24)

                with Session(engine) as s:
                    s.add_all(
                        [
                            User(
                                organisation_id=settings.default_org_id,
                                email="active_bench@tmu.local",
                                display_name="Active Bench",
                                role="translator",
                                password_hash=canonical_hash,
                                is_active=True,
                            ),
                            User(
                                organisation_id=settings.default_org_id,
                                email="deactivated_bench@tmu.local",
                                display_name="Deactivated Bench",
                                role="translator",
                                password_hash=canonical_hash,
                                is_active=False,
                            ),
                            User(
                                organisation_id=settings.default_org_id,
                                email="ineligible_bench@tmu.local",
                                display_name="Ineligible Bench",
                                role="translator",
                                password_hash="",
                                is_active=True,
                            ),
                            User(
                                organisation_id=settings.default_org_id,
                                email="weak_hash_bench@tmu.local",
                                display_name="Weak Hash Bench",
                                role="translator",
                                password_hash=weak_hash,
                                is_active=True,
                            ),
                            User(
                                organisation_id=settings.default_org_id,
                                email="excessive_hash_bench@tmu.local",
                                display_name="Excessive Hash Bench",
                                role="translator",
                                password_hash=excessive_hash,
                                is_active=True,
                            ),
                            User(
                                organisation_id=settings.default_org_id,
                                email=locked_acct_only_email,
                                display_name="Account Only Restricted Bench",
                                role="translator",
                                password_hash=canonical_hash,
                                is_active=True,
                            ),
                            User(
                                organisation_id=settings.default_org_id,
                                email=locked_acct_ip_existing_email,
                                display_name="Account IP Restricted Bench",
                                role="translator",
                                password_hash=canonical_hash,
                                is_active=True,
                            ),
                        ]
                    )

                    acct_only_keys = compute_login_bucket_keys(
                        locked_acct_only_email, "203.0.113.1", settings
                    )
                    acct_ip_existing_keys = compute_login_bucket_keys(
                        locked_acct_ip_existing_email, locked_acct_ip_source, settings
                    )
                    acct_ip_deact_keys = compute_login_bucket_keys(
                        "deactivated_bench@tmu.local", locked_acct_ip_source, settings
                    )
                    acct_ip_unk_keys = compute_login_bucket_keys(
                        locked_acct_ip_unknown_email, locked_acct_ip_source, settings
                    )
                    ip_only_keys = compute_login_bucket_keys(
                        "any@tmu.local", locked_ip_source, settings
                    )

                    s.add_all(
                        [
                            LoginRateLimitBucket(
                                scope="account",
                                bucket_key=acct_only_keys.account_key,
                                failure_count=25,
                                strike_level=1,
                                in_flight_count=0,
                                blocked_count=0,
                                window_started_at=now,
                                last_failure_at=now,
                                restricted_until=lock_until,
                                expires_at=exp_until,
                                created_at=now,
                                updated_at=now,
                            ),
                            LoginRateLimitBucket(
                                scope="account_ip",
                                bucket_key=acct_ip_existing_keys.account_ip_key,
                                failure_count=5,
                                strike_level=1,
                                in_flight_count=0,
                                blocked_count=0,
                                window_started_at=now,
                                last_failure_at=now,
                                restricted_until=lock_until,
                                expires_at=exp_until,
                                created_at=now,
                                updated_at=now,
                            ),
                            LoginRateLimitBucket(
                                scope="account_ip",
                                bucket_key=acct_ip_deact_keys.account_ip_key,
                                failure_count=5,
                                strike_level=1,
                                in_flight_count=0,
                                blocked_count=0,
                                window_started_at=now,
                                last_failure_at=now,
                                restricted_until=lock_until,
                                expires_at=exp_until,
                                created_at=now,
                                updated_at=now,
                            ),
                            LoginRateLimitBucket(
                                scope="account_ip",
                                bucket_key=acct_ip_unk_keys.account_ip_key,
                                failure_count=5,
                                strike_level=1,
                                in_flight_count=0,
                                blocked_count=0,
                                window_started_at=now,
                                last_failure_at=now,
                                restricted_until=lock_until,
                                expires_at=exp_until,
                                created_at=now,
                                updated_at=now,
                            ),
                            LoginRateLimitBucket(
                                scope="ip",
                                bucket_key=ip_only_keys.ip_key,
                                failure_count=20,
                                strike_level=1,
                                in_flight_count=0,
                                blocked_count=0,
                                window_started_at=now,
                                last_failure_at=now,
                                restricted_until=lock_until,
                                expires_at=exp_until,
                                created_at=now,
                                updated_at=now,
                            ),
                        ]
                    )
                    s.commit()

                for w in range(warmup_rounds):
                    for _, email, pw, ip in build_round_cases(w + 10_000):
                        resp = client.post(
                            "/api/v1/auth/login",
                            json={"email": email, "password": pw},
                            headers={"CF-Connecting-IP": ip},
                        )
                        if resp.status_code != 401:
                            raise RuntimeError(f"Expected 401 in warmup, got {resp.status_code}")

                with patch("app.security.auth.hashlib.scrypt", side_effect=spy_scrypt):
                    for r_idx in range(rounds):
                        cases = build_round_cases(r_idx)
                        offset = r_idx % len(cases)
                        rotated = cases[offset:] + cases[:offset]
                        for label, email, pw, ip in rotated:
                            active_label = label
                            t0 = time.perf_counter()
                            resp = client.post(
                                "/api/v1/auth/login",
                                json={"email": email, "password": pw},
                                headers={"CF-Connecting-IP": ip},
                            )
                            elapsed_ms = (time.perf_counter() - t0) * 1000.0
                            active_label = ""
                            if resp.status_code != 401:
                                raise RuntimeError(
                                    f"Expected uniform 401 for {label}, got {resp.status_code}"
                                )
                            samples_ms[label].append(elapsed_ms)
        finally:
            event.remove(Engine, "before_cursor_execute", _on_before_cursor_execute)
            engine.dispose()

        def summarize(label: str) -> dict[str, Any]:
            vals = sorted(samples_ms[label])
            return {
                "samples": len(vals),
                "scrypt_calls": scrypt_calls[label],
                "user_lookup_queries": user_lookup_queries[label],
                "min_ms": round(vals[0], 2),
                "median_ms": round(statistics.median(vals), 2),
                "mean_ms": round(statistics.mean(vals), 2),
                "p95_ms": round(_percentile(vals, 95.0), 2),
                "stdev_ms": round(statistics.stdev(vals), 2) if len(vals) > 1 else 0.0,
            }

        eq_summary = {k: summarize(k) for k in equalized_names}
        fast_summary = {k: summarize(k) for k in fast_reject_names}
        eq_medians = [eq_summary[k]["median_ms"] for k in equalized_names]
        median_spread_ms = round(max(eq_medians) - min(eq_medians), 2)
        fast_medians = [fast_summary[k]["median_ms"] for k in fast_reject_names]
        fast_median_spread_ms = round(max(fast_medians) - min(fast_medians), 2)

        return {
            "engine": engine_kind,
            "server_version": pg_version_banner,
            "rounds_per_condition": rounds,
            "warmup_rounds": warmup_rounds,
            "timing_equalized_conditions": eq_summary,
            "equalized_median_spread_ms": median_spread_ms,
            "source_restricted_fast_reject_conditions": fast_summary,
            "fast_reject_median_spread_ms": fast_median_spread_ms,
        }
    finally:
        if admin_engine is not None and pg_db_name is not None:
            try:
                with admin_engine.connect() as conn:
                    conn.execute(
                        text(
                            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                            "WHERE datname = :d AND pid <> pg_backend_pid()"
                        ),
                        {"d": pg_db_name},
                    )
                    conn.execute(text(f'DROP DATABASE IF EXISTS "{pg_db_name}"'))
            except Exception:
                pass
            admin_engine.dispose()
        if pg_server is not None:
            try:
                pg_server.cleanup()
            except Exception:
                pass
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _print_markdown_report(result: dict[str, Any]) -> None:
    print(
        f"# WP-2 Reproducible Login Timing Benchmark "
        f"(engine={result['engine']}, server_version={result['server_version']}, "
        f"N={result['rounds_per_condition']} rounds/condition, warmup={result['warmup_rounds']})"
    )
    print()
    print("## A. Timing-Equalized Conditions (Enumeration / Status Oracle Protection)")
    print(
        "| Condition | N | `scrypt` Calls | `users` Queries | Min (ms) | Median (ms) | Mean (ms) | P95 (ms) | Stdev (ms) |"
    )
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    for name, s in result["timing_equalized_conditions"].items():
        print(
            f"| `{name}` | {s['samples']} | {s['scrypt_calls']} | {s['user_lookup_queries']} | "
            f"{s['min_ms']:.2f} | {s['median_ms']:.2f} | {s['mean_ms']:.2f} | "
            f"{s['p95_ms']:.2f} | {s['stdev_ms']:.2f} |"
        )
    print(
        f"\nEqualized median spread across all {len(result['timing_equalized_conditions'])} "
        f"conditions: **{result['equalized_median_spread_ms']:.2f} ms**"
    )
    print()
    print("## B. Caller-Scoped Already-Restricted Fast-Reject Conditions (`WP2-F01`, `WP2-F05`)")
    print(
        "| Condition | N | `scrypt` Calls | `users` Queries | Min (ms) | Median (ms) | Mean (ms) | P95 (ms) | Stdev (ms) |"
    )
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    for name, s in result["source_restricted_fast_reject_conditions"].items():
        print(
            f"| `{name}` | {s['samples']} | {s['scrypt_calls']} | {s['user_lookup_queries']} | "
            f"{s['min_ms']:.2f} | {s['median_ms']:.2f} | {s['mean_ms']:.2f} | "
            f"{s['p95_ms']:.2f} | {s['stdev_ms']:.2f} |"
        )
    print(
        f"\nFast-reject median spread across existing / deactivated / unknown accounts: "
        f"**{result['fast_reject_median_spread_ms']:.2f} ms**"
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Reproducible WP-2 login timing, scrypt & user-lookup benchmark."
    )
    parser.add_argument(
        "--engine",
        choices=("postgres16", "sqlite"),
        default="postgres16",
        help="Database engine for the benchmark (default: postgres16).",
    )
    parser.add_argument(
        "--rounds",
        type=int,
        default=40,
        help="Interleaved rounds per condition after warmup (default: 40).",
    )
    parser.add_argument(
        "--warmup",
        type=int,
        default=4,
        help="Warmup rounds per condition before recording (default: 4).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON instead of Markdown tables.",
    )
    args = parser.parse_args()

    result = run_benchmark(
        engine_kind=args.engine,
        rounds=args.rounds,
        warmup_rounds=args.warmup,
    )

    for name, s in result["timing_equalized_conditions"].items():
        if s["scrypt_calls"] != args.rounds:
            raise AssertionError(
                f"Expected {args.rounds} scrypt calls for {name}, got {s['scrypt_calls']}"
            )
    for name, s in result["source_restricted_fast_reject_conditions"].items():
        if s["scrypt_calls"] != 0:
            raise AssertionError(
                f"Expected 0 scrypt calls for fast-rejected {name}, got {s['scrypt_calls']}"
            )
        if s["user_lookup_queries"] != 0:
            raise AssertionError(
                f"Expected 0 User-table lookups for fast-rejected {name}, got {s['user_lookup_queries']}"
            )

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        _print_markdown_report(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
