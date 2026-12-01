#!/usr/bin/env bash
# Build NSS + NSPR from source, for Chromium builds that ship without them.
#
# A `chrome-aws-lambda` Chromium is linked against NSS for its HTTPS stack. Without `libsoftokn3.so` it starts but
# any HTTPS navigation fails with `nss_error=-5925`, which surfaces as "Target closed" and looks like a Playwright
# bug rather than a missing library. Plain HTTP works without it, so the failure only shows up in exactly the
# tests that need TLS.
#
# Only sources reachable over HTTPS are used. This is a sandbox convenience: a machine with `libnss3` installed
# needs none of it.
set -euo pipefail

PREFIX="${1:-/tmp/tmu-browser/nss}"
BUILD="${TMU_CAT_NSS_BUILDDIR:-/tmp/nss-build}"
mkdir -p "$BUILD" "$PREFIX"
JOBS="${TMU_CAT_NSS_JOBS:-8}"

echo "── NSPR ───────────────────────────────────────────────────────────────────"
if [[ ! -f "$PREFIX/lib/libnspr4.so" ]]; then
  curl -fsSL https://codeload.github.com/mozilla/nspr/tar.gz/refs/tags/NSPR_4_36_RTM -o "$BUILD/nspr.tgz"
  rm -rf "$BUILD"/nspr-* "$BUILD"/nspr.tgz.extracted
  tar -xzf "$BUILD/nspr.tgz" -C "$BUILD"
  # The extracted directory is named after the *tag*, not after the version: GitHub's
  # `/tar.gz/refs/tags/NSPR_4_36_RTM` extracts to `nspr-NSPR_4_36_RTM`. This was hardcoded as `nspr-4.36`, so the
  # NSPR step could never have succeeded — it failed with "No such file or directory" for anyone who ran it.
  # Resolve whatever the tarball actually produced, so a tag rename cannot break it again.
  NSPR_SRC="$(dirname "$(find "$BUILD" -maxdepth 2 -name configure -not -path '*/nss-NSS_*' | head -1)")"
  if [[ -z "$NSPR_SRC" || "$NSPR_SRC" == "." || ! -x "$NSPR_SRC/configure" ]]; then
    echo "ERROR: could not find a configured NSPR tree under $BUILD" >&2
    exit 1
  fi
  ( cd "$NSPR_SRC" \
      && ./configure --enable-64bit --disable-debug --prefix="$PREFIX" >/dev/null \
      && make -j"$JOBS" >/dev/null \
      && make install >/dev/null )
fi

echo "── zlib headers and link name ─────────────────────────────────────────────"
# NSS links `-lz`; a container may have the runtime library but neither the header nor the .so symlink.
if [[ ! -f "$BUILD/zlibinc/zlib.h" ]]; then
  mkdir -p "$BUILD/zlibinc"
  for header in zlib.h zconf.h; do
    cp "$(find / -name "$header" -not -path '*/proc/*' 2>/dev/null | head -1)" "$BUILD/zlibinc/"
  done
fi
# Needs root; a container without it will already have the link, or the NSS link step fails loudly below.
if [[ ! -e /usr/lib/x86_64-linux-gnu/libz.so ]]; then
  sudo -n ln -sf libz.so.1 /usr/lib/x86_64-linux-gnu/libz.so 2>/dev/null || true
fi

echo "── gyp + ninja ────────────────────────────────────────────────────────────"
# NSS's build wants `gyp`; no distribution package is reachable offline, but the PyPI wheel is.
if ! command -v gyp >/dev/null; then
  python -m pip install --quiet --target "$BUILD/pygyp" gyp-next
  python -m pip install --quiet --target "$BUILD/pyninja" ninja
  mkdir -p "$BUILD/bin"
  {
    echo '#!'"$(command -v python3)"
    echo "import sys"
    echo "sys.path.insert(0, \"$BUILD/pygyp\")"
    echo "import gyp"
    echo "sys.exit(gyp.script_main())"
  } > "$BUILD/bin/gyp"
  chmod +x "$BUILD/bin/gyp"
  cp "$BUILD/pyninja/bin/ninja" "$BUILD/bin/ninja"
fi
export PATH="$BUILD/bin:$PATH"

echo "── NSS ────────────────────────────────────────────────────────────────────"
if [[ ! -f "$PREFIX/lib/libnss3.so" ]]; then
  # NSS lives at `mozilla/nss`. This pointed at `nss-dev/nss`, which 404s for every tag, so the NSS build could
  # never have succeeded either — the same "never actually run" class of defect as the NSPR path above.
  curl -fsSL https://codeload.github.com/mozilla/nss/tar.gz/refs/tags/NSS_3_101_RTM -o "$BUILD/nss.tgz"
  rm -rf "$BUILD"/nss-NSS_* "$BUILD"/nss-3*
  tar -xzf "$BUILD/nss.tgz" -C "$BUILD"
  # Same defect as NSPR: the extracted directory is named from the tag (`nss-NSS_3_101_RTM`) and the sources sit at
  # its root, so the hardcoded `nss-3.101/nss` never existed. Resolve what the tarball actually produced.
  # Match on the build script itself rather than a name pattern: the tree is `nss-NSS_3_101_RTM`, and any
  # version-shaped glob would break again on the next tag.
  NSS_SRC="$(dirname "$(find "$BUILD" -maxdepth 2 -name build.sh -not -path '*/nspr-NSPR_*' | head -1)")"
  if [[ -z "$NSS_SRC" || "$NSS_SRC" == "." || ! -x "$NSS_SRC/build.sh" ]]; then
    echo "ERROR: could not find an NSS source tree under $BUILD (looked for any build.sh at depth 2)" >&2
    exit 1
  fi
  ( cd "$NSS_SRC" \
      && PATH="$BUILD/bin:$PATH" \
         CFLAGS="-I$BUILD/zlibinc" CXXFLAGS="-I$BUILD/zlibinc" \
         ./build.sh --opt --disable-tests -t x64 \
           --with-nspr="$PREFIX/include/nspr:$PREFIX/lib" -j"$JOBS" --gcc ) || true
  # `build.sh` reports a non-zero status from its signing/`shlibsign` steps after the libraries are built;
  # the presence of the libraries is the real signal.
  mkdir -p "$PREFIX/lib"
  cp "$NSS_SRC/dist/Release/lib/"*.so "$PREFIX/lib/"
fi

test -f "$PREFIX/lib/libnss3.so" || { echo "NSS build did not produce libnss3.so" >&2; exit 1; }
test -f "$PREFIX/lib/libnspr4.so" || {
  # NSPR was configured with this prefix, so `make install` should have placed these already; this is a
  # belt-and-braces copy for the case where it went to dist/ instead. Resolve the tree rather than guess its name.
  NSPR_DIST="$(find "$BUILD" -maxdepth 1 -type d -name 'nspr-*' | head -1)"
  [[ -n "$NSPR_DIST" ]] && cp "$NSPR_DIST/dist/Release/lib/"*.so "$PREFIX/lib/" 2>/dev/null || true
}
echo "NSS ready in $PREFIX/lib"
