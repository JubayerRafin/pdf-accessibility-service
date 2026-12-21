"""Reviewer edits to a Word file: title, language, picture descriptions, header rows, and
confirmations of findings. Edits go into the fixed .docx; the tagged PDF is then made again
from it, so the Word file and the PDF always say the same."""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field

from a11y_engine.word.check import Finding, check, needs_alt
from a11y_engine.word.fix import (
    mark_header_row,
    pictures_of,
    set_decorative,
    set_language,
    set_title,
    tables_of,
)
from a11y_engine.word.model import read_doc
from a11y_engine.word.package import NS, WordPackage

_LANG = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$")


class WordEditError(ValueError):
    pass


class PictureEdit(BaseModel):
    index: int = Field(ge=1, le=10000)
    alt: str | None = Field(default=None, max_length=1000)
    decorative: bool | None = None


class TableEdit(BaseModel):
    index: int = Field(ge=1, le=10000)
    header: bool


class WordEdits(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    language: str | None = Field(default=None, max_length=35)
    pictures: list[PictureEdit] = Field(default_factory=list, max_length=2000)
    tables: list[TableEdit] = Field(default_factory=list, max_length=2000)
    confirm: list[str] = Field(default_factory=list, max_length=2000)

    def changes_file(self) -> bool:
        return bool(
            self.title is not None or self.language is not None or self.pictures or self.tables
        )


def _done(findings: list[Finding], rule: tuple[str, ...], where: str | None, fix: str) -> None:
    for f in findings:
        if f.rule in rule and (where is None or f.where == where):
            f.fixed, f.needs_review, f.fix = True, False, fix


def apply_word_edits(pkg: WordPackage, data: dict[str, Any], edits: WordEdits) -> dict[str, Any]:
    """Apply the edits to `pkg` (in place) and return the stored report brought up to date."""
    findings = [Finding.from_dict(d) for d in data.get("before", [])]
    ids = {f.id for f in findings}
    unknown = [i for i in edits.confirm if i not in ids]
    if unknown:
        raise WordEditError(f"No such Word finding: {unknown[0]}")
    doc = read_doc(pkg)
    if edits.title is not None:
        title = " ".join(edits.title.split())
        if not title:
            raise WordEditError("The title can't be empty")
        set_title(pkg, title)
        data["title"], data["title_source"] = title, "the reviewer"
        _done(findings, ("no_title",), None, f"Title set to “{title}” by the reviewer.")
    if edits.language is not None:
        if not _LANG.match(edits.language):
            raise WordEditError("The language must be a code such as en, es or en-US")
        if not set_language(doc, edits.language):
            raise WordEditError("This Word file has no styles part to hold a language")
        data["language"], data["language_source"] = edits.language, "the reviewer"
        _done(
            findings, ("no_language",), None, f"Language set to “{edits.language}” by the reviewer."
        )
    for pe in edits.pictures:
        if pe.index > len(doc.drawings):
            raise WordEditError(f"No picture {pe.index} in this file")
        d = doc.drawings[pe.index - 1]
        if not needs_alt(d.kind):
            raise WordEditError(
                f"Object {pe.index} is a text box or group; it needs no description"
            )
        if d.kind == "vml-picture":
            if pe.decorative:
                raise WordEditError(f"Picture {pe.index} is an older kind that can't be decorative")
            d.el.set("alt", " ".join((pe.alt or "").split()))
        else:
            docpr = d.el.find("wp:docPr", NS)
            if docpr is None:
                raise WordEditError(f"Picture {pe.index} has no properties to hold a description")
            if pe.decorative:
                docpr.set("descr", "")
                if not d.decorative:
                    set_decorative(docpr)
            else:
                if pe.decorative is False:
                    for ext in docpr.findall("a:extLst/a:ext", NS):
                        if ext.find(f"{{{NS['adec']}}}decorative") is not None:
                            ext.getparent().remove(ext)
                if pe.alt is not None:
                    docpr.set("descr", " ".join(pe.alt.split()))
        alt_now = " ".join((pe.alt or "").split())
        if not pe.decorative and not alt_now:
            raise WordEditError(f"Give picture {pe.index} a description, or mark it decorative")
        fix = (
            "Marked as decorative by the reviewer."
            if pe.decorative
            else (f"Description written by the reviewer: “{alt_now}”.")
        )
        for f in findings:
            if f.rule in ("missing_alt", "auto_alt") and f.where.endswith(f" {pe.index}"):
                f.fixed, f.needs_review, f.fix = True, False, fix
    for te in edits.tables:
        if te.index > len(doc.tables):
            raise WordEditError(f"No table {te.index} in this file")
        tbl = doc.tables[te.index - 1].el
        if te.header:
            mark_header_row(tbl)
        else:
            tr = tbl.find("w:tr", NS)
            hdr = tr.find("w:trPr/w:tblHeader", NS) if tr is not None else None
            if hdr is not None:
                hdr.getparent().remove(hdr)
        words = "marked" if te.header else "not marked"
        _done(
            findings,
            ("table_no_header",),
            f"table {te.index}",
            f"First row {words} as the header row by the reviewer.",
        )
    for f in findings:
        if f.id in edits.confirm:
            f.confirmed = True
    root = pkg.xml(pkg.main)
    assert root is not None
    pkg.set_xml(pkg.main, root)
    final = read_doc(pkg)
    after = check(final)
    data["pictures"], data["tables"] = pictures_of(final), tables_of(final)
    data["before"] = [f.as_dict() for f in findings]
    data["after"] = [f.as_dict() for f in after.findings]
    data["counts_after"] = {s: after.count(s) for s in ("error", "warning", "tip")}
    data["open_items"] = [m for f in findings if (m := f.open()) is not None]
    return data


def edit_word_in_child(
    docx: str, word_json: str, edits_json: str, settings_json: str
) -> dict[str, object]:
    """Apply a reviewer's Word edits inside the sandbox, then make the PDF again when the file
    changed. Returns the new report, the edited file and the rewrite's outputs, or an error."""
    import json
    import tempfile
    from pathlib import Path

    from a11y_engine.config import Settings
    from a11y_engine.review import rewrite_word_in_child
    from a11y_engine.word.package import open_word

    settings = Settings.model_validate_json(settings_json)
    edits = WordEdits.model_validate_json(edits_json)
    pkg = open_word(Path(docx))
    try:
        data = apply_word_edits(pkg, json.loads(word_json), edits)
    except WordEditError as exc:
        return {"error": str(exc)}
    work = Path(tempfile.mkdtemp(prefix="word-edit-", dir=settings.data_dir))
    out_docx = work / "edited.docx"
    pkg.save(out_docx)
    result: dict[str, object] = {"word": data, "docx": str(out_docx), "work": str(work)}
    if edits.changes_file():
        result["rewrite"] = rewrite_word_in_child(str(out_docx), settings_json)
    return result
