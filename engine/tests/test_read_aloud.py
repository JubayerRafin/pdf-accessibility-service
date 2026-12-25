"""The read-aloud view: the fixed file's tags in the order a screen reader reads them."""

from __future__ import annotations

from pathlib import Path

from a11y_engine.structure.readaloud import read_aloud
from tests.test_api import H, env, upload  # noqa: F401  (fixture)

SHOWCASE = Path(__file__).parents[2] / "docs" / "showcase" / "after"


def test_untagged_report_reads_in_order(env, report_pdf: Path) -> None:  # noqa: F811
    client, *_ = env
    key = upload(client, report_pdf.read_bytes())
    jid = client.post("/v1/jobs", json={"upload_key": key, "file_name": "report.pdf"}).json()["id"]
    assert client.get(f"/v1/review/jobs/{jid}/read-aloud").status_code == 401
    r = client.get(f"/v1/review/jobs/{jid}/read-aloud", headers=H)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["tagged"] and not body["truncated"]
    lines = [(x["kind"], x["text"]) for x in body["lines"]]
    texts = [t for _, t in lines]
    assert (
        texts.index("Annual Water Quality Report") < texts.index("Testing") < texts.index("Results")
    )
    assert ("H1", "Annual Water Quality Report") in lines
    assert any(k.startswith("H") and t == "Testing" for k, t in lines)
    items = [t for k, t in lines if k == "LI"]
    assert any("Run the tap" in t for t in items)
    fig = next(x for x in body["lines"] if x["kind"] == "Figure")
    assert fig["text"] == "Description needed" and fig["page"] == 0
    assert not any(t == "Riverside Water Board" for t in texts)  # footers are not read
    # after the reviewer writes a description, the view reads it
    plan = client.get(f"/v1/review/jobs/{jid}", headers=H).json()["plan"]
    fid = next(b["id"] for p in plan["pages"] for b in p["blocks"] if b["role"] == "figure")
    edit = {"blocks": [{"id": fid, "alt": "Bar chart of sites tested by month"}]}
    assert client.put(f"/v1/review/jobs/{jid}/plan", json=edit, headers=H).status_code == 200
    again = client.get(f"/v1/review/jobs/{jid}/read-aloud", headers=H).json()["lines"]
    assert any(x["text"] == "Bar chart of sites tested by month" for x in again)


def test_repaired_letter_and_odd_characters() -> None:
    letter = read_aloud(SHOWCASE / "Clerk-Initial-Unique-ID.pdf")
    kinds = {x["kind"] for x in letter["lines"]}
    assert {"P", "H1", "Figure"} <= kinds
    assert any(x["empty"] for x in letter["lines"])  # empty paragraphs are shown as such
    agenda = read_aloud(SHOWCASE / "CDTF-agenda-December-3-2026.pdf")
    odd = [x for x in agenda["lines"] if x["odd"]]
    # Word's Calibri "ti" ligature: "Legislative" comes out with a character a reader can't say
    assert odd and any("Legisla" in x["text"] for x in odd)
    assert read_aloud(SHOWCASE / "Clerk-Initial-Unique-ID.pdf", max_lines=5)["truncated"]


def test_untagged_file_reads_nothing(tmp_path: Path) -> None:
    from tests.conftest import make_pdf

    out = read_aloud(make_pdf(tmp_path / "blank.pdf"))
    assert out == {"lines": [], "truncated": False, "tagged": False}


def test_words_at_line_ends_are_not_joined(tmp_path: Path) -> None:
    """Regression: "Machine Learning" / "Retrieval" on two lines read "LearningRetrieval"."""
    from a11y_engine.structure.content import read_pages
    from a11y_engine.structure.layout import analyse
    from a11y_engine.structure.writer import write_tagged
    from tests.conftest import make_text_pdf

    src = make_text_pdf(
        tmp_path / "in.pdf",
        [
            [
                (72, 700, 11, "Data pipelines and machine learning"),
                (72, 687, 11, "retrieval systems with a long-"),
                (72, 674, 11, "term plan for H"),
                (72 + 72.7, 671, 7, "2"),
                (72 + 76.6, 674, 11, "O"),
            ]
        ],
    )
    out = tmp_path / "out.pdf"
    write_tagged(src, out, analyse(read_pages(src)))
    text = " ".join(x["text"] for x in read_aloud(out)["lines"])
    assert "learning retrieval systems" in text
    assert "long-term" in text  # a word cut by a hyphen stays one word
    assert "H2O" in text  # small lowered letters are not a new word
