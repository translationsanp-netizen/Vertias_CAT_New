#!/usr/bin/env bash
# Provision a real Chromium for the Phase 24 browser flow, then run it.
#
# The suite in backend/tests/browser asserts properties that only a browser engine can answer: whether a
# `Set-Cookie` is stored at all, whether it is sent on a cross-origin `fetch`, and how the site relationship
# between the application and the API decides both. `TestClient` has a cookie jar and no browser in it, so it
# cannot answer any of them.
#
# Nothing here is downloaded from a browser CDN: `playwright-core` comes from npm and the Chromium binary comes
# from the `chrome-aws-lambda` npm package (a Brotli-compressed headless build). On a machine that already has a
# browser, skip the provisioning entirely:
#
#   TMU_CAT_TEST_CHROMIUM=/usr/bin/chromium \
#   TMU_CAT_TEST_PLAYWRIGHT_CORE=$(npm root -g) \
#     scripts/verify_sso_browser_flow.sh
#
# The full provisioning path additionally builds NSS/NSPR from source (Chromium needs `libsoftokn3.so` to speak
# HTTPS); that build is only for sandboxes with no system NSS and no distribution mirror.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORK="${TMU_CAT_BROWSER_WORKDIR:-/tmp/tmu-browser}"
PROVISION="${1:-auto}"

if [[ -z "${TMU_CAT_TEST_CHROMIUM:-}" && "$PROVISION" == "provision" ]]; then
  mkdir -p "$WORK"
  echo "── playwright-core ────────────────────────────────────────────────────────"
  if [[ ! -d "$WORK/node_modules/playwright-core" ]]; then
    ( cd "$WORK" && npm install --no-audit --no-fund playwright-core@1.65 )
  fi
  export TMU_CAT_TEST_PLAYWRIGHT_CORE="$WORK/node_modules"

  echo "── Chromium ───────────────────────────────────────────────────────────────"
  if [[ ! -x "$WORK/chromium" ]]; then
    ( cd "$WORK" && npm install --no-audit --no-fund chrome-aws-lambda@10.1.0 )
    node -e '
      const fs = require("fs");
      const zlib = require("zlib");
      const path = process.argv[1];
      const out = process.argv[2];
      fs.writeFileSync(out, zlib.brotliDecompressSync(
        fs.readFileSync(path + "/node_modules/chrome-aws-lambda/bin/chromium.br")));
      fs.chmodSync(out, 0o755);
    ' "$WORK" "$WORK/chromium"
  fi
  export TMU_CAT_TEST_CHROMIUM="$WORK/chromium"

  echo "── NSS / NSPR (Chromium's HTTPS stack) ────────────────────────────────────"
  if [[ ! -f "$WORK/nss/lib/libsoftokn3.so" ]]; then
    bash "$ROOT/scripts/build_chromium_nss.sh" "$WORK/nss"
  fi
  export TMU_CAT_TEST_CHROMIUM_LDPATH="$WORK/nss/lib:$WORK/nspr/lib"
fi

# The real-product suite serves the *built* frontend, so the bundle has to exist and has to be built for the
# rig's API origin. It builds its own into a temporary directory; this only makes sure `vite` is installed.
if [[ ! -d "$ROOT/frontend/node_modules/vite" ]]; then
  echo "── frontend dependencies (needed by the real-product suite) ───────────────"
  ( cd "$ROOT/frontend" && npm ci --no-audit --no-fund )
fi

echo "── Phase 24 browser flow ──────────────────────────────────────────────────"
cd "$ROOT/backend"
exec python -m pytest tests/browser -v -o addopts="" -p no:cacheprovider
