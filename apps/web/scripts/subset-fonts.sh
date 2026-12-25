#!/usr/bin/env bash
# Rebuild the Latin-only font in src/app/fonts/ from the @fontsource-variable/schibsted-grotesk package.
#
# The site is in English and uses weights 400-700, so the subset leaves out everything else.
#
# Needs fonttools with brotli, for example:  uv tool run --from 'fonttools[woff]' ...
# or set FONTTOOLS to a fonttools command:     FONTTOOLS="python -m fontTools" scripts/subset-fonts.sh
set -euo pipefail
cd "$(dirname "$0")/.."

FONTTOOLS=${FONTTOOLS:-"uv tool run --from fonttools[woff] fonttools"}
SRC=node_modules/@fontsource-variable/schibsted-grotesk
OUT=src/app/fonts
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

# Google Fonts' "latin" range.
UNICODES="U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,\
U+2000-206F,U+20AC,U+2122,U+2190-2199,U+2212,U+2215,U+25CB,U+2713,U+FEFF,U+FFFD"

subset() { # $1 source woff2, $2 output woff2
  $FONTTOOLS subset "$1" --unicodes="$UNICODES" --layout-features='*' --output-file="$TMP/latin.ttf"
  $FONTTOOLS varLib.instancer "$TMP/latin.ttf" wght=400:700 -o "$TMP/latin-400-700.ttf"
  $FONTTOOLS subset "$TMP/latin-400-700.ttf" --unicodes='*' --layout-features='*' --flavor=woff2 \
    --output-file="$2"
  echo "$2: $(wc -c <"$2") bytes"
}

subset "$SRC/files/schibsted-grotesk-latin-wght-normal.woff2" "$OUT/SchibstedGrotesk-Latin-400-700.woff2"
cp "$SRC/LICENSE" "$OUT/OFL.txt"
