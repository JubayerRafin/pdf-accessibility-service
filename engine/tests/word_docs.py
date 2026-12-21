"""Small Word files for tests, written from XML so each problem is exactly where we put it."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from PIL import Image

W_NS = (
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
    'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"'
)

STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:docDefaults><w:rPrDefault><w:rPr>
<w:rFonts w:ascii="Liberation Serif" w:hAnsi="Liberation Serif"/>
<w:sz w:val="22"/>{lang}</w:rPr></w:rPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:default="1"
 w:styleId="Normal"><w:name w:val="Normal"/></w:style>
<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/>
<w:rPr><w:sz w:val="56"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading1">
<w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>
<w:pPr><w:outlineLvl w:val="0"/></w:pPr><w:rPr><w:b/><w:sz w:val="32"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading2">
<w:name w:val="heading 2"/><w:basedOn w:val="Normal"/>
<w:pPr><w:outlineLvl w:val="1"/></w:pPr><w:rPr><w:b/><w:sz w:val="28"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading3">
<w:name w:val="heading 3"/><w:basedOn w:val="Normal"/>
<w:pPr><w:outlineLvl w:val="2"/></w:pPr><w:rPr><w:b/><w:sz w:val="24"/></w:rPr></w:style>
<w:style w:type="table" w:styleId="TableGrid"><w:name w:val="Table Grid"/></w:style>
</w:styles>"""

LOREM = (
    "The city council met on Tuesday to discuss the budget for the coming year and the plans "
    "for the new library. Members of the public were invited to speak about the parks, the "
    "roads and the services that matter to them."
)


def p(
    text: str,
    style: str = "",
    bold: bool = False,
    size: int = 0,
    ppr: str = "",
    color: str = "",
    shade: str = "",
) -> str:
    props = f'<w:pStyle w:val="{style}"/>' if style else ""
    rpr = ("<w:b/>" if bold else "") + (f'<w:color w:val="{color}"/>' if color else "")
    rpr += f'<w:sz w:val="{size}"/>' if size else ""
    rpr += f'<w:shd w:val="clear" w:color="auto" w:fill="{shade}"/>' if shade else ""
    run = f'<w:r><w:rPr>{rpr}</w:rPr><w:t xml:space="preserve">{text}</w:t></w:r>' if text else ""
    return f"<w:p><w:pPr>{props}{ppr}</w:pPr>{run}</w:p>"


def picture(
    rid: str = "rIdImg1", n: int = 1, alt: str = "", anchor: bool = False, decorative: bool = False
) -> str:
    deco = (
        '<a:extLst><a:ext uri="{C183D7F6-B498-43B3-948B-1728B52AA6E4}">'
        '<adec:decorative xmlns:adec="http://schemas.microsoft.com/office/drawing/2017/decorative" '
        'val="1"/></a:ext></a:extLst>'
        if decorative
        else ""
    )
    kind = "anchor" if anchor else "inline"
    pos = (
        '<wp:simplePos x="0" y="0"/><wp:positionH relativeFrom="column"><wp:posOffset>0'
        '</wp:posOffset></wp:positionH><wp:positionV relativeFrom="paragraph"><wp:posOffset>0'
        "</wp:posOffset></wp:positionV>"
        if anchor
        else ""
    )
    anchor_attrs = (
        ' simplePos="0" relativeHeight="1" behindDoc="0" locked="0" layoutInCell="1" '
        'allowOverlap="1"'
        if anchor
        else ""
    )
    wrap = '<wp:wrapSquare wrapText="bothSides"/>' if anchor else ""
    return (
        f'<w:p><w:r><w:drawing><wp:{kind}{anchor_attrs}>{pos}<wp:extent cx="1905000" cy="952500"/>'
        f"{wrap}"
        f'<wp:docPr id="{n}" name="Picture {n}" descr="{alt}">{deco}</wp:docPr>'
        '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        f'<pic:pic><pic:nvPicPr><pic:cNvPr id="{n}" name="Picture {n}"/><pic:cNvPicPr/>'
        f'</pic:nvPicPr><pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/>'
        "</a:stretch></pic:blipFill>"
        '<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="1905000" cy="952500"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic>'
        f"</a:graphicData></a:graphic></wp:{kind}></w:drawing></w:r></w:p>"
    )


def table(
    rows: list[list[str]], header: bool = False, bold_first: bool = False, merged: bool = False
) -> str:
    out = [
        '<w:tbl><w:tblPr><w:tblStyle w:val="TableGrid"/><w:tblW w:w="0" w:type="auto"/>'
        "</w:tblPr><w:tblGrid>"
    ]
    out += ['<w:gridCol w:w="2000"/>' for _ in rows[0]]
    out.append("</w:tblGrid>")
    for i, row in enumerate(rows):
        out.append("<w:tr>")
        if i == 0 and header:
            out.append("<w:trPr><w:tblHeader/></w:trPr>")
        for j, cell in enumerate(row):
            span = '<w:gridSpan w:val="2"/>' if merged and i == 1 and j == 0 else ""
            out.append(f"<w:tc><w:tcPr>{span}</w:tcPr>{p(cell, bold=bold_first and i == 0)}</w:tc>")
            if span:
                break
        out.append("</w:tr>")
    out.append("</w:tbl>")
    return "".join(out)


def link(text: str, rid: str = "rIdLink1") -> str:
    return f'<w:p><w:hyperlink r:id="{rid}"><w:r><w:t>{text}</w:t></w:r></w:hyperlink></w:p>'


def png(color: tuple[int, int, int] = (200, 40, 40)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (120, 60), color).save(out, "PNG")
    return out.getvalue()


def make_docx(
    path: Path,
    body: str,
    title: str | None = None,
    lang: str | None = "en-US",
    images: int = 1,
    extra_parts: dict[str, bytes] | None = None,
    content_types_extra: str = "",
) -> Path:
    lang_xml = f'<w:lang w:val="{lang}"/>' if lang else ""
    core_title = f"<dc:title>{title}</dc:title>" if title is not None else ""
    rels = "".join(
        f'<Relationship Id="rIdImg{i}" Type="http://schemas.openxmlformats.org/officeDocument/'
        f'2006/relationships/image" Target="media/image{i}.png"/>'
        for i in range(1, images + 1)
    )
    rels += (
        '<Relationship Id="rIdLink1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
        'relationships/hyperlink" Target="https://example.org/a" TargetMode="External"/>'
        '<Relationship Id="rIdStyles" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
        'relationships/styles" Target="styles.xml"/>'
    )
    parts = {
        "[Content_Types].xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
            'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
            '<Default Extension="png" ContentType="image/png"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-'
            'officedocument.wordprocessingml.document.main+xml"/>'
            '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-'
            'officedocument.wordprocessingml.styles+xml"/>'
            '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-'
            f'package.core-properties+xml"/>{content_types_extra}</Types>'
        ).encode(),
        "_rels/.rels": (
            b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            b'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
            b'relationships/officeDocument" Target="word/document.xml"/>'
            b'<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/'
            b'relationships/metadata/core-properties" Target="docProps/core.xml"/>'
            b"</Relationships>"
        ),
        "docProps/core.xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/'
            'core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f"{core_title}</cp:coreProperties>"
        ).encode(),
        "word/_rels/document.xml.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f"{rels}</Relationships>"
        ).encode(),
        "word/styles.xml": STYLES.replace("{lang}", lang_xml).encode(),
        "word/document.xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f"<w:document {W_NS}><w:body>{body}"
            '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="1440" w:right="1440" '
            'w:bottom="1440" w:left="1440" w:header="720" w:footer="720" w:gutter="0"/></w:sectPr>'
            "</w:body></w:document>"
        ).encode(),
    }
    for i in range(1, images + 1):
        parts[f"word/media/image{i}.png"] = png((40 * i % 255, 80, 160))
    parts.update(extra_parts or {})
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in parts.items():
            zf.writestr(name, data)
    return path


def messy_docx(path: Path) -> Path:
    """One of each common problem."""
    body = "".join(
        [
            p("Annual Report 2026", size=40, bold=True),
            p(LOREM),
            p("Budget Overview", bold=True, size=28),
            p(LOREM),
            picture(),
            p("Details", style="Heading3"),
            p(LOREM),
            table([["Item", "Cost"], ["Books", "1200"], ["Chairs", "300"]], bold_first=True),
            link("click here"),
            p("Faint note in light grey text on white paper.", color="BBBBBB"),
        ]
    )
    return make_docx(path, body, title=None, lang=None)
