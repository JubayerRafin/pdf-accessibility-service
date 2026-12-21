"""Hostile and malformed PDFs, made on the fly for the safety tests and the hostile-file evaluation.

Every file here is small on disk (at most a few MB) but is built to hurt a reader that trusts it:
streams that inflate to gigabytes, objects nested thousands deep, pages the size of a city,
loops in the page tree, scripts that run on open, files inside the file, and broken cross-reference
tables. Nothing here runs anything: the scripts are inert text that no part of the engine executes.
"""

from __future__ import annotations

import zlib
from collections.abc import Callable
from pathlib import Path

import pikepdf

# --- helpers -------------------------------------------------------------------------------------


def _deflate_zeros(n_bytes: int, chunk: int = 16 * 1024 * 1024) -> bytes:
    """`n_bytes` of zeros, deflated at maximum level (about 1000:1)."""
    comp = zlib.compressobj(9)
    zeros = b"\0" * min(chunk, n_bytes)
    out = []
    left = n_bytes
    while left > 0:
        take = min(left, len(zeros))
        out.append(comp.compress(zeros[:take]))
        left -= take
    out.append(comp.flush())
    return b"".join(out)


def _deflate_repeat(unit: bytes, times: int) -> bytes:
    comp = zlib.compressobj(9)
    out = []
    block = unit * max(1, (1024 * 1024) // len(unit))
    per = len(block) // len(unit)
    left = times
    while left > 0:
        k = min(left, per)
        out.append(comp.compress(block[: k * len(unit)]))
        left -= k
    out.append(comp.flush())
    return b"".join(out)


def _text_page(pdf: pikepdf.Pdf, text: str = "Hello") -> pikepdf.Page:
    font = pdf.make_indirect(
        pikepdf.Dictionary(
            Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica
        )
    )
    content = f"BT /F1 24 Tf 72 720 Td ({text}) Tj ET".encode()
    page = pikepdf.Page(
        pikepdf.Dictionary(
            Type=pikepdf.Name.Page,
            MediaBox=[0, 0, 612, 792],
            Resources=pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font)),
            Contents=pdf.make_stream(content),
        )
    )
    pdf.pages.append(page)
    return pdf.pages[-1]


def _save(pdf: pikepdf.Pdf, path: Path, **kw: object) -> Path:
    pdf.save(path, **kw)  # type: ignore[arg-type]
    return path


# --- the files -----------------------------------------------------------------------------------


def flate_bomb(path: Path, inflated_mb: int = 2048) -> Path:
    """A page whose content stream inflates to `inflated_mb` MB of zeros (about 2 MB on disk)."""
    pdf = pikepdf.new()
    page = _text_page(pdf)
    bomb = pdf.make_stream(b"")
    bomb.write(_deflate_zeros(inflated_mb * 1024 * 1024), filter=pikepdf.Name.FlateDecode)
    page.obj.Contents = pikepdf.Array([page.obj.Contents, bomb])
    return _save(pdf, path)


def operator_flood(path: Path, ops_millions: int = 40) -> Path:
    """A content stream with tens of millions of drawing operators (a few MB on disk)."""
    pdf = pikepdf.new()
    page = _text_page(pdf)
    flood = pdf.make_stream(b"")
    flood.write(
        _deflate_repeat(b"0 0 m 1 1 l S\n", ops_millions * 1_000_000 // 3),
        filter=pikepdf.Name.FlateDecode,
    )
    page.obj.Contents = pikepdf.Array([page.obj.Contents, flood])
    return _save(pdf, path)


def image_bomb(path: Path, side: int = 60000) -> Path:
    """A `side` x `side` greyscale picture (3.6 GB decoded at the default size) in a tiny stream."""
    pdf = pikepdf.new()
    page = _text_page(pdf)
    img = pdf.make_stream(b"")
    img.write(_deflate_zeros(side * side), filter=pikepdf.Name.FlateDecode)
    img.Type = pikepdf.Name.XObject
    img.Subtype = pikepdf.Name.Image
    img.Width = side
    img.Height = side
    img.ColorSpace = pikepdf.Name.DeviceGray
    img.BitsPerComponent = 8
    page.obj.Resources.XObject = pikepdf.Dictionary(Im1=img)
    extra = pdf.make_stream(b"q 500 0 0 500 50 100 cm /Im1 Do Q")
    page.obj.Contents = pikepdf.Array([page.obj.Contents, extra])
    return _save(pdf, path)


def giant_page(path: Path) -> Path:
    """A page 14 400 inches square with UserUnit 75 (the largest the format allows, times 75)."""
    pdf = pikepdf.new()
    page = _text_page(pdf)
    page.obj.MediaBox = [0, 0, 1_036_800, 1_036_800]
    page.obj.UserUnit = 75
    return _save(pdf, path)


def deep_nesting(path: Path, depth: int = 100_000) -> Path:
    """An array nested `depth` deep in the page dictionary, written by hand (pikepdf won't)."""
    nested = b"[" * depth + b"]" * depth
    return _raw_pdf(path, page_extra=b"/Nest " + nested)


def deep_dict_nesting(path: Path, depth: int = 50_000) -> Path:
    nested = b"<</A " * depth + b"1" + b">>" * depth
    return _raw_pdf(path, page_extra=b"/Nest " + nested)


def page_tree_loop(path: Path) -> Path:
    """A Pages node that lists itself as its own kid."""
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [2 0 R 3 0 R] /Count 2 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>",
    ]
    return _write_objects(path, objs)


def xref_loop(path: Path) -> Path:
    """Two cross-reference sections whose /Prev point at each other."""
    body = b"%PDF-1.4\n"
    offsets = []
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>",
    ]
    for i, o in enumerate(objs, 1):
        offsets.append(len(body))
        body += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    xref1 = len(body)
    table = b"xref\n0 4\n0000000000 65535 f \n" + b"".join(
        f"{o:010d} 00000 n \n".encode() for o in offsets
    )
    # this section's /Prev points at the next one, and the next one's back at this
    xref2 = xref1 + len(table) + len(b"trailer\n<< /Size 4 /Root 1 0 R /Prev 0000000000 >>\n")
    body += table + f"trailer\n<< /Size 4 /Root 1 0 R /Prev {xref2:010d} >>\n".encode()
    body += table + f"trailer\n<< /Size 4 /Root 1 0 R /Prev {xref1:010d} >>\n".encode()
    body += f"startxref\n{xref2}\n%%EOF\n".encode()
    path.write_bytes(body)
    return path


def many_objects(path: Path, count: int = 1_500_000) -> Path:
    """A valid one-page file that carries `count` unused objects in object streams."""
    pdf = pikepdf.new()
    _text_page(pdf)
    arr = pikepdf.Array()
    for i in range(count):
        arr.append(pdf.make_indirect(pikepdf.Dictionary(N=i)))
    pdf.Root.Junk = arr
    return _save(pdf, path, object_stream_mode=pikepdf.ObjectStreamMode.generate)


def form_xobject_loop(path: Path) -> Path:
    """A form XObject that draws itself, forever."""
    pdf = pikepdf.new()
    page = _text_page(pdf)
    form = pdf.make_stream(b"/Fm1 Do")
    form.Type = pikepdf.Name.XObject
    form.Subtype = pikepdf.Name.Form
    form.BBox = [0, 0, 100, 100]
    form.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(Fm1=form))
    page.obj.Resources.XObject = pikepdf.Dictionary(Fm1=form)
    page.obj.Contents = pikepdf.Array([page.obj.Contents, pdf.make_stream(b"/Fm1 Do")])
    return _save(pdf, path)


def active_content(path: Path) -> Path:
    """Inert examples of every kind of active content: open action script, page and field scripts,
    a launch action, a file inside the file, rich media and an XFA form."""
    pdf = pikepdf.new()
    page = _text_page(pdf)
    js = pikepdf.Dictionary(S=pikepdf.Name.JavaScript, JS=pikepdf.String("app.alert('test');"))
    pdf.Root.OpenAction = js
    pdf.Root.Names = pikepdf.Dictionary(
        JavaScript=pikepdf.Dictionary(Names=[pikepdf.String("a"), pdf.make_indirect(js)]),
        EmbeddedFiles=pikepdf.Dictionary(
            Names=[
                pikepdf.String("note.txt"),
                pikepdf.Dictionary(
                    Type=pikepdf.Name.Filespec,
                    F=pikepdf.String("note.txt"),
                    EF=pikepdf.Dictionary(F=pdf.make_stream(b"inert")),
                ),
            ]
        ),
    )
    page.obj.AA = pikepdf.Dictionary(
        O=pikepdf.Dictionary(S=pikepdf.Name.Launch, F=pikepdf.String("calc.exe"))
    )
    pdf.Root.AcroForm = pikepdf.Dictionary(Fields=[], XFA=pdf.make_stream(b"<xdp/>"))
    return _save(pdf, path)


def user_password(path: Path) -> Path:
    pdf = pikepdf.new()
    _text_page(pdf)
    return _save(pdf, path, encryption=pikepdf.Encryption(user="secret", owner="owner"))


def owner_password_only(path: Path) -> Path:
    """Opens without a password; the owner password only restricts printing and copying."""
    pdf = pikepdf.new()
    _text_page(pdf)
    return _save(
        pdf,
        path,
        encryption=pikepdf.Encryption(
            user="", owner="owner", allow=pikepdf.Permissions(extract=False, print_highres=False)
        ),
    )


def truncated(path: Path) -> Path:
    pdf = pikepdf.new()
    _text_page(pdf, "Truncated")
    _save(pdf, path)
    data = path.read_bytes()
    path.write_bytes(data[: len(data) // 2])
    return path


def garbage_after_header(path: Path) -> Path:
    path.write_bytes(b"%PDF-1.7\n" + bytes(range(256)) * 400)
    return path


def polyglot_html(path: Path) -> Path:
    """Starts as HTML with a script, carries a PDF header further in (the engine sniffs 1 KB)."""
    pdf = pikepdf.new()
    _text_page(pdf)
    _save(pdf, path)
    path.write_bytes(b"<html><script>alert(1)</script>" + path.read_bytes())
    return path


# --- raw writers ---------------------------------------------------------------------------------


def _write_objects(path: Path, objs: list[bytes]) -> Path:
    body = b"%PDF-1.4\n"
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(body))
        body += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(body)
    body += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    body += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    body += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(body)
    return path


def _raw_pdf(path: Path, page_extra: bytes) -> Path:
    content = b"BT /F1 24 Tf 72 720 Td (Hello) Tj ET"
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> " + page_extra + b" >>",
        f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    return _write_objects(path, objs)


# Name -> maker. The evaluation runs all of them; the tests pick by name.
HOSTILE: dict[str, Callable[[Path], Path]] = {
    "flate-bomb": flate_bomb,
    "operator-flood": operator_flood,
    "image-bomb": image_bomb,
    "giant-page": giant_page,
    "deep-array-nesting": deep_nesting,
    "deep-dict-nesting": deep_dict_nesting,
    "page-tree-loop": page_tree_loop,
    "xref-loop": xref_loop,
    "many-objects": many_objects,
    "form-xobject-loop": form_xobject_loop,
    "active-content": active_content,
    "user-password": user_password,
    "owner-password-only": owner_password_only,
    "truncated": truncated,
    "garbage-after-header": garbage_after_header,
    "html-polyglot": polyglot_html,
}
