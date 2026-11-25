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
  rm -rf "$BUILD/nspr-4.36"
  tar -xzf "$BUILD/nspr.tgz" -C "$BUILD"
  ( cd "$BUILD/nspr-4.36/nspr" \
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
  curl -fsSL https://codeload.github.com/nss-dev/nss/tar.gz/refs/tags/NSS_3_101_RTM -o "$BUILD/nss.tgz"
  rm -rf "$BUILD/nss-3.101"
  tar -xzf "$BUILD/nss.tgz" -C "$BUILD"
  ( cd "$BUILD/nss-3.101/nss" \
      && PATH="$BUILD/bin:$PATH" \
         CFLAGS="-I$BUILD/zlibinc" CXXFLAGS="-I$BUILD/zlibinc" \
         ./build.sh --opt --disable-tests -t x64 \
           --with-nspr="$PREFIX/include/nspr:$PREFIX/lib" -j"$JOBS" --gcc ) || true
  # `build.sh` reports a non-zero status from its signing/`shlibsign` steps after the libraries are built;
  # the presence of the libraries is the real signal.
  mkdir -p "$PREFIX/lib"
  cp "$BUILD/nss-3.101/dist/Release/lib/"*.so "$PREFIX/lib/"
fi

test -f "$PREFIX/lib/libnss3.so" || { echo "NSS build did not produce libnss3.so" >&2; exit 1; }
test -f "$PREFIX/lib/libnspr4.so" || cp "$BUILD/nspr-4.36/dist/Release/lib/"*.so "$PREFIX/lib/" 2>/dev/null || true
echo "NSS ready in $PREFIX/lib"
