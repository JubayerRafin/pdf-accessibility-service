"""Fixes from the second pilot review (Cheyenne and Laramie County files, Dec 2026)."""

from pathlib import Path

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, String

from a11y_engine.client_api import looks_like_web_page
from a11y_engine.pdf.intake import inspect
from a11y_engine.pdf.safety import SafetyLimits
from a11y_engine.pdf.settings_fix import apply_settings_fixes
from a11y_engine.pdf.text import extract_text
from a11y_engine.pdf.xmp import tidy_xmp
from a11y_engine.structure.retag import assess, repair
from a11y_engine.structure.tree import read_tree
from a11y_engine.structure.verify import drawing_equivalent, visual_diff
from tests.conftest import make_pdf
from tests.test_retag import _font, _text, check_parent_tree, untagged_ops


def _tagged(path: Path, marked: list[tuple[str, str]], table_last: bool = False) -> Path:
    """One page; each (tag, content) is one element holding one marked-content sequence.
    With `table_last`, the last element sits in a table cell."""
    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(612, 792))
    img = pikepdf.Stream(pdf, bytes(range(16)))
    img.Type, img.Subtype = Name.XObject, Name.Image
    img.Width, img.Height, img.BitsPerComponent = 4, 4, 8
    img.ColorSpace = Name.DeviceGray
    page.obj.Resources = Dictionary(Font=Dictionary(F1=_font(pdf)), XObject=Dictionary(Im1=img))
    page.obj.Contents = pdf.make_stream(
        "\n".join(
            f"/{t} <</MCID {i}>> BDC {body} EMC" for i, (t, body) in enumerate(marked)
        ).encode("latin-1")
    )
    root = pdf.make_indirect(Dictionary(Type=Name.StructTreeRoot))
    doc = pdf.make_indirect(Dictionary(Type=Name.StructElem, S=Name.Document, P=root, K=Array()))
    root.K = Array([doc])
    parents = Array()
    for i, (tag, _) in enumerate(marked):
        el = pdf.make_indirect(
            Dictionary(Type=Name.StructElem, S=Name("/" + tag), P=doc, Pg=page.obj, K=i)
        )
        if table_last and i == len(marked) - 1:
            td = pdf.make_indirect(Dictionary(Type=Name.StructElem, S=Name.TD, K=Array([el])))
            tr = pdf.make_indirect(Dictionary(Type=Name.StructElem, S=Name.TR, K=Array([td])))
            tbl = pdf.make_indirect(
                Dictionary(Type=Name.StructElem, S=Name.Table, P=doc, K=Array([tr]))
            )
            td.P, tr.P, el.P = tr, tbl, td
            doc.K.append(tbl)
        else:
            doc.K.append(el)
        parents.append(el)
    root.ParentTree = pdf.make_indirect(Dictionary(Nums=Array([0, parents])))
    root.ParentTreeNextKey = 1
    page.obj.StructParents = 0
    pdf.Root.StructTreeRoot = root
    pdf.Root.MarkInfo = Dictionary(Marked=True)
    pdf.save(path)
    return path


def _types(path: Path) -> list[str]:
    return [e.std for e in read_tree(path).elements]


def test_blank_paragraphs_leave_the_tree_and_the_page_stays_the_same(tmp_path: Path) -> None:
    src = _tagged(
        tmp_path / "in.pdf",
        [
            ("H1", _text(72, 700, 20, "Ordinance")),
            ("P", _text(72, 680, 11, " ")),  # Word's empty line: one space
            ("P", ""),  # an empty mark
            ("P", _text(72, 650, 11, "Be it ordained by the governing body.")),
            ("H2", _text(72, 630, 11, "  ")),
            ("P", _text(72, 600, 11, " ")),  # an empty table cell keeps its cell
        ],
        table_last=True,
    )
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:  # an element with nothing
        doc = pdf.Root.StructTreeRoot.K[0]
        doc.K.append(pdf.make_indirect(Dictionary(Type=Name.StructElem, S=Name.P, P=doc)))
        pdf.save(src)
    dst = tmp_path / "out.pdf"
    plan = repair(src, dst, assess(src))
    assert plan.changes["blank paragraphs made artifacts"] == 5
    assert _types(dst) == ["Document", "H1", "P", "Table", "TR", "TD"]
    assert drawing_equivalent(src, dst) == []
    assert visual_diff(src, dst) == []
    assert extract_text(src) == extract_text(dst)
    assert untagged_ops(dst) == []
    check_parent_tree(dst)


def test_text_and_pictures_are_never_blank(tmp_path: Path) -> None:
    src = _tagged(
        tmp_path / "in.pdf",
        [
            ("P", _text(72, 700, 11, "Kept")),
            ("P", "q 50 0 0 50 72 600 cm /Im1 Do Q"),  # a picture in a paragraph
            ("P", "3 Tr " + _text(72, 560, 11, "scanner text")),  # invisible OCR text
        ],
    )
    dst = tmp_path / "out.pdf"
    plan = repair(src, dst, assess(src))
    assert "blank paragraphs made artifacts" not in plan.changes
    assert _types(dst).count("P") == 3


def _figures(path: Path, boxes: list[tuple[float, float, float, float]]) -> Path:
    return _tagged(
        path,
        [
            ("Figure", f"q {x1 - x0} 0 0 {y1 - y0} {x0} {y0} cm /Im1 Do Q")
            if (x1 - x0) * (y1 - y0) > 1000
            else ("Figure", f"0.5 w {x0} {y0} m {x1} {y1} l S")
            for x0, y0, x1, y1 in boxes
        ],
    )


def test_pieces_of_one_drawing_become_one_figure(tmp_path: Path) -> None:
    # a plan with strokes and a small overlay inside it, then a separate photo
    src = _figures(
        tmp_path / "in.pdf",
        [
            (72, 400, 400, 700),  # the plan
            (100, 450, 104, 520),  # a stroke inside it
            (300, 390, 330, 396),  # a stroke touching its edge
            (331, 389, 360, 395),  # a stroke touching that stroke
            (450, 100, 550, 200),  # a photo elsewhere
        ],
    )
    dst = tmp_path / "out.pdf"
    plan = repair(src, dst, assess(src))
    assert plan.changes["picture pieces joined into one figure"] == 3
    assert _types(dst).count("Figure") == 2
    assert [i.kind for i in plan.items] == ["figure_alt", "figure_alt"]
    assert drawing_equivalent(src, dst) == []
    check_parent_tree(dst)
    with pikepdf.open(dst) as pdf:
        first = pdf.Root.StructTreeRoot.K[0].K[0]
        assert len(first.K) == 4  # its own mark and the three pieces


def test_two_described_pictures_stay_two(tmp_path: Path) -> None:
    src = _figures(tmp_path / "in.pdf", [(72, 400, 400, 700), (100, 450, 200, 550)])
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        for el in pdf.Root.StructTreeRoot.K[0].K:
            el.Alt = String("A map")
        pdf.save(src)
    dst = tmp_path / "out.pdf"
    plan = repair(src, dst, assess(src))
    assert "picture pieces joined into one figure" not in plan.changes
    assert _types(dst).count("Figure") == 2


LIMITS = SafetyLimits(14400, 100, 500, 100, 1_000_000)


def _raw_pdf(path: Path, objects: list[bytes]) -> Path:
    """A PDF written by hand, with a correct cross-reference table."""
    out = bytearray(b"%PDF-1.7\n")
    offsets = []
    for n, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % n + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    path.write_bytes(bytes(out))
    return path


def test_a_key_written_twice_is_tidied_not_called_damage(tmp_path: Path) -> None:
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << >> "
        b"/Rotate 0 /Rotate 0 >>",
    ]
    out = tmp_path / "clean.pdf"
    info = inspect(
        _raw_pdf(tmp_path / "twice.pdf", objects), 100, 10**8, limits=LIMITS, repaired_out=out
    )
    assert info.tidied and not info.repaired
    assert out.is_file()
    objects[2] = b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << >> >>"
    clean = _raw_pdf(tmp_path / "ok.pdf", objects)
    data = clean.read_bytes().replace(b"startxref\n", b"startxref\n9", 1)  # a broken offset
    clean.write_bytes(data)
    info = inspect(clean, 100, 10**8, limits=LIMITS, repaired_out=tmp_path / "fixed.pdf")
    assert info.repaired and not info.tidied


def test_metadata_without_the_rdf_prefix_gets_its_title(tmp_path: Path) -> None:
    src = make_pdf(tmp_path / "in.pdf")
    xmp = (
        b'<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?>'
        b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF '
        b'xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        b'<rdf:Description about="" xmlns:xmp="http://ns.adobe.com/xap/1.0/">'
        b"<xmp:CreatorTool>Scanner</xmp:CreatorTool></rdf:Description>"
        b'</rdf:RDF></x:xmpmeta><?xpacket end="w"?>'
    )
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        pdf.Root.Metadata = pdf.make_stream(xmp, Type=Name.Metadata, Subtype=Name.XML)
        pdf.Root.Lang = String("en")
        pdf.save(src)
    with pikepdf.open(src) as pdf:
        assert tidy_xmp(pdf)
        assert b' about=""' not in pdf.Root.Metadata.read_bytes()
        assert not tidy_xmp(pdf)  # once is enough
    dst = tmp_path / "out.pdf"
    apply_settings_fixes(src, dst, "minutes.pdf", title="Public Services Committee")
    with pikepdf.open(dst) as pdf:
        data = pdf.Root.Metadata.read_bytes()
        assert b"Public Services Committee" in data and b' about=""' not in data


@pytest.mark.parametrize(
    ("head", "web"),
    [
        (b'<script async src="https://example.org/gtag.js"></script>\n<script>', True),
        (b"\xef\xbb\xbf<!DOCTYPE html><html>", True),
        (b"  <html lang='en'>", True),
        (b"<?xml version='1.0'?><svg/>", True),
        (b'<meta http-equiv="refresh" content="0">', True),
        (b"%PDF-1.7\n<html>", False),
        (b"Hello <body>", False),
        (b"PK\x03\x04", False),
    ],
)
def test_web_pages_saved_as_pdf_are_named(head: bytes, web: bool) -> None:
    assert looks_like_web_page(head) is web


def test_an_unclear_reading_order_is_one_item_for_the_page() -> None:
    from a11y_engine.structure.plan import Block, PagePlan, StructurePlan

    blocks = [
        Block(
            id=f"p1-b{i}",
            role="paragraph",
            bbox=(72, 700 - 20 * i, 500, 712 - 20 * i),
            text=f"Line {i}",
            needs_review=True,
            flags=["order_unclear"],
        )
        for i in range(5)
    ]
    blocks.append(
        Block(id="p1-b9", role="paragraph", bbox=(72, 100, 500, 112), text="x", needs_review=True)
    )
    plan = StructurePlan(pages=[PagePlan(index=0, width=612, height=792, blocks=blocks)])
    assert plan.open_items() == [
        "page 1: p1-b9 (paragraph) needs a check",
        "page 1: the reading order is not certain; check the order of its 5 block(s)",
    ]
    for b in blocks:
        b.confirmed = True
    assert plan.open_items() == []
