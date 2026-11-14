"""Deterministic synthetic YAML localization fixture builders (Vue i18n & Rails).

Generates strictly synthetic locale dictionaries in memory (zero customer data)
covering nested structures, pluralization, interpolation (`{name}` / `%{name}`),
ICU messages, inline HTML tags, arrays, non-string values, empty strings, comments,
BOM/CRLF variants, RTL Dari/Pashto/Arabic content, multi-root Rails files, and
adversarial/malformed documents for security tests.
"""

from __future__ import annotations

VUE_I18N_FIXTURE = """# Vue i18n synthetic fixture — comments must survive round trips
nav:
  home: "Home"
  about: "About us"
  back: "Back to dashboard"
greeting: "Hello {name}, you have {count} new messages"
railsy: "Welcome %{user} to the portal"
plural_pipe: "no items | one item | {count} items"
icu_message: "{count, plural, one {# file} other {# files}}"
html_inline: "Click <strong>here</strong> to continue"
empty_value: ""
version: 2
enabled: true
days:
  - Sunday
  - Monday
meta:
  dari_copy: "قرارداد خدمات تدارکاتی کابل ۲۰۲۶ آماده امضا شد."
  pashto_copy: "د کابل تدارکاتو پروژه په ټوله بشپړ دی."
  arabic_copy: "اتفاقية الخدمات تمت في المكتب المركزي."
  mixed_copy: "Contract 2026 مطابق معیارها است."
  rtl_mixed_latin: "Clause 4.2 ضمیمه قرارداد معتبر است."
"""

RAILS_LOCALE_FIXTURE = """# Rails locale synthetic fixture
en:
  activerecord:
    models:
      user: "User account"
    attributes:
      user:
        email: "Email address"
  plural_sample:
    one: "one item"
    other: "%{count} items"
    few: "a few items"
    many: "%{count} items"
  greeting: "Good morning, %{name}!"
  errors:
    blank: "can't be blank"
    taken: "has already been taken"
  long_sentence: "The supplier shall submit monthly progress reports before the fifteenth day of each calendar month."
"""

RAILS_MULTI_ROOT_FIXTURE = """en:
  title: "English title"
  subtitle: "English subtitle"
fa:
  title: "عنوان فارسی"
  subtitle: "زیرعنوان فارسی"
"""

RAILS_MISMATCHED_ROOT_FIXTURE = """fa:
  only_root: "فقط ریشه فارسی"
  second: "متن دوم"
"""


def vue_i18n_yaml() -> bytes:
    return VUE_I18N_FIXTURE.encode("utf-8")


def rails_locale_yaml() -> bytes:
    return RAILS_LOCALE_FIXTURE.encode("utf-8")


def rails_multi_root_yaml() -> bytes:
    return RAILS_MULTI_ROOT_FIXTURE.encode("utf-8")


def rails_mismatched_root_yaml() -> bytes:
    return RAILS_MISMATCHED_ROOT_FIXTURE.encode("utf-8")


def merge_keys_yaml() -> bytes:
    return (
        'base: &base_defaults\n  greeting: "Hello"\n'
        "derived:\n  <<: *base_defaults\n  farewell: \"Goodbye\"\n"
    ).encode("utf-8")


def bom_yaml(content: bytes | None = None) -> bytes:
    return b"\xef\xbb\xbf" + (content or vue_i18n_yaml())


def crlf_yaml(content: bytes | None = None) -> bytes:
    return (content or vue_i18n_yaml()).replace(b"\n", b"\r\n")


# ── Adversarial / malformed variants ─────────────────────────────────────────


def duplicate_keys_yaml() -> bytes:
    return b"greeting: hello\ngreeting: goodbye\n"


def python_tag_yaml() -> bytes:
    return b"payload: !!python/object/apply:os.system [\"id\"]\n"


def root_list_yaml() -> bytes:
    return b"- first\n- second\n"


def malformed_yaml() -> bytes:
    return b"a: 1\n  b: 2\n"


def non_string_keys_yaml() -> bytes:
    return b"1: one\n2: two\n"


def k8s_manifest_yaml() -> bytes:
    return b"apiVersion: v1\nkind: Pod\nmetadata:\n  name: nginx\n"


def docker_compose_yaml() -> bytes:
    return b"version: '3'\nservices:\n  web:\n    image: nginx:latest\n"


def github_workflow_yaml() -> bytes:
    return (
        b"name: CI\non: [push]\njobs:\n  build:\n    runs-on: ubuntu-latest\n"
        b"    steps:\n      - uses: actions/checkout@v4\n"
    )


def ambiguous_roots_yaml() -> bytes:
    """Half locale-rooted, half dictionary: profile is genuinely ambiguous."""
    return b'en:\n  title: "Hello"\nnav:\n  home: "Home"\n'


def empty_yaml() -> bytes:
    return b"# only a comment, no document\n"


def unbalanced_icu_yaml() -> bytes:
    return b'message: "{count, plural, one {# file"\n'


def alias_bomb_yaml(levels: int = 60) -> bytes:
    lines = ["a0: &a0 ['x', 'x']"]
    lines += [f"a{i}: &a{i} [*a{i - 1}, *a{i - 1}]" for i in range(1, levels)]
    return ("\n".join(lines) + "\n").encode("utf-8")


def depth_bomb_yaml(depth: int = 80) -> bytes:
    lines = ["root:"]
    lines += ["  " * (i + 1) + f"k{i}:" for i in range(depth)]
    lines += ["  " * (depth + 1) + "leaf: deep"]
    return ("\n".join(lines) + "\n").encode("utf-8")


def wide_map_yaml(keys: int = 500) -> bytes:
    lines = [f"key{i}: \"value {i}\"" for i in range(keys)]
    return ("\n".join(lines) + "\n").encode("utf-8")
