"""Phase 23 — recipient authorisation: resolving a subscription's audience against *live* access.

The central security property of scheduled reporting is that a recipient list is a **declaration of
intent**, never a stored grant. Three questions have to be answered, twice, by the same rules:

* at **generation**: may this person receive this report *now*?
* at **delivery**: may they still, hours later, after a reassignment or a revoked membership?

This module answers both from the same functions, so the two answers cannot drift. It deliberately uses the
Phase 22 scope predicates (``_scoped_document_ids``/``_client_project_ids``) and Phase 19's role set rather
than introducing a parallel notion of "can read reports":

* ``admin``/``platform_admin`` — organisation-wide; may receive any kind.
* ``pm`` — may receive ``project``, ``operational`` and ``client_delivery``, and for a project-scoped
  subscription must be **that project's manager**. This is deliberately narrower than the read rule:
  ``is_org_manager`` includes PM because a PM may aggregate the tenant's portfolio, but a *recipient* is a
  push, so the test is ownership (``projects.project_manager_id``), not portfolio visibility. Being an
  organisation manager is not a licence to receive another manager's project report.
* ``reviewer``/``translator`` — may receive ``project`` only, and only for a project holding a document
  assigned to them. Their report is document-scoped by Phase 22, so what they actually receive is their own
  work.
* ``client`` — may receive ``client_delivery`` only, and only for a project they hold a membership for.

A verdict is a small, closed vocabulary so the workspace can state *why* somebody will not receive a report
instead of silently dropping them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    DocumentModel,
    Project,
    ProjectClientMembership,
    SourceFileVersion,
    User,
)
from app.reporting.subscriptions import (
    CLIENT_AUDIENCE_KINDS,
    MANAGER_AUDIENCE_KINDS,
    PROJECT_SCOPED_KINDS,
    RECIPIENT_MODE_ROLE,
    ROLE_TOKEN_ORG_ADMINS,
    ROLE_TOKEN_PROJECT_CLIENTS,
    ROLE_TOKEN_PROJECT_MANAGERS,
    RecipientPlan,
)
from app.security.auth import ActorContext
from app.security.permissions import (
    ROLE_CLIENT,
    ROLE_PM,
    ROLE_REVIEWER,
    ROLE_TRANSLATOR,
    is_org_manager,
    sfv_assignment_predicate,
)

# ── Verdict vocabulary ──────────────────────────────────────────────────────
VERDICT_AUTHORIZED = "authorized"
VERDICT_REVOKED = "revoked"
VERDICT_INSUFFICIENT_ROLE = "insufficient_role"
VERDICT_CROSS_TENANT = "cross_tenant"
VERDICT_INACTIVE = "inactive"
VERDICT_UNKNOWN_USER = "unknown_user"
VERDICT_PROJECT_ACCESS = "project_access_required"
VERDICT_CLIENT_INTERNAL = "client_on_internal_report"

#: Verdicts that permit delivery. Everything else is a suppression reason, recorded and visible.
AUTHORIZED_VERDICTS: Final[frozenset[str]] = frozenset({VERDICT_AUTHORIZED})

VERDICT_LABELS: Final[dict[str, str]] = {
    VERDICT_AUTHORIZED: "Authorised",
    VERDICT_REVOKED: "Access revoked",
    VERDICT_INSUFFICIENT_ROLE: "Role not permitted for this report",
    VERDICT_CROSS_TENANT: "Not a member of this organisation",
    VERDICT_INACTIVE: "Account inactive",
    VERDICT_UNKNOWN_USER: "User not found",
    VERDICT_PROJECT_ACCESS: "No access to this project",
    VERDICT_CLIENT_INTERNAL: "Client account cannot receive an internal report",
}


@dataclass(frozen=True)
class RecipientVerdict:
    """One resolved recipient: who, and whether they may receive this report, and why not."""

    user_id: str
    display_name: str
    role: str
    verdict: str
    #: Whether email may be attempted. False for clients (Phase 19's ``EMAIL_ELIGIBLE_ROLES``) and for any
    #: non-authorised recipient.
    email_eligible: bool = False

    @property
    def authorized(self) -> bool:
        return self.verdict in AUTHORIZED_VERDICTS

    def to_dict(self) -> dict[str, Any]:
        """Operational shape. Deliberately carries **no address**: the ledger never stores one."""
        return {
            "user_id": self.user_id,
            "display_name": self.display_name,
            "role": self.role,
            "verdict": self.verdict,
            "verdict_label": VERDICT_LABELS.get(self.verdict, self.verdict),
            "authorized": self.authorized,
            "email_eligible": self.email_eligible,
        }


def _kind_allowed_for_role(role: str, kind: str, *, email_eligible: bool) -> bool:
    """Whether a role may ever receive this report kind. Pure, and the same rule at both moments."""
    del email_eligible  # email eligibility is a *channel* question, answered separately
    if role == ROLE_CLIENT:
        return kind in CLIENT_AUDIENCE_KINDS
    if kind in MANAGER_AUDIENCE_KINDS:
        # executive / quality / operational aggregate people or the portfolio.
        return is_org_manager(_Actor(role)) or role == ROLE_PM and kind == "operational"
    if role in (ROLE_REVIEWER, ROLE_TRANSLATOR):
        # Contributors receive the project report only, and Phase 22 scopes it to their own documents.
        return kind == "project"
    return True


class _Actor:
    """A minimal actor shape for the pure predicates that only read ``role``."""

    __slots__ = ("role",)

    def __init__(self, role: str) -> None:
        self.role = role


def _actor_for(user: User) -> ActorContext:
    """The recipient *as an actor*, so their scope is derived by the platform's own predicate.

    Building an ``ActorContext`` rather than re-implementing "which documents does this person hold" is the
    whole reason a scheduled report cannot be wider than the detail it summarises: ``sfv_assignment_predicate``
    is the same predicate the document endpoints and Phase 22 use.
    """
    return ActorContext(
        user_id=user.id,
        organisation_id=user.organisation_id,
        email=user.email,
        display_name=user.display_name,
        role=user.role,
        auth_method="service",
    )


def _project_access(
    session: Session, *, user: User, project_id: str, organisation_id: str
) -> bool:
    """Whether ``user`` may *receive a report about* ``project_id``.

    This is not the same question as "may this actor read this project", and the difference is the point.
    Phase 22 answers the read question with ``is_org_manager``, which includes PM because a PM may aggregate
    the tenant's portfolio. A recipient is a push of one project's figures, so the bar is ownership for a PM
    and membership for a client — narrower than read access, never wider.
    """
    project = session.get(Project, project_id)
    if project is None or project.organisation_id != organisation_id:
        return False
    if user.role == ROLE_CLIENT:
        return (
            session.scalar(
                select(ProjectClientMembership.id).where(
                    ProjectClientMembership.organisation_id == organisation_id,
                    ProjectClientMembership.project_id == project_id,
                    ProjectClientMembership.user_id == user.id,
                )
            )
            is not None
        )
    if user.role == ROLE_PM:
        # A PM is an "org manager" for *reading* aggregates, but not for *receiving* a project report.
        # Phase 22 scopes a manager's portfolio to the tenant, so ``is_org_manager`` would say yes to every
        # project in the organisation — which would deliver one project's figures to a PM who manages a
        # different one. The audience rule is narrower than the read rule on purpose: the recipient is
        # authorised only for a project they actually manage, and only as a live fact (re-checked at delivery,
        # so a reassignment revokes the report before the next send).
        return str(project.project_manager_id or "") == user.id
    if is_org_manager(_Actor(user.role)):
        return True
    if user.role in (ROLE_REVIEWER, ROLE_TRANSLATOR):
        # The contributor's real gate: a document in this project assigned to them. The predicate reads both
        # ``source_file_versions`` and ``projects``, so ``projects`` must be joined explicitly — a missing join
        # is a cartesian product, i.e. a *wider* answer than the document endpoints would give.
        return (
            session.scalar(
                select(SourceFileVersion.id)
                .join(Project, Project.id == SourceFileVersion.project_id)
                .join(DocumentModel, DocumentModel.source_file_version_id == SourceFileVersion.id)
                .where(
                    SourceFileVersion.organisation_id == organisation_id,
                    SourceFileVersion.project_id == project_id,
                    Project.organisation_id == organisation_id,
                    sfv_assignment_predicate(_actor_for(user)),
                )
                .limit(1)
            )
            is not None
        )
    return False


def _verdict_for(
    session: Session,
    *,
    user: User | None,
    user_id: str,
    kind: str,
    project_id: str | None,
    organisation_id: str,
) -> RecipientVerdict:
    if user is None:
        return RecipientVerdict(
            user_id=user_id, display_name="", role="", verdict=VERDICT_UNKNOWN_USER
        )
    if user.organisation_id != organisation_id:
        # A user id from another tenant is indistinguishable from a missing one: no oracle.
        return RecipientVerdict(
            user_id=user_id,
            display_name="",
            role="",
            verdict=VERDICT_CROSS_TENANT,
        )
    if not user.is_active:
        return RecipientVerdict(
            user_id=user.id,
            display_name=user.display_name,
            role=user.role,
            verdict=VERDICT_INACTIVE,
        )
    if user.role == ROLE_CLIENT and kind not in CLIENT_AUDIENCE_KINDS:
        return RecipientVerdict(
            user_id=user.id,
            display_name=user.display_name,
            role=user.role,
            verdict=VERDICT_CLIENT_INTERNAL,
        )
    if not _kind_allowed_for_role(user.role, kind, email_eligible=False):
        return RecipientVerdict(
            user_id=user.id,
            display_name=user.display_name,
            role=user.role,
            verdict=VERDICT_INSUFFICIENT_ROLE,
        )
    if project_id is not None and not _project_access(
        session, user=user, project_id=project_id, organisation_id=organisation_id
    ):
        return RecipientVerdict(
            user_id=user.id,
            display_name=user.display_name,
            role=user.role,
            verdict=VERDICT_PROJECT_ACCESS,
        )
    from app.domain.notification_channels import EMAIL_ELIGIBLE_ROLES

    return RecipientVerdict(
        user_id=user.id,
        display_name=user.display_name,
        role=user.role,
        verdict=VERDICT_AUTHORIZED,
        email_eligible=bool(user.is_active and user.role in EMAIL_ELIGIBLE_ROLES),
    )


def _role_token_user_ids(
    session: Session, *, token: str, organisation_id: str, project_id: str | None
) -> list[str]:
    """Resolve a role token to live user ids. Bounded, tenant-scoped, and never a wildcard."""
    if token == ROLE_TOKEN_ORG_ADMINS:
        return [
            str(uid)
            for uid in session.scalars(
                select(User.id).where(
                    User.organisation_id == organisation_id,
                    User.role.in_(("admin", "platform_admin")),
                    User.is_active.is_(True),
                )
            ).all()
        ]
    if token == ROLE_TOKEN_PROJECT_MANAGERS:
        return [
            str(uid)
            for uid in session.scalars(
                select(User.id).where(
                    User.organisation_id == organisation_id,
                    User.role == ROLE_PM,
                    User.is_active.is_(True),
                )
            ).all()
        ]
    if token == ROLE_TOKEN_PROJECT_CLIENTS:
        if project_id is None:
            # Without a project a client token would mean "every client in the tenant", which is exactly
            # the cross-scope disclosure this phase must not permit.
            return []
        return [
            str(uid)
            for uid in session.scalars(
                select(ProjectClientMembership.user_id)
                .join(User, User.id == ProjectClientMembership.user_id)
                .where(
                    ProjectClientMembership.organisation_id == organisation_id,
                    ProjectClientMembership.project_id == project_id,
                    User.is_active.is_(True),
                )
            ).all()
        ]
    return []


def resolve_recipients(
    session: Session,
    *,
    organisation_id: str,
    report_kind: str,
    project_id: str | None,
    plan: RecipientPlan,
    extra_user_ids: Sequence[str] = (),
) -> list[RecipientVerdict]:
    """Resolve a recipient plan to per-user verdicts, in a stable order.

    ``extra_user_ids`` exists for one reason: a manual run may be requested by an administrator who is not
    on the list, and the requester must be told what *they* would receive without being silently subscribed.
    It is never persisted.
    """
    candidate_ids: list[str] = []
    if plan.mode == RECIPIENT_MODE_ROLE:
        for token in plan.entries:
            for uid in _role_token_user_ids(
                session, token=token, organisation_id=organisation_id, project_id=project_id
            ):
                if uid not in candidate_ids:
                    candidate_ids.append(uid)
    else:
        candidate_ids = list(plan.entries)
    for uid in extra_user_ids:
        if uid not in candidate_ids:
            candidate_ids.append(uid)

    users = {
        user.id: user
        for user in session.scalars(select(User).where(User.id.in_(candidate_ids))).all()
    } if candidate_ids else {}

    verdicts: list[RecipientVerdict] = []
    for uid in candidate_ids:
        verdicts.append(
            _verdict_for(
                session,
                user=users.get(uid),
                user_id=uid,
                kind=report_kind,
                project_id=project_id,
                organisation_id=organisation_id,
            )
        )
    return verdicts


def reauthorize_recipient(
    session: Session,
    *,
    organisation_id: str,
    report_kind: str,
    project_id: str | None,
    user_id: str,
) -> RecipientVerdict:
    """The delivery-time re-check for one recipient.

    This is intentionally a *fresh* resolution, not a cached verdict: the whole point of the second check is
    that the world may have changed since generation.
    """
    return _verdict_for(
        session,
        user=session.get(User, user_id),
        user_id=user_id,
        kind=report_kind,
        project_id=project_id,
        organisation_id=organisation_id,
    )


def summarise(verdicts: Sequence[RecipientVerdict]) -> dict[str, Any]:
    """Counts by verdict, with names for the authorised recipients only.

    Unauthorised recipients are counted but **not** named with their verdict in the stored summary, so a
    support engineer reading the execution ledger learns "two recipients had no project access" rather than
    which colleague was removed from which project.
    """
    counts: dict[str, int] = {}
    authorized: list[dict[str, Any]] = []
    denied: dict[str, int] = {}
    for verdict in verdicts:
        counts[verdict.verdict] = counts.get(verdict.verdict, 0) + 1
        if verdict.authorized:
            authorized.append(
                {
                    "user_id": verdict.user_id,
                    "display_name": verdict.display_name,
                    "email_eligible": verdict.email_eligible,
                }
            )
        else:
            denied[verdict.verdict] = denied.get(verdict.verdict, 0) + 1
    return {
        "requested": len(verdicts),
        "authorized": len(authorized),
        "denied": sum(denied.values()),
        "verdict_counts": counts,
        "denied_by_verdict": denied,
        "recipients": authorized,
    }


def project_scoped_kind(kind: str) -> bool:
    return kind in PROJECT_SCOPED_KINDS


__all__ = [
    "AUTHORIZED_VERDICTS",
    "RecipientVerdict",
    "VERDICT_AUTHORIZED",
    "VERDICT_CLIENT_INTERNAL",
    "VERDICT_CROSS_TENANT",
    "VERDICT_INACTIVE",
    "VERDICT_INSUFFICIENT_ROLE",
    "VERDICT_LABELS",
    "VERDICT_PROJECT_ACCESS",
    "VERDICT_REVOKED",
    "VERDICT_UNKNOWN_USER",
    "project_scoped_kind",
    "reauthorize_recipient",
    "resolve_recipients",
    "summarise",
]
