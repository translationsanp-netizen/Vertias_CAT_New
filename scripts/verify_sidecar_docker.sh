#!/usr/bin/env bash
# ==============================================================================
# TMU CAT Platform — Local Docker Compose Sidecar Verification Script (Phase 3)
# ==============================================================================
# Starts `docker-compose.sidecar.yml` in an isolated verification project with
# a disposable scratch bind mount so existing `tmu_cat_local_data` named-volume
# CAT database & artifacts are NEVER modified or deleted, then verifies:
# 0. Static Compose service-name & non-destructive cleanup consistency
# 1. Non-root UID=10001 execution inside `tmu-render-sidecar`
# 2. Zero external network egress from `tmu-render-sidecar` (`render_internal`)
# 3. `tmu-render-sidecar` `/health` LibreOffice + open font readiness via `tmu-cat-api`
# 4. `tmu-cat-api` `/api/v1/health` readiness
#
# Pass `--check-static` to run only the static Compose consistency verification
# without requiring a local Docker daemon.
# ==============================================================================

set -euo pipefail

SCRIPT_PATH="${BASH_SOURCE[0]}"
SCRIPT_DIR="$(cd "$(dirname "${SCRIPT_PATH}")" && pwd)"
COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.sidecar.yml}"
API_SERVICE="tmu-cat-api"
SIDECAR_SERVICE="tmu-render-sidecar"
VERIFY_PROJECT_NAME="${VERIFY_PROJECT_NAME:-tmu-sidecar-verify}"
TMU_CAT_API_HOST_PORT="${TMU_CAT_API_HOST_PORT:-8000}"
export TMU_CAT_API_HOST_PORT

run_static_consistency_check() {
  python3 - "${COMPOSE_FILE}" "${SCRIPT_PATH}" "${API_SERVICE}" "${SIDECAR_SERVICE}" <<'PY'
import pathlib
import re
import shlex
import sys

compose_path = pathlib.Path(sys.argv[1])
script_path = pathlib.Path(sys.argv[2])
expected_api = sys.argv[3]
expected_sidecar = sys.argv[4]

if not compose_path.is_file():
    raise SystemExit(f"FAIL: Compose file not found: {compose_path}")

compose_text = compose_path.read_text(encoding="utf-8")
raw_script_text = script_path.read_text(encoding="utf-8")

# Strip embedded `<<'PY' ... PY` block so static checks inspect shell commands only
shell_lines: list[str] = []
in_py_heredoc = False
for ln in raw_script_text.splitlines():
    if "<<'PY'" in ln:
        in_py_heredoc = True
        continue
    if in_py_heredoc:
        if ln.strip() == "PY":
            in_py_heredoc = False
        continue
    if ln.strip() and not ln.strip().startswith("#"):
        shell_lines.append(ln)
shell_text = "\n".join(shell_lines)

# Extract top-level service names under `services:` without requiring third-party PyYAML
services: set[str] = set()
in_services = False
for raw_line in compose_text.splitlines():
    stripped = raw_line.strip()
    if not stripped or stripped.startswith("#"):
        continue
    indent = len(raw_line) - len(raw_line.lstrip(" "))
    if indent == 0:
        in_services = stripped == "services:"
        continue
    if in_services and indent == 2 and stripped.endswith(":"):
        services.add(stripped[:-1].strip())

for required in (expected_api, expected_sidecar):
    if required not in services:
        raise SystemExit(
            f"FAIL: Service '{required}' is not defined in {compose_path} (found: {sorted(services)})"
        )

# Resolve shell variable references for API_SERVICE / SIDECAR_SERVICE
resolved_shell = (
    shell_text.replace("${API_SERVICE}", expected_api)
    .replace("$API_SERVICE", expected_api)
    .replace("${SIDECAR_SERVICE}", expected_sidecar)
    .replace("$SIDECAR_SERVICE", expected_sidecar)
)

# Parse every `docker compose` invocation across shell lines (joining backslash continuations)
logical_lines: list[str] = []
buf = ""
for ln in resolved_shell.splitlines():
    s = ln.rstrip()
    if s.endswith("\\"):
        buf += s[:-1] + " "
    else:
        logical_lines.append(buf + s)
        buf = ""
if buf:
    logical_lines.append(buf)

referenced_services: list[str] = []
compose_cmd_count = 0
for line in logical_lines:
    for m in re.finditer(r"docker\s+compose\b([^\n;|)`]*)", line):
        compose_cmd_count += 1
        tokens = [
            next(g for g in groups if g)
            for groups in re.findall(r'"([^"\n]+)"|\'([^\'\n]+)\'|([^\s"\']+)', m.group(1))
        ]
        # Advance past top-level `docker compose` options (`-f <file>`, `-p <proj>`, `--profile <p>`, etc.)
        idx = 0
        while idx < len(tokens):
            tok = tokens[idx]
            if tok in {"-f", "--file", "-p", "--project-name", "--profile", "--env-file", "--project-directory"}:
                idx += 2
            elif tok.startswith("-"):
                idx += 1
            else:
                break
        if idx >= len(tokens):
            continue
        subcmd = tokens[idx]
        rest = tokens[idx + 1 :]
        if subcmd in {"exec", "run"}:
            j = 0
            while j < len(rest):
                opt = rest[j]
                if opt in {"-u", "--user", "-w", "--workdir", "-e", "--env", "--index"}:
                    j += 2
                elif opt.startswith("-"):
                    j += 1
                else:
                    referenced_services.append(opt)
                    break
        elif subcmd in {"up", "logs", "ps", "restart", "stop", "start", "rm"}:
            j = 0
            while j < len(rest):
                opt = rest[j]
                if opt in {"--scale", "--timeout", "-t", "--tail", "--since", "--until"}:
                    j += 2
                elif opt == "--" or opt.startswith(">") or opt.startswith("<") or opt.startswith("2>"):
                    break
                elif opt.startswith("-"):
                    j += 1
                else:
                    referenced_services.append(opt)
                    j += 1
        elif subcmd == "down":
            for opt in rest:
                if opt in {"-v", "--volumes"}:
                    raise SystemExit(
                        f"FAIL: Destructive `docker compose down {opt}` detected!"
                    )

if compose_cmd_count == 0 or not referenced_services:
    raise SystemExit("FAIL: Expected `docker compose` service commands were not found.")

unknown = sorted(set(referenced_services) - services)
if unknown:
    raise SystemExit(
        f"FAIL: Script references undefined Compose service(s) {unknown}; valid services: {sorted(services)}"
    )

# Verify internal URL hostname matches defined sidecar service
internal_urls = re.findall(r"http://([A-Za-z0-9_.-]+):8090/health", resolved_shell)
if not internal_urls or set(internal_urls) != {expected_sidecar}:
    raise SystemExit(
        f"FAIL: Expected internal health URL targeting '{expected_sidecar}', found: {internal_urls}"
    )

if re.search(r"\bdocker\s+volume\s+rm\b", resolved_shell):
    raise SystemExit("FAIL: Destructive `docker volume rm` detected in script!")
PY
}

run_static_consistency_check
if [ "${1:-}" = "--check-static" ]; then
  echo "OK: Static Compose service-name and non-destructive cleanup checks passed."
  exit 0
fi

if ! command -v docker >/dev/null 2>&1; then
  echo "ERROR: 'docker' CLI is not installed on this host." >&2
  echo "Run this script on a workstation or VM with Docker Engine + Compose v2 (>= 2 GiB free RAM)." >&2
  exit 2
fi

if [ -z "${TMU_RENDER_SHARED_SECRET:-}" ]; then
  if [ -n "${TMU_RENDER_SHARED_TOKEN:-}" ]; then
    TMU_RENDER_SHARED_SECRET="${TMU_RENDER_SHARED_TOKEN}"
  else
    TMU_RENDER_SHARED_SECRET="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
  fi
fi
export TMU_RENDER_SHARED_SECRET
export TMU_RENDER_SHARED_TOKEN="${TMU_RENDER_SHARED_SECRET}"

VERIFY_DATA_DIR=""
if [ "${KEEP_RUNNING:-0}" = "1" ] && [ "${USE_PERSISTENT_VOLUME:-0}" = "1" ]; then
  echo "==> Using persistent volume (${TMU_CAT_DATA_MOUNT:-tmu_cat_local_data}) with KEEP_RUNNING=1..."
else
  VERIFY_DATA_DIR="$(mktemp -d "${TMPDIR:-/tmp}/tmu-cat-sidecar-verify.XXXXXX")"
  chmod 0777 "${VERIFY_DATA_DIR}"
  export TMU_CAT_DATA_MOUNT="${VERIFY_DATA_DIR}"
fi

cleanup() {
  local exit_rc=$?
  if [ "${exit_rc}" -ne 0 ] && [ "${SKIP_RENDER_E2E:-0}" != "1" ]; then
    echo "==> Verification failed (rc=${exit_rc}); dumping recent container logs before cleanup..." >&2
    docker compose -p "${VERIFY_PROJECT_NAME}" -f "${COMPOSE_FILE}" logs --no-color --tail=80 "${SIDECAR_SERVICE}" "${API_SERVICE}" >&2 || true
  fi
  if [ "${KEEP_RUNNING:-0}" != "1" ]; then
    if [ -n "${VERIFY_DATA_DIR:-}" ] && [ -d "${VERIFY_DATA_DIR}" ]; then
      case "${VERIFY_DATA_DIR}" in
        */tmu-cat-sidecar-verify.*)
          # Clear container-created files inside the isolated bind mount before `down`
          # so non-root host users can `rm -rf "${VERIFY_DATA_DIR}"` without `sudo`.
          docker compose -p "${VERIFY_PROJECT_NAME}" -f "${COMPOSE_FILE}" exec -T "${API_SERVICE}" \
            python3 -c "import pathlib, shutil; p=pathlib.Path('/var/data'); [shutil.rmtree(x, ignore_errors=True) if x.is_dir() else x.unlink(missing_ok=True) for x in p.iterdir()]" \
            >/dev/null 2>&1 || true
          ;;
      esac
    fi
    echo "==> Stopping isolated verification containers (named volumes preserved)..."
    docker compose -p "${VERIFY_PROJECT_NAME}" -f "${COMPOSE_FILE}" down --remove-orphans
    if [ -n "${VERIFY_DATA_DIR:-}" ] && [ -d "${VERIFY_DATA_DIR}" ]; then
      case "${VERIFY_DATA_DIR}" in
        */tmu-cat-sidecar-verify.*)
          rm -rf "${VERIFY_DATA_DIR}"
          ;;
      esac
    fi
  else
    echo "==> KEEP_RUNNING=1 set; leaving '${VERIFY_PROJECT_NAME}' containers running."
    if [ -n "${VERIFY_DATA_DIR:-}" ]; then
      echo "    Scratch data directory retained at: ${VERIFY_DATA_DIR}"
    fi
  fi
}
trap cleanup EXIT

echo "==> [1/6] Building and starting ${API_SERVICE} + ${SIDECAR_SERVICE} (project: ${VERIFY_PROJECT_NAME})..."
docker compose -p "${VERIFY_PROJECT_NAME}" -f "${COMPOSE_FILE}" up -d --build

echo "==> [2/6] Verifying non-root UID=10001 and read-only /app inside ${SIDECAR_SERVICE}..."
SIDECAR_UID="$(docker compose -p "${VERIFY_PROJECT_NAME}" -f "${COMPOSE_FILE}" exec -T "${SIDECAR_SERVICE}" id -u | tr -d '\r\n')"
if [ "${SIDECAR_UID}" != "10001" ]; then
  echo "FAIL: Expected ${SIDECAR_SERVICE} UID 10001, got ${SIDECAR_UID}" >&2
  exit 1
fi
if docker compose -p "${VERIFY_PROJECT_NAME}" -f "${COMPOSE_FILE}" exec -T "${SIDECAR_SERVICE}" python3 -c \
  "open('/app/ro_write_probe', 'w').write('x')" >/dev/null 2>&1; then
  echo "FAIL: /app inside ${SIDECAR_SERVICE} was unexpectedly writable!" >&2
  exit 1
fi
echo "    OK: UID=10001 and read-only /app verified."

echo "==> [3/6] Verifying zero external network egress from ${SIDECAR_SERVICE} (render_internal)..."
if docker compose -p "${VERIFY_PROJECT_NAME}" -f "${COMPOSE_FILE}" exec -T "${SIDECAR_SERVICE}" python3 -c \
  "import urllib.request; urllib.request.urlopen('https://example.com', timeout=3)" >/dev/null 2>&1; then
  echo "FAIL: ${SIDECAR_SERVICE} unexpectedly succeeded in reaching external internet!" >&2
  exit 1
fi
echo "    OK: External network egress blocked."

echo "==> [4/6] Probing ${SIDECAR_SERVICE} /health via internal network from ${API_SERVICE}..."
docker compose -p "${VERIFY_PROJECT_NAME}" -f "${COMPOSE_FILE}" exec -T "${API_SERVICE}" python3 -c "
import json, time, urllib.request
last_err = None
for _ in range(30):
    try:
        with urllib.request.urlopen('http://tmu-render-sidecar:8090/health', timeout=5) as r:
            data = json.loads(r.read().decode())
            assert r.status == 200 and data['ready'] is True, data
            print('    Sidecar healthy:', data['environment']['libreoffice_version'], 'fonts:', data['fonts'])
            last_err = None
            break
    except Exception as exc:
        last_err = exc
        time.sleep(1)
if last_err is not None:
    raise SystemExit(f'Sidecar health check failed: {last_err}')
"

echo "==> [5/6] Probing ${API_SERVICE} /api/v1/health on localhost:${TMU_CAT_API_HOST_PORT}..."
python3 -c "
import json, time, urllib.request
last_err = None
for _ in range(45):
    try:
        with urllib.request.urlopen('http://127.0.0.1:${TMU_CAT_API_HOST_PORT}/api/v1/health', timeout=5) as r:
            data = json.loads(r.read().decode())
            assert r.status == 200 and data['status'] == 'healthy', data
            print('    CAT API healthy:', data['app_name'], data['version'])
            last_err = None
            break
    except Exception as exc:
        last_err = exc
        time.sleep(1)
if last_err is not None:
    raise SystemExit(f'CAT API health check failed: {last_err}')
"

if [ "${SKIP_RENDER_E2E:-0}" != "1" ]; then
  echo "==> [6/6] Executing synthetic DOCX (Dari/Pashto RTL), XLSX, and PPTX live LibreOffice renders + PDF/PNG/SHA-256/font verification..."
  TMU_VERIFY_API_ORIGIN="http://127.0.0.1:${TMU_CAT_API_HOST_PORT}" \
    python3 "${SCRIPT_DIR}/verify_sidecar_live_renders.py" \
    | docker compose -p "${VERIFY_PROJECT_NAME}" -f "${COMPOSE_FILE}" exec -T "${SIDECAR_SERVICE}" python3 -c \
      "$(cat "${SCRIPT_DIR}/verify_sidecar_inspect_outputs.py")"
fi

echo "==> ALL DOCKER SIDECAR VERIFICATION CHECKS PASSED."
