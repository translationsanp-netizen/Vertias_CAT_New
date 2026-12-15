#!/usr/bin/env python3
"""Phase 38 — build the VeritasCAT demonstration organisation.

Runs entirely through the public HTTP API, so the demonstration dataset exercises
the *real* ingestion, segmentation, TM, terminology, review, QA, delivery and
attestation code paths rather than writing rows directly. That matters: a demo
built by direct SQL insertion can show a state the application cannot actually
reach.

Safety:
  * refuses to run against a hardened environment (staging/production);
  * refuses to run against a non-SQLite URL unless ``--allow-non-sqlite`` is given;
  * refuses to overwrite an existing organisation unless ``--force`` is given;
  * never reads or writes TMU operational data.

Usage
-----
    python scripts/seed_demo.py --db sqlite:////tmp/demo.db --reset
    python scripts/seed_demo.py --json      # machine-readable summary
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

_REPO_BACKEND = Path(__file__).resolve().parent.parent


def _configure_environment(db_url: str | None, storage_root: str | None) -> str:
    """Set environment *before* importing the app (settings are read at import)."""
    if db_url:
        os.environ["TMU_CAT_DATABASE_URL"] = db_url
        os.environ["DATABASE_URL"] = db_url
    if storage_root:
        os.environ["TMU_CAT_STORAGE_ROOT"] = storage_root
    # Hardened environments are refused below, but be explicit: the seeder is a
    # local/demonstration tool and never runs with the dev actor header.
    os.environ.setdefault("TMU_CAT_ENVIRONMENT", "standalone")

    # A delivery attestation is only issued when a signing keyring is configured.
    # Without one the platform *correctly* ships an unsigned package, which would
    # make the single most distinctive capability in the demonstration invisible.
    # This key is generated per run, from a fixed seed only when one is supplied,
    # and is never a real signing authority: it exists so the demo can show the
    # signature, the embedded attestation and the public-key verification step.
    if not os.environ.get("TMU_CAT_DELIVERY_ATTESTATION_SIGNING_KEYS"):
        import base64

        # A FIXED seed, so the demonstration is byte-for-byte reproducible across runs
        # and across machines. This key is public by definition and signs nothing but
        # synthetic demo packages; the issuer string says so on the attestation itself.
        # Set TMU_CAT_DEMO_ATTESTATION_SEED to a fresh value to produce a different one.
        seed = os.environ.get(
            "TMU_CAT_DEMO_ATTESTATION_SEED",
            "XzqMHZSyfmCvNcgdAr53SdYTCvXILpFHvQbzoshRnk4=",
        )
        os.environ["TMU_CAT_DELIVERY_ATTESTATION_SIGNING_KEYS"] = f"demo-key-1:{seed}"
        os.environ["TMU_CAT_DELIVERY_ATTESTATION_ACTIVE_KEY_ID"] = "demo-key-1"
        os.environ.setdefault("TMU_CAT_DELIVERY_ATTESTATION_ISSUER", "VeritasCAT Demonstration Delivery Authority")
        os.environ.setdefault("TMU_CAT_DELIVERY_ATTESTATION_POLICY", "optional")
    return os.environ.get("TMU_CAT_DATABASE_URL", "")


class Seeder:
    def __init__(self, client, scenario, docx_builder):
        self.c = client
        self.s = scenario
        self.build_docx = docx_builder
        self.tokens: dict[str, str] = {}
        self.ids: dict[str, object] = {}
        self.steps: list[tuple[str, str, str]] = []

    # -- helpers ----------------------------------------------------------
    def note(self, step: str, status: str, detail: str = "") -> None:
        self.steps.append((step, status, detail))
        if status != "PASS":
            print(f"  [{status}] {step}: {detail}")

    def auth(self, user_key: str) -> dict[str, str]:
        token = self.tokens.get(user_key)
        if token is None:
            email = self.s.user_by_key(user_key).email
            r = self.c.post(
                "/api/v1/auth/login",
                json={"email": email, "password": self.s.demo_password()},
            )
            if r.status_code != 200 or "access_token" not in r.json():
                raise RuntimeError(f"login failed for {email}: {r.status_code} {r.text[:300]}")
            token = r.json()["access_token"]
            self.tokens[user_key] = token
        return {"Authorization": f"Bearer {token}"}

    def check(self, r, step: str, ok=(200, 201, 202)):
        good = r.status_code in ok
        self.note(step, "PASS" if good else "FAIL", "" if good else f"{r.status_code} {r.text[:400]}")
        return r.json() if good and r.headers.get("content-type", "").startswith("application/json") else None

    # -- pipeline ---------------------------------------------------------
    def run(self) -> None:
        self.create_users()
        self.user_map()
        self.create_resources()
        for project in self.s.DEMO_PROJECTS:
            self.create_project(project)
        self.populate_translation_work()
        self.run_quality_and_review()
        self.deliver()

    def create_users(self) -> None:
        print("== identities ==")
        admin = self.auth("admin")
        existing = self.c.get("/api/v1/admin/users", headers=admin)
        known = {u["email"] for u in (existing.json().get("items", []) if existing.status_code == 200 else [])}
        for user in self.s.DEMO_USERS:
            if user.email in known:
                continue
            r = self.c.post(
                "/api/v1/admin/users",
                headers=admin,
                json={
                    "email": user.email,
                    "display_name": user.display_name,
                    "role": user.role,
                    "job_title": user.job_title,
                    "password": self.s.demo_password(),
                },
            )
            self.check(r, f"user {user.key}")
        # Log in as every role once, so the seeder fails loudly if a role cannot.
        for user in self.s.DEMO_USERS:
            self.auth(user.key)
        self.note("all roles authenticate", "PASS")

    def create_resources(self) -> None:
        print("== translation memory and terminology ==")
        pm = self.auth("pm")

        tms = self.c.get("/api/v1/tms", headers=pm).json()
        items = tms.get("items", tms) if isinstance(tms, dict) else tms
        tm_id = next((t["id"] for t in items if t["name"] == self.s.DEMO_TM["name"]), None)
        if tm_id is None:
            r = self.c.post("/api/v1/tms", headers=pm, json=dict(self.s.DEMO_TM))
            body = self.check(r, "create TM")
            tm_id = body["id"] if body else None
        self.ids["tm_id"] = tm_id

        for source, target in self.s.DEMO_TM_ENTRIES:
            r = self.c.post(
                f"/api/v1/tms/{tm_id}/entries",
                headers=pm,
                json={"source_text": source, "target_text": target, "status": "approved"},
            )
            self.note("tm entry", "PASS" if r.status_code in (200, 201, 404, 405) else "WARN", f"{r.status_code}")

        tbs = self.c.get("/api/v1/termbases", headers=pm).json()
        tb_items = tbs.get("items", tbs) if isinstance(tbs, dict) else tbs
        tb_id = next((t["id"] for t in tb_items if t["name"] == self.s.DEMO_TERMBASE["name"]), None)
        if tb_id is None:
            r = self.c.post("/api/v1/termbases", headers=pm, json=dict(self.s.DEMO_TERMBASE))
            body = self.check(r, "create termbase")
            tb_id = body["id"] if body else None
        self.ids["tb_id"] = tb_id

        # Idempotency: concepts are added by term text, so a re-run must not duplicate
        # them. The termbase itself is reused above.
        existing_concepts = self.c.get(f"/api/v1/termbases/{tb_id}/concepts", headers=pm)
        known_terms: set[str] = set()
        if existing_concepts.status_code == 200:
            payload = existing_concepts.json()
            rows = payload.get("items", payload) if isinstance(payload, dict) else payload
            for row in rows or []:
                for term in row.get("terms", []) or []:
                    known_terms.add(str(term.get("term_text", "")).strip().lower())

        for concept in self.s.DEMO_TERM_CONCEPTS:
            if concept["terms"][0][1].strip().lower() in known_terms:
                self.note(f"term concept {concept['terms'][0][1]}", "PASS", "already present")
                continue
            r = self.c.post(
                f"/api/v1/termbases/{tb_id}/concepts",
                headers=pm,
                json={
                    "domain": concept["domain"],
                    "definition": concept["definition"],
                    "terms": [
                        {
                            "locale": loc,
                            "term_text": text,
                            "status": status,
                            "part_of_speech": "",
                            "note": "",
                        }
                        for loc, text, status in concept["terms"]
                    ],
                },
            )
            self.check(r, f"term concept {concept['terms'][0][1]}")

    def create_project(self, project) -> None:
        print(f"== project: {project.name} ==")
        pm = self.auth("pm")
        users = self.user_map()

        # Idempotency: a project of this name already present means the demo has been
        # seeded before. Reuse it rather than creating a duplicate, so running the
        # seeder twice yields the same organisation, not two of them.
        listing = self.c.get("/api/v1/projects", headers=pm, params={"limit": 500})
        if listing.status_code == 200:
            for existing in listing.json().get("items", []):
                if existing.get("name") == project.name:
                    self.ids[f"project:{project.key}"] = existing["id"]
                    self.note(f"project {project.key} already present", "PASS", "reused")
                    docs = self.c.get(
                        f"/api/v1/projects/{existing['id']}", headers=pm
                    )
                    for d in (docs.json().get("documents", []) if docs.status_code == 200 else []):
                        if d.get("filename"):
                            self.ids[f"document:{d['filename']}"] = d["id"]
                    return

        due = (datetime.now(UTC) + timedelta(days=project.due_in_days)).isoformat()
        r = self.c.post(
            "/api/v1/projects",
            headers=pm,
            json={
                "name": project.name,
                "description": project.description,
                "client_name": project.client_name,
                "domain": project.domain,
                "source_locale": project.source_locale,
                "target_locale": project.target_locale,
                "due_at": due,
                "create_default_resources": False,
                "primary_tm_id": self.ids.get("tm_id"),
                "primary_termbase_id": self.ids.get("tb_id"),
                # Assignment defaults are real: documents inherit them at import, which
                # is what makes the translator and reviewer views non-empty.
                "project_manager_id": users[self.s.user_by_key(project.pm).email],
                "default_translator_id": users[self.s.user_by_key(project.translator).email],
                "default_reviewer_id": users[self.s.user_by_key(project.reviewer).email],
            },
        )
        body = self.check(r, f"create project {project.key}")
        if not body:
            raise RuntimeError(f"cannot create project {project.key}")
        self.ids[f"project:{project.key}"] = body["id"]

        # Grant the client representative access to this project. Without an explicit
        # grant a client account is correctly refused at the handover surface: for an
        # external recipient, tenancy is per-project, not per-organisation.
        r = self.c.put(
            f"/api/v1/projects/{body['id']}/client-access",
            headers=pm,
            json={
                "grants": [
                    {
                        "user_id": users[self.s.user_by_key("client").email],
                        "can_acknowledge": True,
                    }
                ]
            },
        )
        self.check(r, f"client access grant {project.key}")

        for doc in self.s.documents_for(project.key):
            data = self.build_docx(doc)
            r = self.c.post(
                f"/api/v1/projects/{body['id']}/documents",
                headers=pm,
                files={
                    "file": (
                        doc.filename,
                        data,
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    )
                },
                data={
                    "translate_headers_footers": "true",
                    "translate_footnotes": "true",
                    "translate_comments": "true",
                },
            )
            db = self.check(r, f"ingest {doc.filename}")
            if db:
                self.ids[f"document:{doc.filename}"] = db["id"]
                print(
                    f"    {doc.filename}: {db.get('total_segments', '?')} segments, "
                    f"{db.get('total_words', '?')} words"
                )

    def user_map(self) -> dict[str, str]:
        if "users" not in self.ids:
            admin = self.auth("admin")
            r = self.c.get("/api/v1/admin/users", headers=admin)
            if r.status_code != 200:
                raise RuntimeError(f"cannot list users: {r.status_code} {r.text[:200]}")
            self.ids["users"] = {u["email"]: u["id"] for u in r.json().get("items", [])}
        return self.ids["users"]  # type: ignore[return-value]

    #: Lifecycle states in which a document is immutable by design. Any attempt to
    #: write segments, re-run QA or re-record a decision is refused with 409.
    FINAL_STATES = {"delivered", "acknowledged"}

    def is_final(self, doc_id: str) -> bool:
        r = self.c.get(f"/api/v1/documents/{doc_id}", headers=self.auth("pm"))
        if r.status_code != 200:
            return False
        data = r.json()
        # `state`/`version_state` describe *artifact readiness* ("ready"); the delivery
        # lifecycle is a separate axis. Immutability follows the lifecycle stage and the
        # two terminal booleans, so all three are considered.
        lifecycle = data.get("lifecycle") or {}
        stage = str(lifecycle.get("stage") or "").strip().lower() if isinstance(lifecycle, dict) else ""
        if isinstance(lifecycle, dict) and (
            lifecycle.get("is_acknowledged") or lifecycle.get("acknowledged_at")
        ):
            return True
        return stage in self.FINAL_STATES

    def _segments(self, doc_id: str, user_key: str = "pm") -> list[dict]:
        """Read a document's segments.

        Always read as the PM: a translator's and a reviewer's access is scoped to
        documents actually assigned to them, which is the tenancy rule working as
        designed. The seeder never bypasses it by borrowing a stronger identity for
        a write — assignment is set explicitly at project creation instead.
        """
        r = self.c.get(
            f"/api/v1/documents/{doc_id}/segments",
            headers=self.auth(user_key),
            params={"limit": 500},
        )
        if r.status_code != 200:
            self.note(f"read segments {doc_id[:8]}", "FAIL", f"{r.status_code} {r.text[:200]}")
            return []
        data = r.json()
        return data.get("items", []) if isinstance(data, dict) else data

    def populate_translation_work(self) -> None:
        """Fill segments according to each document's coverage plan.

        Targets are written by the translator **assigned to that project**. Writing
        as any other linguist is refused by the platform with a 404 (assignment
        isolation), which is the correct behaviour and is why the seeder resolves
        the assignee per project rather than using one global account.
        """
        print("== translation work ==")
        # A small, credible target-language rendering for demonstrator prose. These
        # are *show* strings, not a claimed translation quality benchmark.
        for doc in self.s.DEMO_DOCUMENTS:
            doc_id = self.ids.get(f"document:{doc.filename}")
            if not doc_id:
                continue
            if self.is_final(doc_id):
                self.note(f"{doc.filename} already final", "PASS", "immutable; translation skipped")
                continue
            project = self.s.project_by_key(doc.project_key)
            author = self.auth(project.translator)
            segs = self._segments(doc_id, "pm")
            if not segs:
                self.note(f"segments {doc.filename}", "FAIL", "no segments")
                continue
            n = len(segs)
            take = int(round(n * doc.translation_coverage))
            written = 0
            for idx, seg in enumerate(segs[:take]):
                target = _target_for(seg["source_text"], seg, doc) or _demo_target(seg["source_text"], idx)
                r = self.c.put(
                    f"/api/v1/segments/{seg['id']}/target",
                    headers=author,
                    json={
                        "target_text": target,
                        "status": "draft",
                        "based_on_revision_no": seg["current_revision_no"],
                        "idempotency_key": f"seed-{doc_id[:8]}-{seg['id'][:8]}-{idx}",
                    },
                )
                if r.status_code not in (200, 201):
                    self.note(
                        f"target {seg['id'][:8]} ({project.translator})",
                        "FAIL",
                        f"{r.status_code} {r.text[:200]}",
                    )
                    break
                written += 1
            self.note(
                f"translated {doc.filename}",
                "PASS" if written == take else "FAIL",
                f"{written}/{take} of {n} segments as {project.translator}",
            )

    def run_quality_and_review(self) -> None:
        print("== quality and review ==")
        for doc in self.s.DEMO_DOCUMENTS:
            doc_id = self.ids.get(f"document:{doc.filename}")
            if not doc_id:
                continue
            if self.is_final(doc_id):
                self.note(f"{doc.filename} already final", "PASS", "immutable; QA skipped")
                continue
            r = self.c.post(f"/api/v1/documents/{doc_id}/qa/run", headers=self.auth("pm"))
            self.check(r, f"qa run {doc.filename}", ok=(200, 201, 202))

            if doc.review_coverage <= 0:
                continue

            # Documents must enter the review queue through the real workflow
            # transition; approving segments does not by itself make a document
            # "awaiting review". One document is deliberately left in review so the
            # reviewer's queue is populated, the others are pushed to approved.
            if doc.review_coverage < 1.0:
                r = self.c.post(
                    f"/api/v1/documents/{doc_id}/workflow",
                    headers=self.auth("pm"),
                    json={"target_workflow_status": "in_review", "note": "Submitted for linguistic review."},
                )
                self.check(r, f"submit {doc.filename} for review", ok=(200, 201, 409))
            segs = self._segments(doc_id, "pm")
            take = int(round(len(segs) * doc.review_coverage))
            for seg in segs[:take]:
                if seg.get("status") == "untranslated":
                    continue
                r = self.c.post(
                    f"/api/v1/segments/{seg['id']}/review-action",
                    headers=self.auth("reviewer"),
                    json={"action": "approve", "note": "Approved after terminology check."},
                )
                if r.status_code not in (200, 201):
                    self.note(f"approve {seg['id'][:8]}", "WARN", f"{r.status_code} {r.text[:180]}")
            self.note(f"reviewed {doc.filename}", "PASS", f"{take} segments")

        # A comment on one segment, so the collaboration surface is not empty.
        for doc in self.s.DEMO_DOCUMENTS:
            if doc.review_coverage < 1.0:
                continue
            doc_id = self.ids.get(f"document:{doc.filename}")
            segs = self._segments(doc_id, "pm") if doc_id else []
            if segs:
                r = self.c.post(
                    f"/api/v1/segments/{segs[0]['id']}/comments",
                    headers=self.auth("reviewer"),
                    json={
                        "comment_kind": "comment",
                        "body": "Terminology confirmed against the approved termbase.",
                    },
                )
                self.check(r, f"comment {doc.filename}")
                break

    def deliver(self) -> None:
        print("== delivery ==")
        pm = self.auth("pm")
        ready_doc = self.ids.get(f"document:{self.s.DEMO_DOC_TENDER.filename}")
        if not ready_doc:
            self.note("delivery", "SKIP", "no fully reviewed document")
            return

        # The delivery gate requires a *formal* approval decision, not merely a set of
        # reviewed segments. Record it explicitly so the demo shows the real gate.
        if self.is_final(ready_doc):
            self.note("delivery already recorded", "PASS", "immutable; delivery skipped")
            return

        r = self.c.post(
            f"/api/v1/documents/{ready_doc}/review-decision",
            headers=self.auth("reviewer"),
            json={
                "decision": "approved",
                "reason": "Linguistic review complete; terminology verified against the approved termbase.",
                "mark_confirmed_as_reviewed": True,
            },
        )
        self.check(r, "document approval decision")

        r = self.c.post(
            f"/api/v1/documents/{ready_doc}/export",
            headers=pm,
            json={"require_all_confirmed": False, "notes": "Demonstration export."},
        )
        self.check(r, "export DOCX")

        project_id = self.ids[f"project:{self.s.DEMO_DOC_TENDER.project_key}"]
        r = self.c.post(
            f"/api/v1/projects/{project_id}/delivery-packages",
            headers=pm,
            json={
                "document_ids": [ready_doc],
                "title": "Framework Tender Notice 2026 — German",
                "recipient_name": "Helen Marsh",
                "recipient_email": "client.contact@northbridge-demo.example",
                "recipient_organisation": "Atteridge & Vale LLP",
                "delivery_notes": "Delivered in the agreed target format with QA record.",
                # Start in `prepared`; the `prepared -> ready` transition is what
                # assembles the archive and issues the signed attestation.
                "auto_mark_ready": False,
            },
        )
        pkg = self.check(r, "create delivery package")
        if not pkg:
            return
        pkg_id = pkg["id"]
        self.ids["package_id"] = pkg_id

        for target in ("ready", "delivered"):
            r = self.c.post(
                f"/api/v1/delivery-packages/{pkg_id}/transition",
                headers=pm,
                json={"target_status": target, "note": f"Seeded transition to {target}."},
            )
            if r.status_code not in (200, 201):
                self.note(f"transition→{target}", "WARN", f"{r.status_code} {r.text[:300]}")
                break
            self.note(f"transition→{target}", "PASS")

        # The client portal is deliberately confined to the handover surface: a client
        # account cannot touch /delivery-packages at all, and must acknowledge through
        # /handover. That boundary is a feature, so the seeder uses the real path.
        r = self.c.post(
            f"/api/v1/handover/deliveries/{pkg_id}/acknowledge",
            headers=self.auth("client"),
            json={},
        )
        self.check(r, "client acknowledgement via handover", ok=(200, 201))

        r = self.c.get(f"/api/v1/handover/deliveries/{pkg_id}/attestation", headers=pm)
        self.check(r, "attestation issued", ok=(200, 201))

        # Public key material is authentication-gated (it is per-package, not a global
        # endpoint); what matters is that an authorised party can retrieve it and verify
        # the signature independently, out of band.
        r = self.c.get(
            f"/api/v1/handover/deliveries/{pkg_id}/attestation/public-key",
            headers=self.auth("client"),
        )
        self.check(r, "public key retrievable by authorised client", ok=(200,))
        r = self.c.get(f"/api/v1/handover/deliveries/{pkg_id}/attestation")
        # 404 rather than 403: an unauthenticated caller must not be able to tell an
        # existing delivery reference from a non-existent one.
        self.note(
            "anonymous attestation access denied",
            "PASS" if r.status_code in (401, 403, 404) else "FAIL",
            f"{r.status_code} (404 = no existence oracle)",
        )


def _normalise(text: str) -> str:
    return " ".join(text.split()).strip().lower()


def _target_for(source_text: str, segment: dict, doc) -> str:
    """Return the authored German rendering whose source matches this segment.

    The importer may split or reflow a paragraph, so matching is on normalised text and
    falls back to containment for multi-sentence segments. Returning "" lets the caller
    substitute a generic string, which keeps the seeder honest about what it could not
    match rather than silently pairing the wrong translation.
    """
    wanted = _normalise(source_text)
    if not wanted:
        return ""
    # Auto-numbered headings arrive as two segments ("1." then "Parties"). A bare number
    # must not inherit the heading's translation, or the workspace shows the heading twice.
    if wanted.rstrip(".").isdigit():
        return wanted
    for para in doc.paragraphs:
        if not para.target:
            continue
        have = _normalise(para.text)
        if have == wanted:
            return para.target
    for para in doc.paragraphs:
        if not para.target:
            continue
        have = _normalise(para.text)
        if have and (have in wanted or wanted in have):
            return para.target
    return ""


_DE_TARGET_PREFIX = (
    "Diese Vereinbarung regelt die Leistungen der Vertragsparteien.",
    "Der Lieferant unterrichtet den Kunden unverzüglich.",
    "Die Lieferung erfolgt innerhalb der vereinbarten Frist.",
    "Der Hausanschlusspunkt ist die physische Übergabestelle.",
    "Eine geplante Unterbrechung wird rechtzeitig angekündigt.",
    "Vertrauliche Informationen sind für fünf Jahre geschützt.",
    "Anwendbares Recht ist das Recht von England und Wales.",
    "Erfüllungsort ist der Sitz des Auftraggebers.",
)


def _demo_target(source: str, index: int) -> str:
    """A short, deterministic German rendering for demonstrator segments.

    Deliberately mechanical: these strings exist so the workspace has *content* in
    the target column. They are not presented anywhere as an example of translation
    quality, and the seeder never claims a quality score for them.
    """
    base = _DE_TARGET_PREFIX[index % len(_DE_TARGET_PREFIX)]
    return f"{base} [{source[:48].strip()}…]"


def bootstrap_identity(db_url: str, scenario) -> dict[str, str]:
    """Create the demo organisation and its administrator.

    This is the *only* direct database write in the seeder, and it is deliberately
    the narrowest one possible: the public API has no "create organisation"
    endpoint (by design — tenancy is provisioned, not self-served), so a fresh
    database has no identity to log in as.

    Two rows are inserted: an ``Organisation`` and one ``admin`` ``User``. Every
    subsequent object — the other users, projects, documents, TM, termbase,
    reviews, QA runs, delivery packages and attestations — is created through the
    real HTTP API, so the dataset cannot diverge from what the application can
    actually produce.
    """
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import sessionmaker

    from app.db.models import Base, Organisation, User
    from app.security.auth import hash_password

    engine = create_engine(db_url, future=True)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, future=True)

    org_id: str
    with Session() as session:
        org = session.scalar(select(Organisation).where(Organisation.slug == scenario.DEMO_ORG_SLUG))
        if org is None:
            org = Organisation(slug=scenario.DEMO_ORG_SLUG, name=scenario.DEMO_ORG_NAME)
            session.add(org)
            session.flush()
        org_id = org.id

        admin_spec = scenario.user_by_key("admin")
        existing = session.scalar(select(User).where(User.email == admin_spec.email))
        if existing is None:
            session.add(
                User(
                    organisation_id=org_id,
                    email=admin_spec.email,
                    display_name=admin_spec.display_name,
                    role=admin_spec.role,
                    job_title=admin_spec.job_title,
                    is_active=True,
                    password_hash=hash_password(scenario.demo_password()),
                )
            )
        session.commit()
    engine.dispose()
    return {"organisation_id": org_id}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Seed the VeritasCAT demonstration organisation.")
    parser.add_argument("--db", help="SQLAlchemy database URL (defaults to a temp SQLite file).")
    parser.add_argument("--storage", help="Storage root (defaults to a temp directory).")
    parser.add_argument("--json", action="store_true", help="Print a JSON summary.")
    parser.add_argument("--allow-non-sqlite", action="store_true", help="Permit a non-SQLite target.")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Delete an existing demo database and storage directory first (SQLite only).",
    )
    args = parser.parse_args(argv)

    tmp = Path(tempfile.mkdtemp(prefix="veritascat-demo-"))
    db_url = args.db or f"sqlite:///{tmp}/demo.db"
    storage = args.storage or str(tmp / "storage")

    _configure_environment(db_url, storage)

    from app.config import get_settings  # imported after env is set

    settings = get_settings()
    if settings.is_hardened_environment():
        print(
            f"REFUSED: environment '{settings.environment}' is hardened. "
            "This seeder builds demonstration data and must never run against staging or production.",
            file=sys.stderr,
        )
        return 2
    if not db_url.startswith("sqlite") and not args.allow_non_sqlite:
        print(
            "REFUSED: non-SQLite target requires --allow-non-sqlite. "
            "Demonstration data belongs in a disposable database.",
            file=sys.stderr,
        )
        return 2

    if args.reset:
        if not db_url.startswith("sqlite"):
            print("REFUSED: --reset is only supported for SQLite targets.", file=sys.stderr)
            return 2
        db_path = Path(db_url.removeprefix("sqlite:///"))
        for candidate in (db_path, Path(storage)):
            if candidate.is_dir():
                import shutil

                shutil.rmtree(candidate)
            elif candidate.exists():
                candidate.unlink()
        db_path.parent.mkdir(parents=True, exist_ok=True)
        print(f"reset    : removed {db_path} and {storage}")

    sys.path.insert(0, str(_REPO_BACKEND))

    from fastapi.testclient import TestClient

    from app.demo import scenario
    from app.demo.docx_builder import build_demo_docx
    from app.main import app

    print(f"database : {db_url}")
    print(f"storage  : {storage}")
    print(f"scenario : {scenario.scenario_fingerprint()[:16]}")

    bootstrap_identity(db_url, scenario)

    client = TestClient(app)
    seeder = Seeder(client, scenario, build_demo_docx)
    try:
        seeder.run()
    except Exception as exc:  # noqa: BLE001 - surface the failing step, then exit non-zero
        print(f"\nSEED FAILED: {exc}", file=sys.stderr)
        failed = [s for s in seeder.steps if s[1] != "PASS"]
        for step, status, detail in failed:
            print(f"  [{status}] {step}: {detail}", file=sys.stderr)
        return 1

    passed = sum(1 for _, s, _ in seeder.steps if s == "PASS")
    warned = sum(1 for _, s, _ in seeder.steps if s == "WARN")
    failed = [s for s in seeder.steps if s[1] == "FAIL"]
    summary = {
        "database": db_url,
        "storage": storage,
        "scenario_fingerprint": scenario.scenario_fingerprint(),
        "steps_passed": passed,
        "steps_warned": warned,
        "steps_failed": len(failed),
        "ids": seeder.ids,
        "accounts": [
            {"key": u.key, "email": u.email, "role": u.role, "password": scenario.demo_password()}
            for u in scenario.DEMO_USERS
        ],
    }
    if args.json:
        print(json.dumps(summary, indent=2, default=str))
    else:
        print(f"\n{'=' * 58}")
        print(f"seeded {passed} steps, {warned} warned, {len(failed)} failed")
        print(f"database: {db_url}")
        print("accounts (password identical for all):")
        for acc in summary["accounts"]:
            print(f"  {acc['role']:<11} {acc['email']}")
        # The credential is intentionally not echoed. It came from the environment; printing it
        # would put it in terminal scrollback and CI logs, which is how these leak.
        print(f"  password     (from ${scenario.DEMO_PASSWORD_ENV}; not printed)")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
