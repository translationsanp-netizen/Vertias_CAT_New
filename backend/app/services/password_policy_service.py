"""Centralized enterprise password-policy service (P0-B WP-3).

Single authoritative validation service enforced across every password-writing path:
- `POST /api/v1/auth/password/change` (authenticated password change)
- `PATCH /api/v1/auth/profile` (`new_password`)
- `POST /api/v1/admin/users` (administrator user creation)
- `PATCH /api/v1/admin/users/{user_id}` (`reset_password`)
- `POST /api/v1/auth/password-reset/confirm` (self-service password reset confirmation)
- `Settings.validate_deployment_security()` & `seed_default_identities()` (bootstrap credential validation)

Security & compatibility invariants:
1. Length bounds: `15` to `256` Unicode scalar code points (`PASSWORD_MIN_LENGTH = 15`,
   `PASSWORD_MAX_LENGTH = 256`) and at most `1024` UTF-8 bytes (`PASSWORD_MAX_UTF8_BYTES = 1024`),
   checked before any hashing or unbounded allocation.
2. International & passphrase friendly: permits spaces, multi-word passphrases, non-Latin scripts
   (Dari/Pashto/Arabic including ZWNJ `U+200C`, CJK, Cyrillic, accented Latin), symbols, and emoji
   (including ZWJ `U+200D`), with NO arbitrary character-class composition rules and NO forced
   periodic password rotation.
3. Zero silent mutation: NEVER trims, lowercases, Unicode-normalizes, or alters the password
   being hashed or verified. Transient normalized projections are used strictly in-memory for
   blocklist and account-identifier comparisons and immediately discarded.
4. Rejects non-string inputs, lone UTF-16 surrogates, ASCII/C1 control characters (`Cc`),
   line/paragraph separators (`Zl`, `Zp`), and bidirectional text-spoofing overrides.
5. Local deterministic blocklist + weak structural pattern rejection + account-identifier
   rejection, with zero external API calls and zero raw-password logging or error echoing.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import TYPE_CHECKING
import unicodedata

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.security.common_passwords import (
    COMMON_BLOCKLIST_PASSWORDS,
    COMMON_WEAK_ROOTS,
    KEYBOARD_ROW_STRIPS,
)

if TYPE_CHECKING:
    from app.db.models import Organisation, User

PASSWORD_MIN_LENGTH = 15
PASSWORD_MAX_LENGTH = 256
PASSWORD_MAX_UTF8_BYTES = 1024

# Bidirectional override/isolate control code points that can visually spoof password characters
_BIDI_SPOOF_CODEPOINTS = frozenset(
    {
        0x202A,  # LEFT-TO-RIGHT EMBEDDING
        0x202B,  # RIGHT-TO-LEFT EMBEDDING
        0x202C,  # POP DIRECTIONAL FORMATTING
        0x202D,  # LEFT-TO-RIGHT OVERRIDE
        0x202E,  # RIGHT-TO-LEFT OVERRIDE
        0x2066,  # LEFT-TO-RIGHT ISOLATE
        0x2067,  # RIGHT-TO-LEFT ISOLATE
        0x2068,  # FIRST STRONG ISOLATE
        0x2069,  # POP DIRECTIONAL ISOLATE
    }
)

_LEET_TRANSLATION_TABLE = str.maketrans(
    {
        "@": "a",
        "4": "a",
        "3": "e",
        "1": "i",
        "!": "i",
        "|": "i",
        "0": "o",
        "$": "s",
        "5": "s",
        "7": "t",
        "+": "t",
    }
)

_IDENTIFIER_SPLIT_RE = re.compile(r"[._+\-\s@/\\]+")


@dataclass(frozen=True)
class AccountPasswordContext:
    """Non-secret account identity attributes checked against predictable password reuse."""

    email: str = ""
    display_name: str = ""
    organisation_slug: str = ""
    organisation_name: str = ""
    role: str = ""

    @classmethod
    def from_user(
        cls,
        user: User,
        organisation: Organisation | None = None,
    ) -> AccountPasswordContext:
        return cls(
            email=user.email or "",
            display_name=user.display_name or "",
            organisation_slug=(organisation.slug if organisation is not None else "") or "",
            organisation_name=(organisation.name if organisation is not None else "") or "",
            role=user.role or "",
        )


class PasswordPolicyViolationError(ValueError):
    """Safe domain-neutral password policy failure (never carries raw password material)."""

    def __init__(self, rule: str, message: str, recovery_hint: str) -> None:
        super().__init__(message)
        self.rule = rule
        self.safe_message = message
        self.recovery_hint = recovery_hint

    def to_domain_error(self, *, http_status: int = 422) -> CatDomainError:
        return CatDomainError(
            DiagnosticErrorCode.PASSWORD_POLICY_VIOLATION,
            self.safe_message,
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=http_status,
            recovery_hint=self.recovery_hint,
            diagnostics={
                "policy_rule": self.rule,
                "min_length": PASSWORD_MIN_LENGTH,
                "max_length": PASSWORD_MAX_LENGTH,
            },
        )


def _collapse_alnum(text: str) -> str:
    return "".join(ch for ch in text if ch.isalnum())


def _letters_only(text: str) -> str:
    return "".join(ch for ch in text if unicodedata.category(ch).startswith("L"))


def _is_sequential_or_keyboard_walk(collapsed_lower: str) -> bool:
    if len(collapsed_lower) < 8:
        return False
    # Strictly monotonic code-point progression (e.g., `abcdefghijklmno` or `9876543210...`)
    diffs = {ord(collapsed_lower[i + 1]) - ord(collapsed_lower[i]) for i in range(len(collapsed_lower) - 1)}
    if diffs in ({1}, {-1}):
        return True

    for strip in KEYBOARD_ROW_STRIPS:
        tiled_fwd = strip * ((len(collapsed_lower) // len(strip)) + 3)
        tiled_rev = strip[::-1] * ((len(collapsed_lower) // len(strip)) + 3)
        if collapsed_lower in tiled_fwd or collapsed_lower in tiled_rev:
            return True
    return False


def _is_tiled_short_repeat(text_lower: str) -> bool:
    n = len(text_lower)
    if n < 8:
        return False
    for unit_len in range(1, 7):
        if unit_len >= n:
            break
        unit = text_lower[:unit_len]
        repeated = (unit * ((n // unit_len) + 1))[:n]
        if repeated == text_lower:
            return True
    return False


_OUTER_PAD_RE = re.compile(r"^[\d\s!\"#$%&'()*+,\-./:;<=>?\[\\\]^_`{|}~]+|[\d\s!\"#$%&'()*+,\-./:;<=>?\[\\\]^_`{|}~]+$")


def _matches_common_weak_root(nfkc_cf: str) -> bool:
    """Detect common dictionary roots padded solely with digits, punctuation, or repeats."""
    core_unpadded = _OUTER_PAD_RE.sub("", nfkc_cf)
    alpha_plain = _letters_only(nfkc_cf)
    alpha_leet_full = _letters_only(nfkc_cf.translate(_LEET_TRANSLATION_TABLE))
    alpha_leet_core = _letters_only(core_unpadded.translate(_LEET_TRANSLATION_TABLE))
    for candidate in (alpha_plain, alpha_leet_full, alpha_leet_core):
        if not candidate:
            continue
        if candidate in COMMON_WEAK_ROOTS:
            return True
        for root in COMMON_WEAK_ROOTS:
            if len(candidate) >= len(root) * 2 and len(candidate) % len(root) == 0:
                if root * (len(candidate) // len(root)) == candidate:
                    return True
    return False


def _matches_account_identifiers(
    pw_cf: str,
    pw_nfkc_cf: str,
    context: AccountPasswordContext,
) -> bool:
    email_norm = context.email.strip().casefold()
    if len(email_norm) >= 3 and (email_norm in pw_cf or email_norm in pw_nfkc_cf):
        return True

    raw_tokens: list[str] = []
    if email_norm:
        local_part, _, domain_part = email_norm.partition("@")
        if len(local_part) >= 3:
            raw_tokens.append(local_part)
            for part in _IDENTIFIER_SPLIT_RE.split(local_part):
                if len(part) >= 4:
                    raw_tokens.append(part)
        if len(domain_part) >= 4:
            domain_stem = domain_part.partition(".")[0]
            if len(domain_stem) >= 4:
                raw_tokens.append(domain_stem)

    for field_val in (
        context.display_name,
        context.organisation_slug,
        context.organisation_name,
    ):
        cleaned = field_val.strip().casefold()
        if len(cleaned) >= 4:
            raw_tokens.append(cleaned)
            collapsed = _collapse_alnum(cleaned)
            if len(collapsed) >= 4:
                raw_tokens.append(collapsed)
            for part in _IDENTIFIER_SPLIT_RE.split(cleaned):
                if len(part) >= 4:
                    raw_tokens.append(part)

    if not raw_tokens:
        return False

    # Deduplicate longest-first so full tokens strip cleanly before shorter subtokens
    tokens = sorted({tok for tok in raw_tokens if len(tok) >= 3}, key=len, reverse=True)
    pw_collapsed = _collapse_alnum(pw_nfkc_cf)

    for tok in tokens:
        tok_collapsed = _collapse_alnum(tok)
        if len(tok_collapsed) >= 3 and pw_collapsed == tok_collapsed:
            return True

    # Check whether password is merely an account identifier padded with digits/symbols/<4 letters
    scrubbed = pw_nfkc_cf
    matched_any = False
    for tok in tokens:
        if tok in scrubbed:
            scrubbed = scrubbed.replace(tok, " ")
            matched_any = True
        tok_collapsed = _collapse_alnum(tok)
        if len(tok_collapsed) >= 4 and tok_collapsed in scrubbed:
            scrubbed = scrubbed.replace(tok_collapsed, " ")
            matched_any = True

    if not matched_any and pw_collapsed:
        scrubbed_collapsed = pw_collapsed
        for tok in tokens:
            tok_collapsed = _collapse_alnum(tok)
            if len(tok_collapsed) >= 4 and tok_collapsed in scrubbed_collapsed:
                scrubbed_collapsed = scrubbed_collapsed.replace(tok_collapsed, " ")
                matched_any = True
        if matched_any:
            role_cf = _collapse_alnum(context.role.strip().casefold())
            if len(role_cf) >= 2:
                scrubbed_collapsed = scrubbed_collapsed.replace(role_cf, " ")
            if len(_letters_only(scrubbed_collapsed)) < 4:
                return True
        return False

    if matched_any:
        role_cf = context.role.strip().casefold()
        if len(role_cf) >= 2:
            scrubbed = scrubbed.replace(role_cf, " ")
        if len(_letters_only(scrubbed)) < 4:
            return True

    return False


def validate_password_policy(
    raw_password: object,
    *,
    account_context: AccountPasswordContext | None = None,
    allow_dev_bootstrap_default: bool = False,
    dev_bootstrap_default_value: str | None = None,
) -> None:
    """Validate `raw_password` against the centralized WP-3 enterprise password policy.

    Raises `PasswordPolicyViolationError` on any violation; never mutates `raw_password`
    and never embeds any password characters in raised exceptions or diagnostics.
    """
    if type(raw_password) is not str:
        raise PasswordPolicyViolationError(
            rule="malformed_input",
            message="Password must be a valid Unicode text string.",
            recovery_hint=f"Enter a password or passphrase between {PASSWORD_MIN_LENGTH} and {PASSWORD_MAX_LENGTH} characters.",
        )

    # Check upper code-point bound BEFORE encoding or per-character scanning to bound CPU/RAM
    codepoint_len = len(raw_password)
    if codepoint_len > PASSWORD_MAX_LENGTH:
        raise PasswordPolicyViolationError(
            rule="max_length",
            message=f"Password must not exceed {PASSWORD_MAX_LENGTH} characters.",
            recovery_hint=f"Use a password or passphrase between {PASSWORD_MIN_LENGTH} and {PASSWORD_MAX_LENGTH} characters.",
        )

    # Reject lone surrogates, C0/C1 control characters, line/paragraph separators, and bidi overrides
    for ch in raw_password:
        cp = ord(ch)
        if 0xD800 <= cp <= 0xDFFF:
            raise PasswordPolicyViolationError(
                rule="malformed_unicode",
                message="Password contains malformed Unicode surrogate code points.",
                recovery_hint="Re-enter the password using valid printable characters or spaces.",
            )
        cat = unicodedata.category(ch)
        if cat in {"Cc", "Cs", "Zl", "Zp"} or cp in _BIDI_SPOOF_CODEPOINTS:
            raise PasswordPolicyViolationError(
                rule="unsafe_control_character",
                message="Password must not contain control characters or bidirectional formatting overrides.",
                recovery_hint="Remove non-printing control characters (such as tabs, newlines, or NUL bytes) and try again.",
            )

    try:
        utf8_bytes = raw_password.encode("utf-8", errors="strict")
    except UnicodeEncodeError as exc:
        raise PasswordPolicyViolationError(
            rule="malformed_unicode",
            message="Password contains invalid UTF-8 character sequences.",
            recovery_hint="Re-enter the password using valid UTF-8 characters.",
        ) from None

    if len(utf8_bytes) > PASSWORD_MAX_UTF8_BYTES:
        raise PasswordPolicyViolationError(
            rule="max_byte_length",
            message=f"Password exceeds the maximum encoded byte length ({PASSWORD_MAX_UTF8_BYTES} UTF-8 bytes).",
            recovery_hint=f"Use a password or passphrase of at most {PASSWORD_MAX_LENGTH} characters.",
        )

    if codepoint_len < PASSWORD_MIN_LENGTH:
        raise PasswordPolicyViolationError(
            rule="min_length",
            message=f"Password must be at least {PASSWORD_MIN_LENGTH} characters long.",
            recovery_hint=f"Choose a passphrase or password of {PASSWORD_MIN_LENGTH} to {PASSWORD_MAX_LENGTH} characters.",
        )

    if not raw_password.strip():
        raise PasswordPolicyViolationError(
            rule="blank_or_whitespace",
            message="Password cannot consist solely of whitespace characters.",
            recovery_hint="Include non-whitespace words or characters in your passphrase.",
        )

    # Allow ONLY the explicit non-hardened local development bootstrap constant when requested
    if (
        allow_dev_bootstrap_default
        and dev_bootstrap_default_value is not None
        and raw_password == dev_bootstrap_default_value
    ):
        return

    # Transient comparison views ONLY (input password itself is NEVER normalized or trimmed)
    pw_cf = raw_password.casefold()
    pw_trimmed_cf = raw_password.strip().casefold()
    pw_nfkc_cf = unicodedata.normalize("NFKC", raw_password).strip().casefold()
    pw_collapsed_cf = _collapse_alnum(pw_nfkc_cf)

    if (
        pw_cf in COMMON_BLOCKLIST_PASSWORDS
        or pw_trimmed_cf in COMMON_BLOCKLIST_PASSWORDS
        or pw_nfkc_cf in COMMON_BLOCKLIST_PASSWORDS
        or (pw_collapsed_cf and pw_collapsed_cf in COMMON_BLOCKLIST_PASSWORDS)
        or _matches_common_weak_root(pw_nfkc_cf)
    ):
        raise PasswordPolicyViolationError(
            rule="common_password",
            message="This password is too common or easily guessable.",
            recovery_hint="Choose a unique multi-word passphrase or uncommon password not found in public breach lists.",
        )

    non_space_cf = "".join(ch for ch in pw_nfkc_cf if not ch.isspace())
    if len(set(non_space_cf)) <= 2 or _is_tiled_short_repeat(non_space_cf):
        raise PasswordPolicyViolationError(
            rule="repetitive_pattern",
            message="Password uses a trivially repetitive character pattern.",
            recovery_hint="Choose a varied multi-word passphrase or distinct sequence of characters.",
        )

    if _is_sequential_or_keyboard_walk(non_space_cf) or (
        len(pw_collapsed_cf) >= 12 and _is_sequential_or_keyboard_walk(pw_collapsed_cf)
    ):
        raise PasswordPolicyViolationError(
            rule="sequential_or_keyboard_pattern",
            message="Password uses a predictable sequential or keyboard pattern.",
            recovery_hint="Avoid straight keyboard rows or sequential alphabet/number runs.",
        )

    if account_context is not None and _matches_account_identifiers(
        pw_cf, pw_nfkc_cf, account_context
    ):
        raise PasswordPolicyViolationError(
            rule="contains_account_identifier",
            message="Password must not match or be derived from your email address, name, or organisation.",
            recovery_hint="Choose a passphrase unrelated to your account email, display name, or workspace name.",
        )


def ensure_password_policy(
    raw_password: object,
    *,
    account_context: AccountPasswordContext | None = None,
    http_status: int = 422,
) -> str:
    """Validate `raw_password` and return it completely unmodified, or raise `CatDomainError`."""
    try:
        validate_password_policy(raw_password, account_context=account_context)
    except PasswordPolicyViolationError as exc:
        raise exc.to_domain_error(http_status=http_status) from None
    assert type(raw_password) is str
    return raw_password
