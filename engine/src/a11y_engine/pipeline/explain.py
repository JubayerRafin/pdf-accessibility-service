"""Plain words for every veraPDF rule that still fails after the engine, for the reviewer.

The engine fixes what it can without changing a page or losing the author's content. What it
can't fix goes to the review console with the reason and what a person can do about it, so a
failing rule is never left without an explanation. See
docs/decisions/0018-remaining-verapdf-failures.md.
"""

from __future__ import annotations

import re
from pathlib import Path

import pikepdf

from a11y_engine.verapdf import VeraReport

IDENTIFIER_RULE = "5-1"

# rule -> (why the engine left it, what a person can do)
REASONS: dict[str, tuple[str, str]] = {
    "6.1-1": (
        "the file is PDF 2.0, and PDF/UA-1 (the standard veraPDF checks here) is defined for "
        "PDF 1.x; the engine doesn't lower the version, because PDF 2.0 features could be lost",
        "export the source as PDF 1.7 again, or check the file against PDF/UA-2, the standard "
        "for PDF 2.0",
    ),
    "7.21.4.1-1": (
        "a font the file uses is not embedded, and no free font with the same letter widths "
        "fits it without changing how the page looks (see the font notes)",
        "export the source again with fonts embedded",
    ),
    "7.21.4.1-2": (
        "a font program in the file lacks letters the page draws, and adding them would "
        "change how the page looks",
        "export the source again with complete fonts",
    ),
    "7.21.5-1": (
        "the widths a font program states differ from the file's own, and the engine only "
        "changes fonts where no letter moves",
        "export the source again with complete fonts",
    ),
    "7.21.7-1": (
        "some letters have no Unicode meaning: their fonts name them with private codes (such "
        "as H11005 or g1) that no standard defines, often maths symbols; the engine doesn't "
        "guess which letter a shape is",
        "check what these symbols are on the page; export the source with Unicode font maps, "
        "or give the formula a description",
    ),
    "7.21.7-2": (
        "a font maps some letters to an empty character (U+0000, U+FEFF or U+FFFE), and the "
        "font doesn't say which letter they are",
        "check the text on the page and export the source again",
    ),
    "7.2-33": (
        "the document's language could not be told: there is too little readable text",
        "set the language in the review console's Document step, or in the source file",
    ),
    "7.2-34": (
        "the language of the page text could not be told: there is too little readable text",
        "set the language in the review console's Document step, or in the source file",
    ),
    "7.2-24": (
        "the language of a link or note description could not be told, because the "
        "document's language is unknown",
        "set the document's language",
    ),
    "7.1-3": (
        "some content is neither tagged nor marked as decoration, in a way the engine couldn't "
        "attach to the author's tags safely",
        "check the page in the tag view and tag or mark the content by hand",
    ),
    "7.2-42": (
        "a table's rows don't line up, and the cells' positions on the page don't show where "
        "the missing cells belong",
        "check the table's rows and columns by hand",
    ),
    "7.2-43": (
        "a table's rows don't line up, and the cells' positions on the page don't show where "
        "the missing cells belong",
        "check the table's rows and columns by hand",
    ),
}


def _bad_unicode_fonts(path: Path) -> list[str]:
    """Fonts whose text map sends a letter to U+0000, U+FEFF or U+FFFE."""
    out: set[str] = set()
    bad = re.compile(rb"<[0-9A-Fa-f]+>\s*<(0000|FEFF|FFFE|feff|fffe)>")
    try:
        with pikepdf.open(path) as pdf:
            for page in pdf.pages:
                res = page.obj.get("/Resources")
                fonts = res.get("/Font") if isinstance(res, pikepdf.Dictionary) else None
                for font in fonts.values() if isinstance(fonts, pikepdf.Dictionary) else []:
                    tu = font.get("/ToUnicode") if isinstance(font, pikepdf.Dictionary) else None
                    if isinstance(tu, pikepdf.Stream) and bad.search(tu.read_bytes()):
                        out.add(re.sub(r"^[A-Z]{6}\+", "", str(font.get("/BaseFont", ""))[1:]))
    except Exception:  # an unreadable file: the generic reason stands
        return []
    return sorted(out)


def explain(after: VeraReport | None, path: Path | None = None) -> list[str]:
    """One note per rule that still fails, in plain words."""
    if after is None or not after.failed:
        return []
    notes: list[str] = []
    others = [r for r in after.failed if r.rule_id != IDENTIFIER_RULE]
    for r in others:
        why, todo = REASONS.get(
            r.rule_id,
            (
                f"the author's tags or the file break it in a way the engine has no safe fix "
                f"for ({r.description.rstrip('.')})",
                "check it by hand in a PDF editor",
            ),
        )
        if r.rule_id == "7.21.7-2" and path is not None:
            fonts = _bad_unicode_fonts(path)
            if fonts:
                why += f" (fonts: {', '.join(fonts[:5])})"
        notes.append(
            f"veraPDF still reports rule {r.rule_id} ({r.failed_checks} check(s)): {why}. "
            f"What to do: {todo}."
        )
    if others and IDENTIFIER_RULE in after.failed_ids:
        notes.append(
            "The PDF/UA identifier (rule 5-1) is added only when every other machine check "
            "passes, so it is missing until the rules above are fixed."
        )
    return notes
