"""Splitting a block the engine joined: a bold line left inside the paragraph below it."""

from pathlib import Path

import pikepdf
import pytest

from a11y_engine.review import (
    BlockEdit,
    EditError,
    PlanEdits,
    TextLine,
    apply_edits,
    block_lines,
    split_block,
)
from a11y_engine.structure.content import read_pages
from a11y_engine.structure.layout import analyse
from a11y_engine.structure.plan import Block, StructurePlan
from a11y_engine.structure.readaloud import read_aloud
from a11y_engine.structure.verify import drawing_equivalent, visual_diff
from a11y_engine.structure.writer import write_tagged
from tests.conftest import make_text_pdf
from tests.test_api import H, _job, env  # noqa: F401  (env is a fixture)

HEAD = "Working Groups"
REST = ["Updates may include reports on formal and informal", "efforts across the whole branch."]


@pytest.fixture
def joined_pdf(tmp_path: Path) -> Path:
    """The heading is the same size and weight as the text under it, so it is read as one block."""
    return make_text_pdf(
        tmp_path / "joined.pdf",
        [
            [
                (72, 720, 20, "Public Meeting", True),
                (72, 660, 11, HEAD),
                (72, 646, 11, REST[0]),
                (72, 632, 11, REST[1]),
                (72, 580, 11, "A paragraph that comes after the others on the page."),
            ]
        ],
    )


def _joined(plan: StructurePlan) -> Block:
    return next(b for b in plan.blocks() if b.text.startswith(HEAD))


def test_split_makes_a_heading_and_keeps_every_word(joined_pdf: Path, settings) -> None:  # type: ignore[no-untyped-def]
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    plan = analyse(read_pages(joined_pdf))
    b = _joined(plan)
    assert REST[1] in b.text  # the engine joined all three lines
    lines = block_lines(joined_pdf, settings, 0, b.ops)
    assert [ln.text for ln in lines] == [HEAD, *REST]

    new = split_block(plan, b.id, lines, 1, "heading")
    page = new.pages[0]
    at = page.order.index(b.id)
    head = page.block(page.order[at - 1])
    rest = page.block(b.id)
    assert head is not None and rest is not None
    assert (head.role, head.level, head.text) == ("heading", 2, HEAD)
    assert (rest.role, rest.text) == ("paragraph", " ".join(REST))
    assert sorted(head.ops + rest.ops) == sorted(b.ops) and not set(head.ops) & set(rest.ops)
    assert head.bbox[1] >= rest.bbox[3] - 3  # the boxes on screen don't cover each other
    assert _joined(plan).ops == b.ops  # the old plan is untouched

    out = joined_pdf.with_name("split.pdf")
    write_tagged(joined_pdf, out, new)
    assert drawing_equivalent(joined_pdf, out) == [] and visual_diff(joined_pdf, out) == []
    said = [(x["kind"], x["text"]) for x in read_aloud(out)["lines"]]
    assert said[1] == ("H2", HEAD)
    assert (said[2][0], said[2][1].replace(" ", "")) == ("P", "".join(REST).replace(" ", ""))


def test_join_undoes_a_split(joined_pdf: Path, settings) -> None:  # type: ignore[no-untyped-def]
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    plan = analyse(read_pages(joined_pdf))
    b = _joined(plan)
    lines = block_lines(joined_pdf, settings, 0, b.ops)
    once = split_block(plan, b.id, lines, 2, "paragraph")
    top = next(x for x in once.blocks() if x.split_from)
    twice = split_block(once, top.id, lines[:2], 1, "heading")
    assert len({x.id for x in twice.blocks()}) == len(plan.blocks()) + 2
    # joining the middle piece first still leaves the first piece something to join
    back = apply_edits(twice, PlanEdits(join=[top.id]))
    last = next(x for x in back.blocks() if x.split_from)
    back = apply_edits(back, PlanEdits(join=[last.id]))
    now = back.pages[0].block(b.id)
    assert now is not None
    assert (now.ops, now.text, now.bbox) == (b.ops, b.text, b.bbox)
    assert back.pages[0].order == plan.pages[0].order
    with pytest.raises(EditError):
        apply_edits(plan, PlanEdits(join=[b.id]))


def test_split_is_refused_when_text_could_be_lost(joined_pdf: Path) -> None:
    plan = analyse(read_pages(joined_pdf))
    b = _joined(plan)
    box = b.bbox
    good = [TextLine(text=str(op), ops=[op], bbox=box) for op in b.ops]
    for after in (0, len(good)):
        with pytest.raises(EditError):
            split_block(plan, b.id, good, after, "heading")
    # one drawing operator holds the end of line 1 and the start of line 2
    shared = [
        TextLine(text="a", ops=b.ops[:2], bbox=box),
        TextLine(text="b", ops=b.ops[1:], bbox=box),
    ]
    with pytest.raises(EditError, match="one piece"):
        split_block(plan, b.id, shared, 1, "heading")
    with pytest.raises(EditError, match="unknown"):
        split_block(plan, "nope", good, 1, "heading")
    art = apply_edits(plan, PlanEdits(blocks=[BlockEdit(id=b.id, role="artifact")]))
    with pytest.raises(EditError, match="only text"):
        split_block(art, b.id, good, 1, "heading")


def test_operators_without_a_line_stay_in_one_part(joined_pdf: Path) -> None:
    """Spaces and drawings belong to no line of words; they still go to exactly one part."""
    plan = analyse(read_pages(joined_pdf))
    b = _joined(plan)
    first, middle, last = b.ops
    lines = [
        TextLine(text="a", ops=[first], bbox=b.bbox),
        TextLine(text="c", ops=[last], bbox=b.bbox),
    ]
    new = split_block(plan, b.id, lines, 1, "heading")
    top = next(x for x in new.blocks() if x.split_from)
    rest = new.pages[0].block(b.id)
    assert rest is not None and top.ops == [first, middle] and rest.ops == [last]


def test_split_and_join_through_the_api(env, joined_pdf: Path) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    client, _, storage = env
    jid = _job(client, joined_pdf)
    base = f"/v1/review/jobs/{jid}"
    plan = client.get(base, headers=H).json()["plan"]
    bid = next(b["id"] for b in plan["pages"][0]["blocks"] if b["text"].startswith(HEAD))

    assert client.get(f"{base}/blocks/{bid}/lines").status_code == 401
    assert client.get(f"{base}/blocks/zz/lines", headers=H).status_code == 404
    lines = client.get(f"{base}/blocks/{bid}/lines", headers=H).json()["lines"]
    assert lines == [
        {"text": HEAD, "can_split_after": True},
        {"text": REST[0], "can_split_after": True},
        {"text": REST[1], "can_split_after": False},
    ]
    body = {"block": bid, "after": 1, "role": "heading"}
    assert client.post(f"{base}/split", json=body).status_code == 401
    assert client.post(f"{base}/split", json={**body, "after": 3}, headers=H).status_code == 422
    r = client.post(f"{base}/split", json=body, headers=H)
    assert r.status_code == 200, r.text
    top = next(b for b in r.json()["plan"]["pages"][0]["blocks"] if b["split_from"] == bid)
    assert top["role"] == "heading" and r.json()["verapdf_after"]["failed_rules"] == 0
    with pikepdf.open(storage.path(f"outputs/{jid.replace('-', '')}.pdf")) as pdf:
        kinds = [str(k.S) for k in pdf.Root.StructTreeRoot.K[0].K]
    assert kinds == ["/H1", "/H2", "/P", "/P"]

    r = client.put(f"{base}/plan", json={"join": [top["id"]]}, headers=H)
    assert r.status_code == 200, r.text
    assert len(r.json()["plan"]["pages"][0]["blocks"]) == len(plan["pages"][0]["blocks"])
    client.post(f"/v1/jobs/{jid}/review", json={"approved": False, "reviewer": "J"}, headers=H)
    assert client.post(f"{base}/split", json=body, headers=H).status_code == 409
