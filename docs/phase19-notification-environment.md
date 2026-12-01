# Environment variable reference — notification delivery (Phase 19)

All variables are optional. Left unset, the platform behaves exactly as it did in Phase 18: in-app
notifications work, email stays queued and is never reported as sent.

Secrets (`TMU_CAT_EMAIL_SMTP_PASSWORD`) must come from the environment only. They are never stored in
the database, never returned by an API and never written to a log.

---

## 1. Transport selection

| Variable | Default | Meaning |
| --- | --- | --- |
| `TMU_CAT_EMAIL_BACKEND` | `auto` | `auto` = `disabled` in a hardened environment, `dev_log` otherwise. Also accepts `disabled`, `dev_log`, `memory_test`, `smtp`. An unknown value fails startup. |

Notes:

* `dev_log` and `memory_test` are **refused in a hardened environment** (production/staging): they
  silently resolve to `disabled` so a development sink can never masquerade as a mail provider.
* `memory_test` exists for the automated suites; do not set it on a deployed service.
* `auto` deliberately does not mean "try SMTP": an unconfigured system must fail closed and leave rows
  queued, not report failures it cannot distinguish from success.

## 2. SMTP configuration (only read when `TMU_CAT_EMAIL_BACKEND=smtp`)

| Variable | Default | Validation |
| --- | --- | --- |
| `TMU_CAT_EMAIL_SMTP_HOST` | `""` | Required for the transport to be available |
| `TMU_CAT_EMAIL_SMTP_PORT` | `587` | `1..65535` |
| `TMU_CAT_EMAIL_SMTP_USERNAME` | `""` | Optional (logged in only when both user and password are set) |
| `TMU_CAT_EMAIL_SMTP_PASSWORD` | `""` | **Secret.** Environment only |
| `TMU_CAT_EMAIL_SMTP_FROM_ADDRESS` | `""` | Required for the transport to be available |
| `TMU_CAT_EMAIL_SMTP_FROM_NAME` | `TMU VeritasCAT` | Display name |
| `TMU_CAT_EMAIL_SMTP_USE_TLS` | `false` | Implicit TLS, usually port 465 |
| `TMU_CAT_EMAIL_SMTP_USE_STARTTLS` | `true` | Explicit STARTTLS, usually port 587 |
| `TMU_CAT_EMAIL_SMTP_TIMEOUT_SECONDS` | `10` | `1..120`; bounds connection **and** operation time |

`USE_TLS` and `USE_STARTTLS` are mutually exclusive; setting both fails startup rather than guessing.
Certificates are always validated against the platform trust store — there is no setting to disable it.

## 3. Public link base

| Variable | Default | Meaning |
| --- | --- | --- |
| `TMU_CAT_PUBLIC_APP_BASE_URL` | `""` | Absolute public origin (e.g. `https://cat.example.org`) used to build the authenticated deep link and the preferences link inside an email. Phase 24: when a split deployment sets `TMU_CAT_PUBLIC_FRONTEND_ORIGIN`, that value is used instead, because a link in an email is opened in a browser and must point at the application |

Must be an absolute `http`/`https` URL. When unset, **email delivery is treated as not configured**: a
message with a dead or relative link is not sent, and the row stays queued. This is why enabling SMTP
without this variable yields `deferred`, not `failed`.

## 4. Delivery worker behaviour

| Variable | Default | Validation |
| --- | --- | --- |
| `TMU_CAT_NOTIFICATION_DELIVERY_BATCH_SIZE` | `100` | `1..1000` — rows claimed per pass |
| `TMU_CAT_NOTIFICATION_DELIVERY_MAX_ATTEMPTS` | `5` | `1..20` — attempt budget per delivery when the row says "deployment policy" (`max_attempts = 0`) |
| `TMU_CAT_NOTIFICATION_DELIVERY_LEASE_SECONDS` | `120` | `10..86400` — how long a claim is valid before another runner may recover it. The **effective** lease is `max(this, 2 × TMU_CAT_EMAIL_SMTP_TIMEOUT_SECONDS + margin)`, so it always outlives a bounded SMTP operation. Reported nowhere as a raw guess: the worker uses the resolved value |
| `TMU_CAT_NOTIFICATION_DELIVERY_LEASE_MARGIN_SECONDS` | `60` | `0..3600` — slack added to twice the SMTP timeout when computing the effective lease |
| `TMU_CAT_NOTIFICATION_DELIVERY_RETRY_BASE_SECONDS` | `60` | `1..86400` — first retry delay |
| `TMU_CAT_NOTIFICATION_DELIVERY_RETRY_MAX_SECONDS` | `3600` | `>= base`, `<= 604800` — cap for exponential backoff |
| `TMU_CAT_NOTIFICATION_DELIVERY_JITTER_RATIO` | `0.25` | `0.0..1.0` — deterministic spread around the nominal delay |
| `TMU_CAT_NOTIFICATION_DIGEST_WINDOW_SECONDS` | `86400` | `900..604800` — default digest window for a user who has not chosen one |
| `TMU_CAT_OPERATIONAL_CYCLE_LOCK_SECONDS` | `900` | `60..86400` — operational-cycle lock TTL |

Per-user digest windows are stored with the user's preferences (bounded `900..604800`); the environment
value is the default for accounts that never opened the preferences screen.

Why the lease floor exists: the worker renews its claim with an owner-scoped compare-and-set immediately
before each send, so an expired claim means "send nothing". A lease that could expire *during* a
successful SMTP exchange would let a second runner claim a row that is already in flight, which is why
`effective_delivery_lease_seconds()` refuses to go below `2 × SMTP timeout + margin`. Lowering
`TMU_CAT_EMAIL_SMTP_TIMEOUT_SECONDS` is the supported way to shorten leases.

## 5. Interaction with the hardened-environment check

`is_hardened_environment()` is driven by the existing variables (`TMU_CAT_ENVIRONMENT`,
`TMU_CAT_REQUIRE_AUTHENTICATED_SESSION`, origins, secrets). In a hardened environment:

* `auto` resolves to `disabled`;
* `dev_log` and `memory_test` are refused;
* the health endpoint reports `email.configured: false` until real SMTP is configured.

## 6. Example: a staging service with a real provider

```yaml
env:
  TMU_CAT_ENVIRONMENT: staging
  TMU_CAT_EMAIL_BACKEND: smtp
  TMU_CAT_EMAIL_SMTP_HOST: smtp.provider.example
  TMU_CAT_EMAIL_SMTP_PORT: "587"
  TMU_CAT_EMAIL_SMTP_USE_STARTTLS: "true"
  TMU_CAT_EMAIL_SMTP_USERNAME: tmu-cat-notifications
  TMU_CAT_EMAIL_SMTP_PASSWORD: <from the secret store, never committed>
  TMU_CAT_EMAIL_SMTP_FROM_ADDRESS: no-reply@example.org
  TMU_CAT_PUBLIC_APP_BASE_URL: https://cat.example.org
  TMU_CAT_NOTIFICATION_DELIVERY_BATCH_SIZE: "100"
```

Nothing in this repository sets these values, and no credential is committed. Until an authorised
operator does it, email is **configuration-dependent**, not operational.
