"""PDF accessibility fix engine."""

import sys

__version__ = "0.1.0"

# Pillow's ImageMath can crash the process on a crafted picture (CVE-2026-137940, no fixed release
# yet on 2026-12-26). Nothing here or in the packages the engine uses needs it, so importing it
# fails. Remove this once a fixed Pillow is locked.
sys.modules["PIL.ImageMath"] = None  # type: ignore[assignment]
