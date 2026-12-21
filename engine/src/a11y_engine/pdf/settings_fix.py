"""Document settings fixes: title, language, DisplayDocTitle, MarkInfo and tab order.

These fixes are deterministic. They never add tags and never claim the file is tagged
when it is not: /MarkInfo /Marked is only set when a structure tree already exists.
Every change is recorded so the reviewer can see what was done and from what source.
"""

from __future__ import annotations

import re
import warnings
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import pikepdf

from a11y_engine.pdf.language import guess_between, guess_language
from a11y_engine.pdf.text import extract_text
from a11y_engine.pdf.xmp import tidy_xmp

_FILE_LIKE = re.compile(r"\.(pdf|docx?|pptx?|xlsx?|indd|tmp)$", re.I)
_CODE_LIKE = re.compile(r"^[\w.-]+$")
# Titles that office programs and printer drivers write by themselves: "Microsoft Word -
# Ord 6 _6-4_ Sewer Service Rate 2012", "Document1", "Untitled". A screen reader announces
# them first, so they are treated like a file name and replaced by the first line of text.
_APP_TITLE = re.compile(
    r"^(microsoft (word|powerpoint|excel)\s*-\s*|untitled\b|document\d*$|slide \d+$)", re.I
)


@dataclass
class Change:
    rule: str
    before: str
    after: str
    # existing | xmp | info | first_line | file_name | detected | ocr_languages | set | reviewer
    source: str
    needs_review: bool = False


@dataclass
class SettingsReport:
    changes: list[Change] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {"changes": [asdict(c) for c in self.changes], "skipped": self.skipped}


def looks_like_file_name(title: str) -> bool:
    t = title.strip()
    if _APP_TITLE.match(t):
        return True
    return bool(_FILE_LIKE.search(t)) or (bool(_CODE_LIKE.match(t)) and bool(re.search(r"[_.]", t)))


def title_from_text(pages: list[str]) -> str | None:
    """First line of page 1 that reads like a title: 3-120 chars, mostly letters."""
    for page in pages[:1]:
        for raw in page.splitlines():
            line = " ".join(raw.split())
            if not 3 <= len(line) <= 120:
                continue
            letters = sum(c.isalpha() for c in line)
            if letters / len(line) < 0.6 or line.lower().startswith(("page ", "http")):
                continue
            return line
    return None


def title_from_file_name(name: str) -> str:
    stem = Path(name).stem
    stem = re.sub(r"[_\-.]+", " ", stem)
    stem = re.sub(r"\b(final|v\d+|copy|draft)\b", "", stem, flags=re.I)
    return " ".join(stem.split()).strip().capitalize() or "Untitled document"


def _xmp_title(pdf: pikepdf.Pdf) -> str:
    """The XMP dc:title, read without changing the file. Opening the metadata creates an XMP
    stream when there is none, and with update_docinfo on, closing it copies an empty XMP
    title over the Info title; so a file with no XMP stream is not opened."""
    if "/Metadata" not in pdf.Root:
        return ""
    with pdf.open_metadata(set_pikepdf_as_editor=False, update_docinfo=False) as meta:
        return str(meta.get("dc:title", "") or "").strip()


def _current_title(pdf: pikepdf.Pdf) -> tuple[str, str]:
    xmp = _xmp_title(pdf)
    if xmp:
        return xmp, "xmp"
    info = str(pdf.docinfo.get("/Title", "") or "").strip() if pdf.docinfo else ""
    return info, "info" if info else ""


def _name_layer_configs(root: pikepdf.Dictionary) -> list[str]:
    """Give a /Name to the default and every alternate optional content configuration that
    lacks one. Returns the names written."""
    ocp = root.get("/OCProperties")
    if not isinstance(ocp, pikepdf.Dictionary):
        return []
    configs: list[tuple[pikepdf.Dictionary, str]] = []
    default = ocp.get("/D")
    if isinstance(default, pikepdf.Dictionary):
        configs.append((default, "Default layers"))
    alts = ocp.get("/Configs")
    if isinstance(alts, pikepdf.Array):
        for i, c in enumerate(alts):
            if isinstance(c, pikepdf.Dictionary):
                configs.append((c, f"Layer set {i + 1}"))
    written = []
    for config, name in configs:
        if not str(config.get("/Name", "")).strip():
            config.Name = pikepdf.String(name)
            written.append(name)
    return written


def apply_settings_fixes(
    src: Path,
    dst: Path,
    original_name: str,
    title: str = "",
    lang: str = "",
    choose_from: tuple[str, ...] = (),
) -> SettingsReport:
    """Fix document settings. `title` and `lang`, when given, come from the reviewer.

    `choose_from` lists the languages the text can only be in (the OCR languages of a
    scan); when the text is too short to guess, the language is picked from those.
    """
    report = SettingsReport()
    title_arg, lang_arg = title, lang
    # pikepdf warns when an Info field (for example CreationDate) can't be mirrored into XMP.
    warnings.filterwarnings("ignore", message="The metadata field", category=UserWarning)
    text_pages = extract_text(src, max_pages=3)
    with pikepdf.open(src) as pdf:
        root = pdf.Root

        # 1. Title (Info dictionary and XMP dc:title must both hold it for PDF/UA)
        title, where = _current_title(pdf)
        if title_override := title_arg.strip():
            new_title, source, review = title_override, "reviewer", False
        elif title and not looks_like_file_name(title):
            new_title, source, review = title, where, False
        else:
            derived = title_from_text(text_pages)
            if derived:
                new_title, source, review = derived, "first_line", True
            else:
                new_title, source, review = title_from_file_name(original_name), "file_name", True

        # 2. Language
        lang = str(root.get("/Lang", "")).strip()
        if lang_arg.strip() and lang_arg.strip() != lang:
            root.Lang = pikepdf.String(lang_arg.strip())
            report.changes.append(Change("lang", lang, lang_arg.strip(), "reviewer"))
        elif lang:
            pass
        else:
            text = "\n".join(text_pages)
            guess = guess_language(text)
            if guess is None and choose_from:
                guess = guess_between(text, list(choose_from))
            if guess is None:
                report.skipped.append(
                    {"rule": "lang", "reason": "Not enough readable text to tell the language."}
                )
            else:
                root.Lang = pikepdf.String(guess.code)
                report.changes.append(
                    Change(
                        "lang",
                        "",
                        guess.code,
                        "detected" if guess.method != "form words" else "ocr_languages",
                        needs_review=guess.confidence < 0.5,
                    )
                )

        # Written after the language: an XMP title is a language alternative, and with no
        # document language its language can't be determined (PDF/UA rule 7.2-33). So when
        # the language is unknown and the file has no XMP title yet, only the Info title is
        # written; the reviewer sets the language, and then both are written.
        # Creating an XMP stream with no title would also expose rule 7.1-9, so nothing is
        # opened then.
        known_lang = bool(str(root.get("/Lang", "")).strip())
        info_title = str(pdf.docinfo.get("/Title", "")) if "/Title" in pdf.docinfo else ""
        xmp_title = _xmp_title(pdf)
        xmp_changed = xmp_title != new_title and (known_lang or bool(xmp_title))
        if xmp_changed:
            tidy_xmp(pdf)
            with pdf.open_metadata(set_pikepdf_as_editor=False) as meta:
                meta["dc:title"] = new_title
        if info_title != new_title:
            pdf.docinfo["/Title"] = new_title
        if title != new_title or xmp_changed or info_title != new_title:
            report.changes.append(Change("title", title, new_title, source, review))

        # 3. Show the title, not the file name
        vp = root.get("/ViewerPreferences")
        if vp is None:
            root.ViewerPreferences = pikepdf.Dictionary()
            vp = root.ViewerPreferences
        if not bool(vp.get("/DisplayDocTitle", False)):
            vp.DisplayDocTitle = True
            report.changes.append(Change("display_doc_title", "false", "true", "set"))

        # 4. MarkInfo: only when real tags exist
        if "/StructTreeRoot" in root:
            mark = root.get("/MarkInfo")
            if mark is None or not bool(mark.get("/Marked", False)):
                if mark is None:
                    root.MarkInfo = pikepdf.Dictionary()
                root.MarkInfo.Marked = True
                report.changes.append(Change("mark_info", "false", "true", "set"))
        else:
            report.skipped.append(
                {"rule": "mark_info", "reason": "No tags yet, so the file is not marked as tagged."}
            )

        # 5. Tab order follows structure on pages with annotations
        fixed_pages = 0
        for page in pdf.pages:
            annots = page.obj.get("/Annots")
            if annots is None or len(annots) == 0:
                continue
            if page.obj.get("/Tabs") != pikepdf.Name.S:
                page.obj.Tabs = pikepdf.Name.S
                fixed_pages += 1
        if fixed_pages:
            report.changes.append(Change("tab_order", "", f"S on {fixed_pages} page(s)", "set"))

        # 6. Every optional content configuration (layers) needs a name (7.10-1). Only the
        # label a viewer shows in its layer list changes; which layers show stays the same.
        named = _name_layer_configs(root) if isinstance(root, pikepdf.Dictionary) else []
        if named:
            report.changes.append(Change("layer_config_names", "", ", ".join(named), "set"))

        pdf.save(dst, preserve_pdfa=True)
    return report
