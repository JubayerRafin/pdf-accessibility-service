#!/usr/bin/env bash
# Rebuild the Latin-only Geist fonts in src/app/fonts/ from the `geist` package.
#
# The full variable fonts are about 70 KB each and cover Cyrillic, Vietnamese and weights 100-900.
# The site is in English and uses weights 400-700, so each subset is about 25 KB. That takes
# roughly 90 KB off the requests a browser makes before it can show the first text.
#
# Needs fonttools with brotli, for example:  uv tool run --from 'fonttools[woff]' ...
# or set FONTTOOLS to a fonttools command:     FONTTOOLS="python -m fontTools" scripts/subset-fonts.sh
set -euo pipefail
cd "$(dirname "$0")/.."

FONTTOOLS=${FONTTOOLS:-"uv tool run --from fonttools[woff] fonttools"}
SRC=node_modules/geist/dist/fonts
OUT=src/app/fonts
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

# Google Fonts' "latin" range, plus the check mark and circle used in the page's lists.
UNICODES="U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,\
U+2000-206F,U+20AC,U+2122,U+2190-2199,U+2212,U+2215,U+25CB,U+2713,U+FEFF,U+FFFD"

subset() { # $1 source woff2, $2 output woff2
  $FONTTOOLS subset "$1" --unicodes="$UNICODES" --layout-features='*' --output-file="$TMP/latin.ttf"
  $FONTTOOLS varLib.instancer "$TMP/latin.ttf" wght=400:700 -o "$TMP/latin-400-700.ttf"
  $FONTTOOLS subset "$TMP/latin-400-700.ttf" --unicodes='*' --layout-features='*' --flavor=woff2 \
    --output-file="$2"
  echo "$2: $(wc -c <"$2") bytes"
}

subset "$SRC/geist-sans/Geist-Variable.woff2" "$OUT/Geist-Latin-400-700.woff2"
subset "$SRC/geist-mono/GeistMono-Variable.woff2" "$OUT/GeistMono-Latin-400-700.woff2"
cp node_modules/geist/LICENSE.txt "$OUT/OFL.txt"
