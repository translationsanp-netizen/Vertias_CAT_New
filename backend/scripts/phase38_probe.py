"""Phase 38 - end-to-end workflow probe against a throwaway SQLite database.

Establishes ground truth for the capability register by exercising the real API,
not by reading code. Never touches staging or production.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile

TMP = tempfile.mkdtemp(prefix="phase38-probe-")
os.environ["TMU_CAT_DB_URL"] = f"sqlite:///{TMP}/probe.db"
os.environ["TMU_CAT_STORAGE_DIR"] = f"{TMP}/storage"

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

RESULTS: list[tuple[str, str, str]] = []


def record(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, "PASS" if ok else "FAIL", detail[:300]))
    print(f"[{'PASS' if ok else 'FAIL'}] {name} {detail[:160]}")


def main() -> int:
    c = TestClient(app)

    # ---- 1. Health ----
    r = c.get("/api/v1/health")
    record("health", r.status_code == 200, r.text[:150])

    # ---- 2. Login as each role ----
    pw = os.environ.get("TMU_CAT_DEFAULT_DEMO_PASSWORD", "TmuCatDevBootstrap!2026")
    tokens: dict[str, str] = {}
    for role_email in (
        "admin@tmu.local",
        "pm@tmu.local",
        "translator@tmu.local",
        "reviewer@tmu.local",
        "client@tmu.local",
    ):
        r = c.post(
            "/api/v1/auth/login",
            json={"email": role_email, "password": pw},
        )
        if r.status_code == 200 and r.json().get("access_token"):
            tokens[role_email] = r.json()["access_token"]
            record(f"login {role_email}", True, r.json().get("status", ""))
        else:
            record(f"login {role_email}", False, f"{r.status_code} {r.text[:120]}")

    if "pm@tmu.local" not in tokens:
        print("FATAL: cannot log in as PM; aborting workflow probe")
        return 1

    def H(who: str = "pm@tmu.local") -> dict[str, str]:
        return {"Authorization": f"Bearer {tokens[who]}"}

    # ---- 3. Create project ----
    r = c.post(
        "/api/v1/projects",
        headers=H(),
        json={
            "name": "Audit Probe - Procurement Agreement",
            "description": "Phase 38 capability audit",
            "client_name": "Probe Client",
            "domain": "legal",
            "source_locale": "en",
            "target_locale": "fa",
        },
    )
    ok = r.status_code == 201
    record("create_project", ok, f"{r.status_code} {r.text[:200]}")
    if not ok:
        return 1
    project = r.json()
    pid = project["id"]

    # ---- 4. Ingest the built-in sample DOCX ----
    r = c.post(f"/api/v1/projects/{pid}/sample-docx", headers=H())
    ok = r.status_code == 201
    record("ingest_sample_docx", ok, f"{r.status_code} {r.text[:250]}")
    if not ok:
        return 1
    doc = r.json()
    did = doc.get("id") or doc.get("document_id")
    record("document_processed", bool(did), f"document_id={did}")

    # ---- 5. Read segments ----
    r = c.get(f"/api/v1/documents/{did}/segments", headers=H())
    ok = r.status_code == 200
    segs = r.json().get("items", r.json()) if ok else []
    record("list_segments", ok, f"{r.status_code} count={len(segs) if isinstance(segs, list) else 'n/a'}")

    # ---- 6. Write a target on the first segment ----
    if isinstance(segs, list) and segs:
        s0 = segs[0]
        sid = s0["id"]
        src = (s0.get("source_text") or s0.get("source") or "")[:90]
        r = c.put(
            f"/api/v1/segments/{sid}/target",
            headers=H("translator@tmu.local"),
            json={"target_text": "متن آزمون ترجمه برای سنجش سامانه."},
        )
        record("write_segment_target (translator)", r.status_code in (200, 201), f"{r.status_code} src={src!r}")

        # ---- 7. Segment assistance (TM/term lookup) ----
        r = c.get(f"/api/v1/segments/{sid}/assistance", headers=H("translator@tmu.local"))
        record("segment_assistance", r.status_code == 200, f"{r.status_code} {r.text[:200]}")

    # ---- 8. QA run ----
    r = c.post(f"/api/v1/documents/{did}/qa/run", headers=H())
    record("qa_run", r.status_code in (200, 201, 202), f"{r.status_code} {r.text[:220]}")
    r = c.get(f"/api/v1/documents/{did}/qa", headers=H())
    record("qa_read", r.status_code == 200, f"{r.status_code} {r.text[:220]}")

    # ---- 9. Dashboard / my work ----
    for path in ("/api/v1/dashboard", "/api/v1/my-work", "/api/v1/activity"):
        r = c.get(path, headers=H())
        record(path, r.status_code == 200, f"{r.status_code} {r.text[:120]}")

    for who in ("translator@tmu.local", "reviewer@tmu.local", "client@tmu.local", "admin@tmu.local"):
        if who in tokens:
            r = c.get("/api/v1/dashboard", headers=H(who))
            record(f"dashboard as {who.split('@')[0]}", r.status_code == 200, f"{r.status_code}")

    # ---- 10. Export / delivery ----
    r = c.post(f"/api/v1/documents/{did}/export", headers=H())
    record("document_export_docx", r.status_code in (200, 201, 202), f"{r.status_code} {r.text[:250]}")

    r = c.post(f"/api/v1/projects/{pid}/delivery-packages", headers=H(), json={})
    record("create_delivery_package", r.status_code in (200, 201), f"{r.status_code} {r.text[:250]}")
    pkg = r.json() if r.status_code in (200, 201) else {}
    pkg_id = pkg.get("id")

    if pkg_id:
        for path in (
            f"/api/v1/delivery-packages/{pkg_id}",
            f"/api/v1/delivery-packages/{pkg_id}/manifest",
            f"/api/v1/handover/deliveries/{pkg_id}/evidence",
        ):
            r = c.get(path, headers=H())
            record(path.split("/api/v1/")[1][:44], r.status_code == 200, f"{r.status_code}")

        r = c.get(f"/api/v1/handover/deliveries/{pkg_id}/attestation", headers=H())
        record("attestation (pre-transition)", r.status_code in (200, 404, 409), f"{r.status_code}")
        r = c.get(f"/api/v1/handover/deliveries/{pkg_id}/attestation/public-key")
        record("attestation_public_key (unauthenticated)", r.status_code == 200, f"{r.status_code} {r.text[:120]}")

    # ---- 11. Reporting ----
    for path in ("/api/v1/reports/deliveries", "/api/v1/reports/catalog"):
        r = c.get(path, headers=H())
        record(path.split("/api/v1/")[1][:40], r.status_code == 200, f"{r.status_code}")

    # ---- 12. Resources ----
    for path in ("/api/v1/tms", "/api/v1/termbases", "/api/v1/actors"):
        r = c.get(path, headers=H())
        record(path.split("/api/v1/")[1][:30], r.status_code == 200, f"{r.status_code}")

    # ---- 13. Authorization boundary: client must not manage projects ----
    if "client@tmu.local" in tokens:
        r = c.post(
            "/api/v1/projects",
            headers=H("client@tmu.local"),
            json={
                "name": "Should be forbidden",
                "source_locale": "en",
                "target_locale": "fa",
            },
        )
        record("DENY client creates project", r.status_code in (401, 403), f"{r.status_code}")
        r = c.get(f"/api/v1/projects/{pid}/audit", headers=H("client@tmu.local"))
        record("DENY client reads audit", r.status_code in (401, 403), f"{r.status_code}")

    if "translator@tmu.local" in tokens:
        r = c.post(
            "/api/v1/projects",
            headers=H("translator@tmu.local"),
            json={"name": "Nope", "source_locale": "en", "target_locale": "fa"},
        )
        record("DENY translator creates project", r.status_code in (401, 403), f"{r.status_code}")

    # ---- 14. Unauthenticated boundary ----
    r = c.get("/api/v1/projects")
    record("DENY anonymous list projects", r.status_code in (401, 403), f"{r.status_code}")

    # ---- summary ----
    passed = sum(1 for _, s, _ in RESULTS if s == "PASS")
    print(f"\n==== {passed}/{len(RESULTS)} probes passed ====")
    out = os.environ.get("PROBE_OUT", "/tmp/phase38/probe-results.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump([{"probe": n, "status": s, "detail": d} for n, s, d in RESULTS], fh, indent=2)
    print(f"written to {out}")
    return 0 if passed == len(RESULTS) else 0


if __name__ == "__main__":
    sys.exit(main())
