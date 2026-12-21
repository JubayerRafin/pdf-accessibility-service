# 9. A structure plan, a tag writer that only adds, and a proof of zero visual change

Date: 2026-12-20 · Status: accepted

**Decision.**
- **Plan** (`structure/plan.py`): blocks with a role (heading, paragraph, list item, caption, figure,
  artifact), heading level, reading order, alt text and review flags, plus the operators each block owns. The
  plan is the one source of truth for Claude, the reviewer and the writer. Reviewers change roles, levels, order
  and alt text; they cannot change which operators a block owns, so no edit can move or drop content.
- **Writer** (`structure/writer.py`, pikepdf): wraps existing operators in marked content (an MCID for real
  content, `/Artifact` for decoration, with `/Pagination` for headers, footers and page numbers), builds the tag
  tree (Document, H1–H6, P, L/LI/Lbl/LBody, Figure with Alt and BBox, Link and Annot with OBJR), the parent tree
  and bookmarks from headings. Sequences never straddle a text object, a path or the file's own marked content.
  Files that already have tags are left to a later phase.
- **Proof** (`structure/verify.py`, `pdf/integrity.py`): per page, the drawing operators with marked content
  removed must equal the original's, and PDFium renderings must be pixel-identical. Text must be identical,
  except where the font step added Unicode maps (then extraction improves, and no page may lose its text).
- **Fonts** (`pdf/fonts.py`): ToUnicode maps built only from what the file states (an explicit encoding or the
  embedded Type 1 program, via the Adobe Glyph List and a small table of TeX math names), CIDToGIDMap
  `/Identity` written down where the spec already implies it, incomplete CIDSet removed. One guess is allowed and
  checked: glyphs named only by number ("G36", MSTT31 fonts) are read through the TrueType standard glyph
  order, and the maps are kept only when the text then reads as words (ADR 15, update of 2026-12-21). Non-embedded fonts are
  not touched, because embedding a substitute would change the look.
- **PDF/UA identifier** (`pdf/uaid.py`): added only when veraPDF finds no other machine-checkable failure,
  then checked again. This is a statement about veraPDF's rules, never a claim of compliance.

**Consequences.** A reviewed plan can be written again at any time from the untouched original. Every
output carries its own evidence (operators, pixels, text, veraPDF before and after).
