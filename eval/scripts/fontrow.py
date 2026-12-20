"""What the font step did to one file, for the evaluation rows (pdf/embed_fonts.py)."""

from __future__ import annotations

from typing import Any


def font_row(results: dict[str, Any]) -> dict[str, object]:
    """Fonts embedded, left alone (with the reason) and the letter check, from a pipeline run."""
    settings = results.get("settings")
    validate = results.get("validate")
    emb: dict[str, Any] = {}
    if settings is not None:
        emb = settings.data.get("embedded_fonts") or {}
    if validate is not None and validate.data.get("embedded_fonts"):
        emb = validate.data["embedded_fonts"]  # taken out again after a failed check
    integ = (validate.data.get("integrity") or {}) if validate is not None else {}
    check = emb.get("check") or {}
    return {
        "fonts_we_embedded": [f"{d['font']} as {d['embedded_as']}" for d in emb.get("embedded", [])],
        "fonts_left_alone": [{"font": d["font"], "reason": d["reason"]} for d in emb.get("left", [])],
        "fonts_put_back": [{"font": d["font"], "reason": d["reason"]} for d in emb.get("undone", [])],
        "letters_checked": int(check.get("letters", 0)),
        "pages_new_letter_outlines": list(integ.get("pages_with_new_letter_outlines", [])),
        "settings_seconds": round(settings.seconds, 2) if settings is not None else None,
    }
