"""The report a client gets with each fixed file: what changed, what was checked, and what a
person still has to check. Plain words, no internal codes, and no promise the file meets a law.

Built from the per-job report object and the structure plan or repair record, so it holds no page
text beyond what those already keep, and it is deleted with them.
"""

from __future__ import annotations

import html
from datetime import datetime
from typing import Any

from a11y_engine.jobs import Job

DISCLAIMER = (
    "This report describes the changes we made and the automated checks we ran. It is not a "
    "legal certificate: no tool can confirm every accessibility requirement, so a person who "
    "uses a screen reader should still try the file."
)

# Settings the engine changes, in words a client understands.
_SETTING_WORDS = {
    "title": "Gave the document a title that screen readers announce",
    "lang": "Set the document language, so screen readers pronounce the words correctly",
    "display_doc_title": "Made the title show in the window instead of the file name",
    "mark_info": "Marked the file as tagged, so assistive technology uses the tags",
    "tab_order": "Made the Tab key follow the document structure",
}

_ROLE_WORDS = {
    "heading": ("heading", "headings"),
    "paragraph": ("paragraph", "paragraphs"),
    "list_item": ("list item", "list items"),
    "table": ("table", "tables"),
    "figure": ("picture", "pictures"),
    "caption": ("caption", "captions"),
}


# Machine checks that can still fail after the fix, in words a client understands: what it
# means for a reader. The rule's own wording (from the PDF/UA standard) is the fallback.
IDENTIFIER_RULE = "5-1"
_CHECK_WORDS = {
    "6.2-1": "The file is not marked as tagged, so assistive technology may ignore its tags.",
    "7.1-11": "The file has no tags, so screen readers can't tell headings, lists and tables "
    "apart.",
    "7.1-1": "Some decoration (such as lines or page numbers) sits inside the tagged text, so a "
    "screen reader may read it out.",
    "7.1-2": "Some text sits inside parts marked as decoration, so a screen reader may skip it.",
    "7.1-3": "Some text or pictures are neither tagged nor marked as decoration, so a screen "
    "reader may skip them or read them out of order.",
    "7.1-8": "The file has no title information for programs to read.",
    "7.1-9": "The document title is missing from the file's information.",
    "7.1-10": "The window shows the file name instead of the document title.",
    "7.2-10": "Some table rows hold parts other than cells, so a screen reader may not read "
    "the table as a grid.",
    "7.2-33": "The document's language is not set, so a screen reader may pronounce the title "
    "wrongly.",
    "7.2-34": "The language of the text is not set, so a screen reader may pronounce it wrongly.",
    "7.2-42": "Some table rows have a different number of cells, so a screen reader may "
    "announce the wrong column header.",
    "7.2-43": "Some table rows have a different number of cells, so a screen reader may "
    "announce the wrong column header.",
    "7.3-1": "A picture has no description.",
    "7.4.2-1": "Heading levels skip a level, which makes the outline harder to follow.",
    "7.5-1": "Some table header cells don't say whether they head a row or a column.",
    "7.18.1-2": "A link or note on the page has no description.",
    "7.18.5-2": "A link has no description of where it goes.",
    "7.18.3-1": "On a page with links or form fields, the Tab key may not follow the reading "
    "order.",
    "7.21.4.1-1": "A font is not inside the file, so the text may look different or be read "
    "wrongly on another computer.",
    "7.21.7-1": "Some letters have no text meaning, so a screen reader may skip them or read "
    "nonsense (often maths symbols).",
    "7.21.7-2": "Some letters map to an empty character, so a screen reader may skip them.",
    "7.21.8-1": "Some text draws an empty letter shape, which a screen reader may read as nothing.",
}


def check_words(rule_id: str, description: str) -> str:
    """One machine check that still fails, in plain words."""
    return _CHECK_WORDS.get(rule_id) or description.strip()


def _count(n: int, words: tuple[str, str]) -> str:
    return f"{n} {words[0] if n == 1 else words[1]}"


def _stages(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {s.get("stage", ""): s for s in report.get("stages", []) if isinstance(s, dict)}


def build(
    job: Job,
    report: dict[str, Any],
    plan: dict[str, Any] | None,
    repair: dict[str, Any] | None,
    word: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Structured content of the report; `render_html` turns it into a page."""
    st = _stages(report)
    baseline = st.get("baseline", {}).get("data", {}) or {}
    validate = st.get("validate", {}).get("data", {}) or {}
    after = validate.get("after") or {}
    integrity = validate.get("integrity") or {}
    layout = st.get("layout", {})
    structure = st.get("structure", {})
    settings = st.get("settings", {}).get("data", {}) or {}

    changes: list[str] = []
    still: list[str] = []
    figures = described = decorative = links = 0

    if plan is not None and structure.get("status") == "done":
        counts: dict[str, int] = {}
        for page in plan.get("pages", []):
            for b in page.get("blocks", []):
                role = b.get("role")
                if role == "artifact":
                    continue
                counts[role] = counts.get(role, 0) + 1
                if role == "figure":
                    figures += 1
                    if "decorative" in b.get("flags", []):
                        decorative += 1
                    elif b.get("alt"):
                        described += 1
        parts = [_count(counts[r], w) for r, w in _ROLE_WORDS.items() if counts.get(r)]
        changes.append(
            "Added tags so screen readers can tell the parts of the document apart"
            + (f": {', '.join(parts)}" if parts else "")
        )
        sdata = structure.get("data", {}) or {}
        if sdata.get("bookmarks"):
            changes.append(f"Added {_count(sdata['bookmarks'], ('bookmark', 'bookmarks'))}")
        links = int(sdata.get("links_tagged") or 0)
        if links:
            changes.append(f"Tagged {_count(links, ('link', 'links'))} so they can be reached")
        if counts.get("table"):
            changes.append("Marked table header cells, so each cell is read with its header")
        if any(
            b.get("role") == "artifact"
            for page in plan.get("pages", [])
            for b in page.get("blocks", [])
        ):
            changes.append("Marked page headers, footers and page numbers as decoration")
        unsupported = [p["index"] + 1 for p in plan.get("pages", []) if not p.get("supported")]
        if unsupported:
            still.append(f"These pages could not be tagged and need a person: {unsupported[:20]}")
    elif repair is not None and structure.get("status") == "done":
        n = sum(int(v) for v in (repair.get("changes") or {}).values())
        changes.append(
            "Kept the tags the file already had and repaired them"
            + (f" ({_count(n, ('change', 'changes'))})" if n else "")
        )
        alts = repair.get("reviewed_alts") or {}
        described = len([a for a in alts.values() if a])
        figures = described
    else:
        still.append(_not_tagged_words(str(layout.get("summary") or structure.get("summary"))))

    for c in settings.get("changes", []):
        words = _SETTING_WORDS.get(str(c.get("rule") or c.get("field") or ""))
        if words:
            changes.append(words)
    fonts = settings.get("fonts") or {}
    if fonts.get("tounicode_added"):
        n = len(fonts["tounicode_added"])
        changes.append(
            f"Added text maps for {_count(n, ('font', 'fonts'))}, so the words can be read "
            "aloud, searched and copied"
        )
    if fonts.get("ligatures_mapped"):
        changes.append(
            'Gave joined letters such as "ti" and "ff" their real letters, so a screen reader '
            'says "Legislative", not "LegislaƟve"'
        )
    if fonts.get("symbols_mapped"):
        changes.append(
            "Gave bullets and symbols from the Symbol and Wingdings fonts their real characters, "
            "so a screen reader reads a bullet instead of skipping it"
        )
    forms = settings.get("forms") or {}
    if forms.get("fields"):
        named = int(forms["fields"]) - int((forms.get("changes") or {}).get("placeholder names", 0))
        changes.append(
            f"Named {_count(named, ('form field', 'form fields'))} after the labels next to them"
            + (", and put each in the reading order" if forms.get("tagged") else "")
            + "; the form fills in exactly as before"
        )
        still.append("Fill in the form once with a screen reader to check the field names.")
    if validate.get("identifier", "").startswith("added"):
        changes.append("Marked the file as PDF/UA, because every machine check passed")

    if described:
        changes.append(
            f"Wrote {_count(described, ('picture description', 'picture descriptions'))}"
        )
    if decorative:
        changes.append(f"Marked {_count(decorative, ('picture', 'pictures'))} as decoration")

    intake = st.get("intake", {}).get("data", {}) or {}
    if intake.get("repaired"):
        changes.append("Repaired the file's damaged internal structure before fixing it")
        still.append("The file arrived damaged: check that every page and picture is there.")
    active = (intake.get("safety") or {}).get("active_content") or []
    if active:
        still.append(
            "The file holds "
            + ", ".join(str(a) for a in active)
            + ". We left them as they are and ran none of them. Screen readers may not reach "
            "them; remove them in the source document if they aren't needed."
        )

    if figures:
        still.append("Read the picture descriptions and make sure they say what you mean.")
    still.append("Check that text and background colours have enough contrast.")
    if links:
        still.append("Check that each link's text makes sense on its own.")
    still.append(
        "Listen to the file with a screen reader (NVDA is free) to confirm the reading order."
    )
    failed = [r for r in after.get("failed", []) if isinstance(r, dict)]
    others = [r for r in failed if r.get("rule_id") != IDENTIFIER_RULE]
    remaining = [
        check_words(str(r.get("rule_id", "")), str(r.get("description", ""))) for r in others
    ]
    remaining = list(dict.fromkeys(r for r in remaining if r))[:10]
    if remaining:
        still.append(
            f"{_count(len(remaining), ('machine check', 'machine checks'))} still "
            f"{'fails' if len(remaining) == 1 else 'fail'}; see the list below."
        )
        if len(others) < len(failed):
            remaining.append(
                "The file is not marked as PDF/UA yet: we add that mark only when every "
                "other machine check passes."
            )

    unchanged = (
        integrity.get("pages_rendering_differently") == []
        and integrity.get("pages_with_changed_content") == []
    )
    review = job.review or {}
    return {
        "file_name": job.file_name or "document.pdf",
        "pages": job.pages,
        "approved_at": review.get("at"),
        "deleted_on": job.expires_at.date().isoformat() if job.expires_at else None,
        "checks_before": baseline.get("failed_rules"),
        "checks_after": after.get("failed_rules"),
        "checks_passed_after": after.get("passed_rules"),
        "looks_the_same": unchanged,
        "changes": changes,
        "still_to_check": still,
        "remaining_checks": remaining,
        "disclaimer": DISCLAIMER,
        "word": word_part(word),
    }


def word_part(word: dict[str, Any] | None) -> dict[str, Any] | None:
    """For a Word file (ADR 22): its own checks before and after, what was fixed in it, and
    what is left for the author, in plain words."""
    if not word:
        return None
    fixed: list[str] = []
    left: list[str] = []
    for f in word.get("before", []):
        if not isinstance(f, dict):
            continue
        what = f"{f.get('words', '')} ({f.get('where', '')})"
        if f.get("fixed"):
            fixed.append(f"{what}: {f.get('fix', '')}".strip())
        else:
            detail = str(f.get("detail") or "").strip()
            left.append(f"{what}. {detail}".strip())
    return {
        "before": word.get("counts_before") or {},
        "after": word.get("counts_after") or {},
        "fixed": fixed,
        "left": left,
    }


def _not_tagged_words(reason: str) -> str:
    """Why a file got no tags, for the client: what the file is and what happens next."""
    if "invisible text layer" in reason:
        return (
            "This file is a scan of paper pages with hidden text from text recognition. We "
            "have not added tags to scans yet, so a screen reader reads the hidden text with no "
            "headings, lists or tables, and only the settings fixes below were made. Please "
            "talk to us before you publish it."
        )
    if "no readable content" in reason:
        return (
            "This file is a picture of paper pages (a scan) with no text a screen reader can "
            "read. It needs text recognition before it can be tagged, so only the settings "
            "fixes below were made. Please talk to us before you publish it."
        )
    if "form field" in reason:
        return (
            "This file has form fields, which we have not tagged yet, so only the settings "
            "fixes below were made. Please talk to us before you publish it."
        )
    return (
        "We could not add tags to this file, so only the settings fixes below were made. "
        "Please talk to us before you publish it."
    )


def _date(value: str | None) -> str:
    if not value:
        return ""
    try:
        d = datetime.fromisoformat(value)
        return f"{d.day} {d:%B %Y}"
    except ValueError:
        return value


def render_html(data: dict[str, Any]) -> str:
    """A small, self-contained, accessible HTML page. Every value is escaped."""
    e = html.escape
    name = e(str(data["file_name"]))

    def items(xs: list[str]) -> str:
        return "".join(f"<li>{e(x)}</li>" for x in xs)

    before, after = data.get("checks_before"), data.get("checks_after")
    if before is not None and after is not None:
        checks = (
            f"<p>Automated checks (veraPDF, the PDF/UA-1 rules a machine can test): "
            f"<strong>{e(str(before))}</strong> failed before, "
            f"<strong>{e(str(after))}</strong> fail now.</p>"
        )
    else:
        checks = "<p>The automated checks could not be compared for this file.</p>"
    look = (
        "<p>Every page looks exactly as before: we compared each page as an image and its "
        "drawing instructions before and after.</p>"
        if data.get("looks_the_same")
        else ""
    )
    w = data.get("word")
    word_html = ""
    if w:
        b, a = w.get("before") or {}, w.get("after") or {}
        look = (
            "<p>The PDF was made from your fixed Word file with LibreOffice. Fonts and page "
            "breaks can differ a little from what Word shows: please compare before you "
            "publish it.</p>"
        )
        word_html = (
            "<h2>Your Word file</h2>"
            f"<p>Word checks (the kind Word's Accessibility Checker runs): "
            f"<strong>{e(str(b.get('error', 0)))}</strong> error(s) and "
            f"<strong>{e(str(b.get('warning', 0)))}</strong> warning(s) before, "
            f"<strong>{e(str(a.get('error', 0)))}</strong> and "
            f"<strong>{e(str(a.get('warning', 0)))}</strong> now. You get the fixed Word file "
            "and a tagged PDF made from it.</p>"
            + (f"<h3>Fixed in the Word file</h3><ul>{items(w['fixed'])}</ul>" if w["fixed"] else "")
            + (
                f"<h3>Left for the author to change in Word</h3><ul>{items(w['left'])}</ul>"
                if w["left"]
                else ""
            )
        )
    remaining = (
        f"<h2>Machine checks that still fail</h2><ul>{items(data['remaining_checks'])}</ul>"
        if data.get("remaining_checks")
        else ""
    )
    meta = []
    if data.get("pages"):
        meta.append(f"{e(str(data['pages']))} page(s)")
    if data.get("approved_at"):
        meta.append(f"checked and released by a person on {e(_date(data['approved_at']))}")
    if data.get("deleted_on"):
        meta.append(f"our copy is deleted on {e(_date(data['deleted_on']))}")
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Accessibility report: {name}</title>
<style>
body {{ font: 16px/1.6 system-ui, sans-serif; color: #0b1220; background: #fff;
  max-width: 46rem; margin: 2rem auto; padding: 0 1rem; }}
h1 {{ font-size: 1.6rem; line-height: 1.25; }}
h2 {{ font-size: 1.2rem; margin-top: 2rem; }}
.meta {{ color: #374151; }}
.note {{ border-left: 4px solid #1d4ed8; padding: .5rem 1rem; background: #eef2ff; }}
</style>
</head>
<body>
<main>
<h1>Accessibility report: {name}</h1>
<p class="meta">{"; ".join(meta)}</p>
{word_html}
<h2>What we checked</h2>
{checks}
{look}
<h2>What we changed</h2>
<ul>{items(data["changes"])}</ul>
<h2>What a person still has to check</h2>
<ul>{items(data["still_to_check"])}</ul>
{remaining}
<p class="note">{e(data["disclaimer"])}</p>
</main>
</body>
</html>
"""


def render_summary_html(rows: list[dict[str, Any]], deleted_on: str | None) -> str:
    """One page for a whole batch, put in the ZIP with the files."""
    e = html.escape
    body = "".join(
        f'<tr><th scope="row">{e(str(r["file_name"]))}</th>'
        f"<td>{e(str(r.get('checks_before', '')))}</td>"
        f"<td>{e(str(r.get('checks_after', '')))}</td>"
        f"<td>{len(r.get('still_to_check', []))}</td></tr>"
        for r in rows
    )
    when = f"<p>Our copies are deleted on {e(_date(deleted_on))}.</p>" if deleted_on else ""
    return f"""<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Fixed files: summary</title>
<style>body {{ font: 16px/1.6 system-ui, sans-serif; color: #0b1220; max-width: 52rem;
margin: 2rem auto; padding: 0 1rem; }} table {{ border-collapse: collapse; width: 100%; }}
th, td {{ border: 1px solid #9ca3af; padding: .4rem .6rem; text-align: left; }}</style>
</head>
<body><main>
<h1>Fixed files: summary</h1>
<p>Each file has its own report next to it in this ZIP.</p>
{when}
<table>
<caption>Machine checks failing before and after, and items a person still has to check</caption>
<thead><tr><th scope="col">File</th><th scope="col">Failed before</th>
<th scope="col">Failing now</th><th scope="col">Items to check</th></tr></thead>
<tbody>{body}</tbody>
</table>
<p>{e(DISCLAIMER)}</p>
</main></body></html>
"""
