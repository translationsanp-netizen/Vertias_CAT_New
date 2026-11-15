"""Deterministic synthetic YAML localization fixture builders (Vue i18n & Rails).

Generates strictly synthetic locale dictionaries in memory (zero customer data)
covering nested structures, pluralization, interpolation (`{name}` / `%{name}`),
ICU messages, inline HTML tags, arrays, non-string values, empty strings, comments,
BOM/CRLF variants, RTL Dari/Pashto/Arabic content, multi-root Rails files, shared
(acyclic) alias graphs — including nested aliases, alias fan-out, merge keys and
merge-inside-alias — cyclic alias graphs, and adversarial/malformed documents for
security tests.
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


SHARED_ALIAS_FIXTURE = """\
# Shared (acyclic) alias fixture: one anchored mapping, two sibling key paths
shared_block: &shared_block
  greeting: "Hello"
  farewell: "Goodbye"
  status: "Active"
aliased_block: *shared_block
"""

RAILS_SHARED_ALIAS_FIXTURE = """\
# Rails fixture: the source locale mapping is aliased from another locale root
en: &en_messages
  greeting: "Hello"
  farewell: "Goodbye"
fa: *en_messages
"""

ALIAS_SIBLING_FIXTURE = """\
# Two alias paths inside one locale root sharing a single anchored mapping
en:
  primary: &base
    greeting: "Hello"
    farewell: "Goodbye"
  secondary: *base
"""


NESTED_ALIAS_FIXTURE = """\
# Nested alias fixture: an OUTER alias (&section) containing an INNER alias (&shared)
en:
  section: &section
    first: &shared
      title: "Original"
    second: *shared
  other: *section
"""

ALIAS_FANOUT_FIXTURE = """\
# Four key paths sharing one anchored mapping (nested-mapping fan-out)
en:
  a: &sh
    title: "Original"
    note: "Keep me"
  b: *sh
  c: *sh
  d: *sh
"""

NESTED_ALIAS_FANOUT_FIXTURE = """\
# Outer alias whose three inner keys share one nested mapping
en:
  sec: &sec
    one: &inner
      title: "Original"
    two: *inner
    three: *inner
    label: "Section"
  copy: *sec
"""

NESTED_MERGE_DERIVED_FIXTURE = """\
# Merge-key mappings whose merged value is itself a shared nested mapping
en:
  base: &base
    nested: &nested
      x: "One"
  derived:
    <<: *base
    y: "Two"
  derived2:
    <<: *base
    z: "Three"
"""

MERGE_INSIDE_ALIAS_FIXTURE = """\
# A merge-key mapping that is itself aliased from a sibling key
en:
  src: &src
    nested:
      x: "One"
  merged: &merged
    <<: *src
    y: "Two"
  merged_alias: *merged
"""

MIXED_NESTED_ALIAS_FIXTURE = """\
# Mixed outer + inner aliases plus an independent key (comments must survive)
en:
  outer: &outer
    inner: &inner
      title: "Original"
    alias_inner: *inner
    label: "Outer label"
  outer_alias: *outer
  plain: "Plain value"
"""

MIXED_ALIAS_FIXTURE = """\
# Untouched alias pair must stay aliased when an unrelated key is translated
alias_block: &alias_block
  greeting: "Hello"
  farewell: "Goodbye"
alias_copy: *alias_block
standalone: "Translate me"
"""


def nested_alias_yaml() -> bytes:
    """Outer shared mapping that contains a nested shared mapping."""
    return NESTED_ALIAS_FIXTURE.encode("utf-8")


def alias_fanout_yaml() -> bytes:
    """Four key paths sharing a single anchored mapping."""
    return ALIAS_FANOUT_FIXTURE.encode("utf-8")


def nested_alias_fanout_yaml() -> bytes:
    """Outer alias whose three inner keys share one nested mapping."""
    return NESTED_ALIAS_FANOUT_FIXTURE.encode("utf-8")


def nested_merge_derived_yaml() -> bytes:
    """Two merge-key children sharing a nested merged mapping."""
    return NESTED_MERGE_DERIVED_FIXTURE.encode("utf-8")


def merge_inside_alias_yaml() -> bytes:
    """Merge-key mapping that is itself aliased from a sibling key."""
    return MERGE_INSIDE_ALIAS_FIXTURE.encode("utf-8")


def mixed_nested_alias_yaml() -> bytes:
    """Outer + inner aliases alongside an independent key."""
    return MIXED_NESTED_ALIAS_FIXTURE.encode("utf-8")


def mixed_alias_yaml() -> bytes:
    """Alias pair plus an independent key (alias preservation vs translation)."""
    return MIXED_ALIAS_FIXTURE.encode("utf-8")


def shared_alias_yaml() -> bytes:
    """Acyclic alias: the anchored mapping is reachable from two key paths."""
    return SHARED_ALIAS_FIXTURE.encode("utf-8")


def rails_shared_alias_yaml() -> bytes:
    """Acyclic alias shared across locale roots (`en` anchored, `fa` aliased)."""
    return RAILS_SHARED_ALIAS_FIXTURE.encode("utf-8")


def alias_sibling_yaml() -> bytes:
    """Acyclic alias where both paths sit under the same locale root."""
    return ALIAS_SIBLING_FIXTURE.encode("utf-8")


def direct_self_alias_yaml() -> bytes:
    """Direct alias cycle: `en.self` points back at the enclosing `en` mapping."""
    return b'en: &messages\n  greeting: "Hello"\n  self: *messages\n'


def indirect_cycle_alias_yaml() -> bytes:
    """Two-node alias cycle: `a.b.back` refers back to its ancestor `a`."""
    return b'a: &a\n  b: &b\n    back: *a\n    leaf: "Hello"\n'


def sequence_cycle_alias_yaml() -> bytes:
    """Alias cycle through a sequence (`a.items[0]` is `a` itself)."""
    return b'a: &a\n  label: "Hello"\n  items:\n    - *a\n'


def deep_cycle_alias_yaml(depth: int = 40) -> bytes:
    """Deep (but within the depth limit) chain that closes back onto its own root.

    Cycle detection must reject this without relying on Python's recursion limit.
    """
    lines = ["a: &a"]
    for i in range(depth):
        lines.append("  " * (i + 1) + f"k{i}:")
    lines.append("  " * (depth + 1) + "back: *a")
    lines.append("  " * (depth + 1) + 'leaf: "Deep leaf"')
    return ("\n".join(lines) + "\n").encode("utf-8")


def merge_keys_yaml() -> bytes:
    return (
        'base: &base_defaults\n  greeting: "Hello"\n'
        "derived:\n  <<: *base_defaults\n  farewell: \"Goodbye\"\n"
    ).encode("utf-8")


def nested_merge_keys_yaml() -> bytes:
    """Merge key whose merged value is a shared nested mapping (not just a leaf)."""
    return (
        'base: &base_nested\n  nested:\n    x: "One"\n'
        "derived:\n  <<: *base_nested\n  y: \"Two\"\n"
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
