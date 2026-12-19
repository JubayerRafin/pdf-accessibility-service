#!/usr/bin/env bash
# Download the CC0 PDF-Accessibility-Benchmark (Kumar, Padath and Wang, ASSETS 2025) at a pinned commit.
set -euo pipefail
COMMIT="9f176e0806a17ad90e6a9a9a801f4314a13f35f8"
DEST="$(cd "$(dirname "$0")/.." && pwd)/datasets/pdf-accessibility-benchmark"
if [ -d "$DEST/.git" ]; then
  echo "already present: $DEST"; exit 0
fi
mkdir -p "$DEST"
git -C "$DEST" init -q
git -C "$DEST" remote add origin https://github.com/Anukriti12/PDF-Accessibility-Benchmark.git
git -C "$DEST" fetch -q --depth 1 origin "$COMMIT"
git -C "$DEST" checkout -q FETCH_HEAD
echo "benchmark at $COMMIT in $DEST"
