"""Fillable forms: names from visible labels, one Form tag per widget, and a form that still
works exactly as before."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, String

from a11y_engine.forms import PLACEHOLDER_NAME, FormPlan, apply_forms
from a11y_engine.forms.fields import meaningful, read_fields
from a11y_engine.forms.labels import clean, shorten
from a11y_engine.review import EditError, FormEdits, apply_form_edits
from a11y_engine.structure.verify import drawing_equivalent, visual_diff
from tests.conftest import FIXTURES, make_text_pdf

FORMS = FIXTURES / "forms"

TEXT = [
    (72, 720, 14, "Application form", True),
    (72, 650, 10, "Full name:"),
    (72, 612, 10, "Email address"),
    (72, 560, 10, "Do you have a car?"),
    (200, 560, 10, "Yes"),
    (260, 560, 10, "No"),
    (92, 520, 10, "I agree to the terms"),
    (72, 470, 10, "Phone *"),
    (72, 440, 8, "* required"),
]


def _ap(pdf: pikepdf.Pdf, body: bytes = b"0 g 0 0 m 5 5 l S") -> pikepdf.Stream:
    s = pikepdf.Stream(pdf, body)
    s.Type, s.Subtype, s.BBox = Name.XObject, Name.Form, Array([0, 0, 10, 10])
    return pdf.make_indirect(s)


def make_form(path: Path, tooltip: str | None = None) -> Path:
    """An untagged one-page form: a left label, a label above, a radio group with a question
    to its left, a check box with its label to the right, and a required field."""
    make_text_pdf(path, [TEXT])
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        page = pdf.pages[0]
        fields = Array()
        annots = Array()

        def widget(rect: list[float], **extra: Any) -> Dictionary:
            w = pdf.make_indirect(
                Dictionary(Type=Name.Annot, Subtype=Name.Widget, Rect=Array(rect), F=4, P=page.obj)
            )
            for k, v in extra.items():
                w[Name("/" + k)] = v
            annots.append(w)
            return w

        name = widget([140, 645, 400, 662], FT=Name.Tx, T=String("name"))
        name.AP = Dictionary(N=_ap(pdf))
        if tooltip is not None:
            name.TU = String(tooltip)
        email = widget([72, 585, 300, 602], FT=Name.Tx, T=String("email"))
        email.AP = Dictionary(N=_ap(pdf))
        car = pdf.make_indirect(
            Dictionary(FT=Name.Btn, Ff=1 << 15, T=String("car"), V=Name.Off, Kids=Array())
        )
        for x, state in ((185, "Yes"), (245, "No")):
            k = widget([x, 557, x + 10, 567], Parent=car, AS=Name.Off)
            k.AP = Dictionary(N=Dictionary({"/" + state: _ap(pdf), "/Off": _ap(pdf, b"")}))
            car.Kids.append(k)
        agree = widget([72, 517, 82, 527], FT=Name.Btn, T=String("agree"), AS=Name.Off)
        agree.AP = Dictionary(N=Dictionary(On=_ap(pdf), Off=_ap(pdf, b"")))
        phone = widget([140, 465, 300, 480], FT=Name.Tx, T=String("phone"))
        phone.AP = Dictionary(N=_ap(pdf))
        for f in (name, email, car, agree, phone):
            fields.append(f)
        page.obj.Annots = annots
        pdf.Root.AcroForm = Dictionary(Fields=fields, DA=String("/Helv 0 Tf 0 g"))
        pdf.save(path)
    return path


def _by_name(plan: FormPlan) -> dict[str, Any]:
    return {f.name: f for f in plan.fields}


def _form_snapshot(path: Path) -> dict[str, Any]:
    """What makes the form work: every key of fields and widgets except TU and tree links,
    and the bytes of every appearance stream."""

    def dump(o: Any, depth: int = 0) -> Any:
        if isinstance(o, pikepdf.Stream):
            return hashlib.sha256(o.read_bytes()).hexdigest()
        if isinstance(o, Dictionary) and depth < 5:
            return {
                str(k): dump(v, depth + 1)
                for k, v in o.items()
                if str(k) not in ("/TU", "/StructParent", "/Parent", "/Kids", "/P")
            }
        if isinstance(o, Array):
            return [dump(v, depth + 1) for v in o]
        return str(o)

    with pikepdf.open(path) as pdf:
        return {
            r.info.name: (dump(r.field), [dump(w) for _, w in r.widgets])
            for r in read_fields(pdf)
            if r.info
        }


# ------------------------------------------------------------------------ labels


def test_names_come_from_the_visible_labels(tmp_path: Path) -> None:
    src = make_form(tmp_path / "form.pdf")
    plan, report = apply_forms(src, tmp_path / "out.pdf")
    f = _by_name(plan)
    assert (f["name"].label, f["name"].source) == ("Full name", "left")
    assert (f["email"].label, f["email"].source) == ("Email address", "above")
    assert f["car"].label == "Do you have a car?" and f["car"].kind == "radio"
    assert [w.option for w in f["car"].widgets] == ["Yes", "No"]
    assert (f["agree"].label, f["agree"].source) == ("I agree to the terms", "right")
    assert f["phone"].label == "Phone" and f["phone"].required
    assert not any(x.needs_review for x in plan.fields)
    assert report.fields == 5 and report.widgets == 6 and not report.tree


def test_names_are_written_and_the_form_still_works(tmp_path: Path) -> None:
    src = make_form(tmp_path / "form.pdf")
    dst = tmp_path / "out.pdf"
    apply_forms(src, dst)
    with pikepdf.open(dst) as pdf:
        tu = {str(f.T): str(f.get("/TU", "")) for f in pdf.Root.AcroForm.Fields}
    assert tu == {
        "name": "Full name",
        "email": "Email address",
        "car": "Do you have a car?",
        "agree": "I agree to the terms",
        "phone": "Phone (required)",
    }
    assert _form_snapshot(src) == _form_snapshot(dst)  # values, flags, actions, appearances
    assert drawing_equivalent(src, dst) == [] and visual_diff(src, dst) == []


def test_a_meaningful_author_tooltip_is_kept_and_a_default_one_is_not(tmp_path: Path) -> None:
    plan, _ = apply_forms(make_form(tmp_path / "a.pdf", "Your legal name"), tmp_path / "a2.pdf")
    assert _by_name(plan)["name"].label == "Your legal name"
    assert _by_name(plan)["name"].source == "author"
    plan, _ = apply_forms(make_form(tmp_path / "b.pdf", "Text1"), tmp_path / "b2.pdf")
    assert _by_name(plan)["name"].label == "Full name"
    assert not meaningful("Check Box 3") and not meaningful("f1_01[0]")
    assert meaningful("Date of birth")


def test_label_cleaning() -> None:
    assert clean("Name: ______________") == "Name"
    assert clean("* Phone (required)") == "Phone"
    assert clean("J Yes — If “Yes”, list") == "Yes — If “Yes”, list"
    long = "word " * 60
    assert len(shorten(long.strip())) <= 150


# ------------------------------------------------------------------------- tags


def _form_alts(path: Path) -> list[str]:
    out: list[str] = []
    with pikepdf.open(path) as pdf:
        stack = [pdf.Root.StructTreeRoot]
        while stack:
            n = stack.pop()
            k = n.get("/K")
            for kid in k if isinstance(k, Array) else [k]:
                if isinstance(kid, Dictionary) and "/S" in kid:
                    if str(kid.S) == "/Form":
                        out.append(str(kid.get("/Alt", "")))
                    stack.append(kid)
        return sorted(out)


def _check_form_tags(path: Path) -> None:
    """Every widget is the only child of one Form element, reachable through the parent tree."""
    with pikepdf.open(path) as pdf:
        nums = pdf.Root.StructTreeRoot.ParentTree.Nums
        parents = {int(nums[i]): nums[i + 1] for i in range(0, len(nums), 2)}
        held: dict[tuple[int, int], int] = {}
        stack = [pdf.Root.StructTreeRoot]
        while stack:
            n = stack.pop()
            k = n.get("/K")
            for kid in k if isinstance(k, Array) else [k]:
                if not isinstance(kid, Dictionary):
                    continue
                if "/S" in kid:
                    if str(kid.S) == "/Form":
                        kids = list(kid.K) if isinstance(kid.K, Array) else [kid.K]
                        assert len(kids) == 1 and str(kids[0].Type) == "/OBJR"
                        held[kids[0].Obj.objgen] = held.get(kids[0].Obj.objgen, 0) + 1
                    stack.append(kid)
        for page in pdf.pages:
            assert str(page.obj.get("/Tabs", "")) == "/S"
            for a in page.obj.Annots:
                if str(a.Subtype) != "/Widget":
                    continue
                assert held.get(a.objgen) == 1
                form = parents[int(a.StructParent)]
                assert str(form.S) == "/Form" and form.K[0].Obj.objgen == a.objgen


def test_untagged_form_is_tagged_named_and_unchanged(tmp_path: Path, settings) -> None:
    from a11y_engine.pipeline import JobContext, run_pipeline

    settings.tables_enabled = False
    settings.embed_fonts = False  # it redraws Helvetica with Liberation Sans; tested on its own
    src = make_form(tmp_path / "form.pdf")
    work = tmp_path / "w"
    work.mkdir()
    ctx = JobContext("j", "form.pdf", src, work, settings)
    by = {r.stage: r for r in run_pipeline(ctx)}
    assert by["layout"].status.value == "done", by["layout"].summary  # forms no longer skipped
    assert "5 of 5 form field(s) named, each in a form tag" in by["settings"].summary
    assert by["validate"].status.value == "done" and by["validate"].data["integrity"]["ok"]
    out = ctx.facts["output_path"]
    _check_form_tags(out)
    assert _form_snapshot(src) == _form_snapshot(out)
    assert visual_diff(src, out) == []
    assert isinstance(ctx.facts["form_plan"], FormPlan)
    assert (work / "forms.json").exists()
    # the field is read right after its label: P "Full name:" holds MCID then the Form
    with pikepdf.open(out) as pdf:
        doc = pdf.Root.StructTreeRoot.K[0]
        forms = [
            (i, e)
            for i, e in enumerate(doc.K)
            if isinstance(e, Dictionary)
            and any(str(x.get("/S")) == "/Form" for x in e.K if isinstance(x, Dictionary))
        ]
        assert forms, "form tags sit inside the elements that hold their labels"
    # radio buttons carry their choice as Alt
    alts = _form_alts(out)
    assert "Do you have a car?: No" in alts and "Do you have a car?: Yes" in alts


def test_real_verapdf_form_rules(tmp_path: Path, settings) -> None:
    from a11y_engine.pipeline import JobContext, run_pipeline
    from a11y_engine.verapdf import run_verapdf

    cmd = os.environ.get("A11Y_VERAPDF_CMD")
    if not cmd:
        pytest.skip("A11Y_VERAPDF_CMD not set")
    settings.verapdf_cmd = cmd
    settings.tables_enabled = False
    settings.embed_fonts = False
    for name in ("10-2409.pdf", "SF2819.pdf"):
        work = tmp_path / name
        work.mkdir()
        ctx = JobContext("j", name, FORMS / name, work, settings)
        by = {r.stage: r for r in run_pipeline(ctx)}
        assert by["validate"].status.value == "done", by["validate"].summary
        rep = run_verapdf(ctx.facts["output_path"], cmd)
        failing = {r for r in rep.failed_ids if r.startswith("7.18")}
        assert failing == set(), (name, failing)


def test_existing_form_tags_are_split_cleaned_and_kept(tmp_path: Path) -> None:
    src = make_form(tmp_path / "form.pdf")
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        page = pdf.pages[0]
        widgets = [a for a in page.obj.Annots]
        root = pdf.make_indirect(Dictionary(Type=Name.StructTreeRoot))
        doc = pdf.make_indirect(Dictionary(Type=Name.StructElem, S=Name.Document, P=root))
        both = pdf.make_indirect(
            Dictionary(
                Type=Name.StructElem,
                S=Name.Form,
                P=doc,
                Pg=page.obj,
                K=Array([Dictionary(Type=Name.OBJR, Obj=w, Pg=page.obj) for w in widgets[:2]]),
            )
        )
        empty = pdf.make_indirect(Dictionary(Type=Name.StructElem, S=Name.Form, P=doc))
        doc.K = Array([both, empty])
        root.K = Array([doc])
        root.ParentTree = pdf.make_indirect(Dictionary(Nums=Array([0, both])))
        root.ParentTreeNextKey = 1
        widgets[0].StructParent = 0
        pdf.Root.StructTreeRoot = root
        pdf.Root.MarkInfo = Dictionary(Marked=True)
        page.obj.Tabs = Name.S
        pdf.save(src)
    dst = tmp_path / "out.pdf"
    _, report = apply_forms(src, dst)
    assert report.changes["form tags split to one widget each"] >= 1
    assert report.changes["empty form tags removed"] == 1
    _check_form_tags(dst)


# ----------------------------------------------------------------------- review


def test_reviewer_names_are_kept_when_the_file_is_written_again(tmp_path: Path) -> None:
    src = make_form(tmp_path / "form.pdf")
    plan, _ = apply_forms(src, tmp_path / "first.pdf")
    fid = _by_name(plan)["email"].id
    edited = apply_form_edits(plan, FormEdits(names={fid: "  Work email  "}))
    assert _by_name(edited)["email"].source == "reviewer"
    again, _ = apply_forms(src, tmp_path / "second.pdf", edited)
    assert _by_name(again)["email"].label == "Work email"
    with pikepdf.open(tmp_path / "second.pdf") as pdf:
        tu = {str(f.T): str(f.get("/TU", "")) for f in pdf.Root.AcroForm.Fields}
    assert tu["email"] == "Work email"
    with pytest.raises(EditError):
        apply_form_edits(plan, FormEdits(names={"f99": "x"}))
    with pytest.raises(EditError):
        apply_form_edits(plan, FormEdits(names={fid: "   "}))


def test_a_field_without_a_label_blocks_approval(tmp_path: Path) -> None:
    make_text_pdf(tmp_path / "bare.pdf", [[(72, 720, 10, "Nothing near the box")]])
    with pikepdf.open(tmp_path / "bare.pdf", allow_overwriting_input=True) as pdf:
        w = pdf.make_indirect(
            Dictionary(
                Type=Name.Annot,
                Subtype=Name.Widget,
                Rect=Array([300, 300, 400, 320]),
                FT=Name.Tx,
                T=String("Text1"),
                F=4,
            )
        )
        pdf.pages[0].obj.Annots = Array([w])
        pdf.Root.AcroForm = Dictionary(Fields=Array([w]))
        pdf.save(tmp_path / "bare.pdf")
    plan, _ = apply_forms(tmp_path / "bare.pdf", tmp_path / "out.pdf")
    assert plan.fields[0].source == "none" and plan.fields[0].needs_review
    assert any("has no name" in i for i in plan.open_items())
    with pikepdf.open(tmp_path / "out.pdf") as pdf:
        assert str(pdf.Root.AcroForm.Fields[0].TU) == PLACEHOLDER_NAME
    confirmed = apply_form_edits(plan, FormEdits(names={plan.fields[0].id: "Notes"}))
    assert confirmed.open_items() == []


# ------------------------------------------------------------ federal forms


def test_va_10_2409_every_field_named_from_its_label(tmp_path: Path) -> None:
    plan, _ = apply_forms(FORMS / "10-2409.pdf", tmp_path / "out.pdf")
    got = {f.name: f.label for f in plan.fields}
    assert got["VET-NAME"] == "4. NAME OF VETERAN"
    assert got["VET-SSN"] == "5. SOCIAL SECURITY NO."
    assert got["SOC-SIGNATURE-DATE"] == "15. DATE"
    assert len(got) == 13 and not any(f.needs_review for f in plan.fields)


def test_sf2819_radio_questions_and_check_boxes(tmp_path: Path) -> None:
    plan, _ = apply_forms(FORMS / "SF2819.pdf", tmp_path / "out.pdf")
    f = {x.name: x for x in plan.fields}
    assert f["Options-C"].label.startswith("4. Was employee insured for Option C-Family")
    assert f["FEGLI-assigned"].label == "5. Was the FEGLI coverage assigned?"
    assert f["2821-attachment"].label == "6. Check one"
    assert f["2821-attachment"].widgets[0].option == "I have attached an SF 2821."
    assert f["Basic-Option"].label.endswith(": Basic")
    assert f["Filer_addr"].label.startswith("4. Full name and address of person completing")
    assert f["Fam_member_a"].label == "7. Eligible family members"
