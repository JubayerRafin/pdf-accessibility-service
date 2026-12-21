"""The form plan: every fillable field, the name a screen reader will say for it, and why.

The engine reads the fields, finds each one's visible label on the page and proposes an
accessible name. The plan is stored with the job as forms.json, shown in the review console
and applied to the tagged file. A reviewer can change any name; the reviewer's names are kept
by field id when the file is written again from the original.

Like the structure plan, it holds short text snippets from the document. It follows the same
deletion rules and never goes into the job database or the logs.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

FieldKind = Literal["text", "check", "radio", "choice", "list", "push", "signature"]
LabelSource = Literal[
    "author",  # the file's own tooltip (TU), kept
    "left",  # visible text to the left, on the same line
    "above",  # visible text just above
    "inside",  # visible text printed inside the field's box
    "right",  # visible text to the right (check boxes and radio buttons)
    "below",  # visible text just below the line
    "name",  # made from the field's internal name: a guess
    "reviewer",  # typed by the reviewer
    "none",  # nothing found: a placeholder that blocks approval
]

PLACEHOLDER_NAME = "Field name needed"
FORMS_VERSION = 1

FLAG_TEXT = {
    "ambiguous": "two labels are about as close",
    "far": "the nearest label is far away",
    "shared": "other fields have the same label",
    "long": "the label is long; check it is the field's name and not an instruction",
    "from_name": "no visible label; the name comes from the field's internal name",
    "no_label": "no label found",
    "no_question": "the question for this group was not found",
    "no_options": "the choices of this group have no visible labels",
    "push_button": "a button: check its name says what it does",
    "partial": "the label may be cut from a longer line; check it reads as a whole name",
    "several": "several numbered labels or a list of codes were read together; "
    "check which is this field's",
    "heading": "the label looks like a section heading, not this field's name",
    "between": "the label is under this field and may belong to the field below it",
    "under": "the label is under this field while this page puts labels above; check it",
    "prefix": "a short code beside the box was joined to the question above it; check the name",
    "unreadable": "the page's text does not read as words (a font without a text map); "
    "type the name you see",
}


class FormWidget(BaseModel):
    """One widget (the box a person types in or clicks) of a field."""

    page: int  # 0-based
    bbox: tuple[float, float, float, float]  # page space, mediabox origin at (0, 0)
    option: str = ""  # radio button or check box choice text ("Yes", "Married")
    state: str = ""  # the "on" appearance state, which is the value it exports
    hidden: bool = False


class FormField(BaseModel):
    id: str  # "f1", "f2", ... in AcroForm order; stable for the same file
    name: str  # fully qualified field name, for the reviewer and the eval only
    kind: FieldKind
    widgets: list[FormWidget] = Field(default_factory=list)
    author_tu: str = ""
    label: str = ""  # the accessible name to write (without the required suffix)
    source: LabelSource = "none"
    group: str = ""  # the question of a check box group or radio group
    required: bool = False  # the page shows it is required (asterisk with a legend, "required")
    required_flag: bool = False  # the file already flags it as required
    readonly: bool = False
    flags: list[str] = Field(default_factory=list)
    needs_review: bool = False
    confirmed: bool = False

    def spoken(self) -> str:
        """The name written to the file: the label, plus "(required)" when the page shows it
        and the file doesn't already flag the field (screen readers announce the flag)."""
        name = self.label.strip() or PLACEHOLDER_NAME
        if self.required and not self.required_flag and "required" not in name.lower():
            name = f"{name} (required)"
        return name


class FormPlan(BaseModel):
    version: int = FORMS_VERSION
    xfa: bool = False  # the file also carries an XFA form, which Acrobat may show instead
    fields: list[FormField] = Field(default_factory=list)

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for f in self.fields:
            out[f.source] = out.get(f.source, 0) + 1
        return out

    def open_items(self) -> list[str]:
        items: list[str] = []
        for f in self.fields:
            where = f"page {f.widgets[0].page + 1}: " if f.widgets else ""
            if f.source == "none" or not f.label.strip():
                items.append(f"{where}form field {f.id} has no name")
            elif f.needs_review and not f.confirmed:
                why = ", ".join(FLAG_TEXT[x] for x in f.flags if x in FLAG_TEXT)
                name = f.label[:60]
                items.append(
                    f'{where}form field {f.id} is named "{name}"; check it ({why or "name"})'
                )
        if self.xfa and self.fields and not all(f.confirmed for f in self.fields):
            items.append(
                "the file also has an XFA form; check the field names in Adobe Acrobat, "
                "which may show the XFA form instead"
            )
        return items
