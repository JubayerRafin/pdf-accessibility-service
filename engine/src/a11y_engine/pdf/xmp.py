"""Tidy an XMP packet before writing to it.

Some scanners (a Xerox AltaLink, in the second pilot) write `<rdf:Description about="">`,
the attribute without its `rdf:` prefix, from an early RDF draft. pikepdf then writes
dc:title into that description, and veraPDF does not find it, so PDF/UA rule 7.1-9 (the
title must be in the metadata) keeps failing although the title is there.
"""

from __future__ import annotations

import re

import pikepdf

_DESCRIPTION = re.compile(rb"<rdf:Description\b[^>]*>", re.S)
_BARE_ABOUT = re.compile(rb"(\s)about=(\"[^\"]*\"|'[^']*')")


def _fix_tag(m: re.Match[bytes]) -> bytes:
    tag = m.group(0)
    if b"rdf:about=" in tag:
        return _BARE_ABOUT.sub(b"", tag)
    return _BARE_ABOUT.sub(rb"\1rdf:about=\2", tag)


def tidy_xmp(pdf: pikepdf.Pdf) -> bool:
    """Give every rdf:Description a prefixed rdf:about. True when the packet changed."""
    meta = pdf.Root.get("/Metadata")
    if not isinstance(meta, pikepdf.Stream):
        return False
    try:
        data = meta.read_bytes()
    except pikepdf.PdfError:
        return False
    fixed = _DESCRIPTION.sub(_fix_tag, data)
    if fixed == data:
        return False
    meta.write(fixed)
    return True
