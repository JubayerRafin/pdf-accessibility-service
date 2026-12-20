"""AI picture descriptions with a mocked API: the prompt, the answers, the caps, the review.

No test here needs ANTHROPIC_API_KEY or network access.
"""

import json
from pathlib import Path
from types import SimpleNamespace

import pikepdf
import pytest

from a11y_engine.config import Settings
from a11y_engine.llm.client import JudgmentClient
from a11y_engine.pipeline import JobContext, StageStatus
from a11y_engine.pipeline.stages import JudgmentStage, LayoutStage, StructureStage
from a11y_engine.review import BlockEdit, PlanEdits, apply_edits
from a11y_engine.structure.content import read_pages
from a11y_engine.structure.judgment import ALT_INSTRUCTIONS, JudgmentReport, _Drafter, run_judgment
from a11y_engine.structure.layout import analyse
from a11y_engine.structure.plan import PLACEHOLDER_ALT, full_alt
from a11y_engine.structure.retag import RepairPlan, assess, repair
from a11y_engine.structure.tree import read_tree
from a11y_engine.structure.writer import write_tagged
from tests.conftest import make_text_pdf
from tests.test_retag import make_tagged


@pytest.fixture(autouse=True)
def _own_data_dir(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("A11Y_DATA_DIR", str(tmp_path / "var"))


def answer(**kw) -> dict:
    base = {
        "image_type": "photo",
        "decorative": False,
        "alt_text": "Technician filling a sample bottle at a river tap",
        "long_description": "",
        "text_in_image": "",
        "confidence": "high",
        "reviewer_note": "",
    }
    return base | kw


class Fake:
    """Answers alt text calls with `alt` and reading-order calls with an OK."""

    def __init__(self, alt: dict, usage: tuple[int, int] = (2000, 300)) -> None:
        self.alt, self.usage = alt, usage
        self.calls: list[dict] = []

    def create(self, **kw):
        self.calls.append(kw)
        body = (
            {"order_ok": True, "problem_block_ids": [], "reason": "ok"}
            if "reading order" in kw["system"]
            else self.alt
        )
        return SimpleNamespace(
            model=kw["model"],
            stop_reason="end_turn",
            usage=SimpleNamespace(input_tokens=self.usage[0], output_tokens=self.usage[1]),
            content=[SimpleNamespace(type="text", text=json.dumps(body))],
        )


def jc_for(alt: dict, **settings) -> tuple[JudgmentClient, Fake]:
    f = Fake(alt)
    fake = SimpleNamespace(messages=f, beta=SimpleNamespace(messages=f))
    s = Settings(claude_fallbacks=False, **settings)
    return JudgmentClient(s, client=fake), f


def alt_calls(f: Fake) -> list[dict]:
    return [c for c in f.calls if "alternative text" in c["system"]]


def figure(plan):
    return next(b for b in plan.blocks() if b.role == "figure")


# --- the prompt ------------------------------------------------------------------------


def test_prompt_follows_alt_text_practice() -> None:
    p = ALT_INSTRUCTIONS
    for must in ("decorative", "Logo", "word for word", "Chart", "long_description", "250"):
        assert must in p
    assert "never guess anyone's identity" in p
    assert 'Do not start with "Image of"' in p


def test_page_context_goes_with_the_picture(report_pdf: Path) -> None:
    plan = analyse(read_pages(report_pdf))
    jc, f = jc_for(answer())
    run_judgment(jc, plan, report_pdf, order_below=-2)
    text = alt_calls(f)[0]["messages"][0]["content"][-1]["text"]
    assert "Document title: Annual Water Quality Report" in text
    assert "Section heading: What you can do" in text
    assert "Caption: Figure 1. Sites tested by month." in text
    assert "Text before the picture:" in text and "aerator" in text
    assert "Picture size: about" in text
    assert text.startswith("<document>")  # still wrapped as data


# --- answers ---------------------------------------------------------------------------


def test_chart_keeps_its_long_description_and_writes_both(report_pdf: Path, tmp_path) -> None:
    plan = analyse(read_pages(report_pdf))
    long = "Months on the x axis, sites on the y axis. All twelve months show 40 sites."
    jc, _ = jc_for(
        answer(image_type="chart", alt_text="Bar chart of sites tested", long_description=long)
    )
    rep = run_judgment(jc, plan, report_pdf, order_below=-2)
    fig = figure(plan)
    assert fig.alt == "Bar chart of sites tested" and fig.alt_long == long
    assert fig.alt_kind == "chart" and fig.alt_source == "claude" and fig.needs_review
    assert rep.long_descriptions == 1
    out = write_tagged(report_pdf, tmp_path / "out.pdf", plan)
    assert out.pages == 2
    alts = [e.alt for e in read_tree(tmp_path / "out.pdf").elements if e.std == "Figure"]
    assert alts == [full_alt(fig)] and alts[0].endswith("show 40 sites.")


def test_photo_drops_a_long_description(report_pdf: Path) -> None:
    plan = analyse(read_pages(report_pdf))
    jc, _ = jc_for(answer(long_description="A long story nobody asked for."))
    run_judgment(jc, plan, report_pdf, order_below=-2)
    assert figure(plan).alt_long == ""


def test_picture_of_text_uses_the_words(report_pdf: Path) -> None:
    plan = analyse(read_pages(report_pdf))
    jc, _ = jc_for(answer(image_type="text_image", alt_text="", text_in_image="Boil water notice"))
    run_judgment(jc, plan, report_pdf, order_below=-2)
    assert figure(plan).alt == "Boil water notice"


def test_decorative_draft_becomes_an_artifact_and_asks_for_a_check(
    report_pdf: Path, tmp_path: Path
) -> None:
    plan = analyse(read_pages(report_pdf))
    jc, _ = jc_for(answer(image_type="decorative", decorative=True, alt_text=""))
    rep = run_judgment(jc, plan, report_pdf, order_below=-2)
    fig = figure(plan)
    assert "decorative" in fig.flags and rep.marked_decorative == 1
    items = plan.open_items()
    assert any("marked as decoration by an AI draft" in i for i in items)
    assert not any("has no description" in i for i in items)
    write_tagged(report_pdf, tmp_path / "out.pdf", plan)
    assert not [e for e in read_tree(tmp_path / "out.pdf").elements if e.std == "Figure"]
    # the reviewer agrees: nothing left open for that picture
    done = apply_edits(plan, PlanEdits(blocks=[BlockEdit(id=fig.id, confirmed=True)]))
    assert not any(fig.id in i and "decoration" in i for i in done.open_items())


def test_every_draft_waits_for_the_reviewer(report_pdf: Path) -> None:
    plan = analyse(read_pages(report_pdf))
    jc, _ = jc_for(answer(reviewer_note="the bottle label was hard to read", confidence="low"))
    run_judgment(jc, plan, report_pdf, order_below=-2)
    fig = figure(plan)
    assert "alt_low_confidence" in fig.flags
    items = plan.open_items()
    assert any("AI-drafted description to check (the bottle label" in i for i in items)
    edited = apply_edits(
        plan,
        PlanEdits(
            blocks=[BlockEdit(id=fig.id, alt="Staff member taking a water sample", confirmed=True)]
        ),
    )
    fig2 = figure(edited)
    assert fig2.alt_source == "reviewer"
    assert not any(fig.id in i for i in edited.open_items())


def test_reviewer_can_edit_the_long_description(report_pdf: Path) -> None:
    plan = analyse(read_pages(report_pdf))
    jc, _ = jc_for(answer(image_type="chart", long_description="Draft values."))
    run_judgment(jc, plan, report_pdf, order_below=-2)
    fig = figure(plan)
    edited = apply_edits(
        plan, PlanEdits(blocks=[BlockEdit(id=fig.id, alt_long="Checked values.", confirmed=True)])
    )
    assert figure(edited).alt_long == "Checked values." and figure(edited).alt_source == "reviewer"
    dec = apply_edits(edited, PlanEdits(blocks=[BlockEdit(id=fig.id, decorative=True)]))
    assert figure(dec).alt_long == ""


def test_long_answers_are_cut_at_a_sentence() -> None:
    from a11y_engine.llm.schemas import AltTextDraft
    from a11y_engine.structure.judgment import _texts

    long = ("The line rises each year. " * 80).strip()
    ans = AltTextDraft.model_validate(answer(image_type="chart", long_description=long[:2000]))
    _, cut = _texts(ans)
    assert len(cut) <= 1500 and cut.endswith(".")


# --- money and failures ----------------------------------------------------------------


def _many_pictures(tmp_path: Path, n: int) -> Path:
    """n pictures on one page, each a different gray."""
    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(612, 792))
    xobjs = {}
    ops = []
    for i in range(n):
        img = pikepdf.Stream(pdf, bytes([(i * 40) % 256] * 16))
        img.Type, img.Subtype = pikepdf.Name.XObject, pikepdf.Name.Image
        img.Width, img.Height, img.BitsPerComponent = 4, 4, 8
        img.ColorSpace = pikepdf.Name.DeviceGray
        xobjs[f"/Im{i}"] = img
        y = 700 - i * 110
        ops.append(f"q 150 0 0 90 72 {y} cm /Im{i} Do Q")
    page.obj.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(xobjs))
    page.obj.Contents = pdf.make_stream("\n".join(ops).encode())
    out = tmp_path / "pics.pdf"
    pdf.save(out)
    return out


def test_file_cap_leaves_the_rest_for_the_reviewer(report_pdf: Path) -> None:
    plan = analyse(read_pages(report_pdf))
    jc, f = jc_for(answer(), claude_max_usd_per_file=0.01)
    rep = run_judgment(jc, plan, report_pdf, order_below=1.01)
    fig = figure(plan)
    assert f.calls == [] and rep.stopped == "file cap"
    assert fig.alt_source == "placeholder" and "alt_not_drafted_budget" in fig.flags
    assert any("has no description" in i for i in plan.open_items())
    assert rep.as_dict()["budget"]["cap_per_file_usd"] == 0.01


def test_cap_stops_midway_and_never_passes_it(tmp_path: Path) -> None:
    pdf = _many_pictures(tmp_path, 6)
    plan = analyse(read_pages(pdf))
    figs = [b for b in plan.blocks() if b.role == "figure"]
    assert len(figs) == 6
    # each call: estimate about $0.068, real cost $0.014; cap $0.10
    jc, f = jc_for(answer(), claude_max_usd_per_file=0.10)
    rep = run_judgment(jc, plan, pdf, order_below=-2)
    assert 0 < len(alt_calls(f)) < 6
    assert jc.budget.spent <= 0.10 and rep.stopped == "file cap"
    assert rep.alt_drafted + rep.not_drafted == 6


def test_the_same_picture_is_described_once(tmp_path: Path) -> None:
    # a logo at the same spot on every page
    pdf = make_text_pdf(
        tmp_path / "logo.pdf",
        [[(72, 720, 12, f"Page {i} text.")] for i in range(3)],
        images={i: [(72, 420, 300, 530)] for i in range(3)},
    )
    plan = analyse(read_pages(pdf))
    jc, f = jc_for(answer(image_type="logo", alt_text="Riverside Water Board logo"))
    rep = run_judgment(jc, plan, pdf, order_below=-2)
    assert len(alt_calls(f)) == 1 and rep.reused == 2 and rep.alt_drafted == 3


def test_tiny_pictures_are_not_sent(tmp_path: Path) -> None:
    pdf = make_text_pdf(
        tmp_path / "t.pdf",
        [[(72, 720, 12, "A page with a dot.")]],
        images={0: [(300, 400, 303, 403), (72, 420, 300, 530)]},
    )
    plan = analyse(read_pages(pdf))
    jc, f = jc_for(answer())
    rep = run_judgment(jc, plan, pdf, order_below=-2, min_pt=6)
    small = [b for b in plan.blocks() if "alt_not_drafted_small" in b.flags]
    assert len(alt_calls(f)) <= 1 and (small or rep.alt_drafted == 1)


def test_an_unavailable_api_stops_all_calls(report_pdf: Path) -> None:
    import anthropic
    import httpx2

    req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    exc = anthropic.AuthenticationError(
        "bad key", response=httpx2.Response(401, request=req), body=None
    )
    calls = []

    def boom(**kw):
        calls.append(kw)
        raise exc

    m = SimpleNamespace(create=boom)
    jc = JudgmentClient(
        Settings(claude_fallbacks=False), client=SimpleNamespace(messages=m, beta=m)
    )
    plan = analyse(read_pages(report_pdf))
    rep = run_judgment(jc, plan, report_pdf, order_below=1.01)
    assert len(calls) == 1 and rep.stopped == "API unavailable"
    assert figure(plan).alt_source == "placeholder"


def test_drafter_reuses_by_picture_bytes() -> None:
    jc, f = jc_for(answer())
    d = _Drafter(jc, JudgmentReport())
    png = b"\x89PNG\r\n\x1a\n" + b"\0" * 8 + (20).to_bytes(4, "big") + (20).to_bytes(4, "big")
    a = d.draft("x", png, "ctx")
    b = d.draft("y", png, "other ctx")
    assert a is b and len(f.calls) == 1


# --- stages ----------------------------------------------------------------------------


def test_stage_shares_one_client_and_reports_money(report_pdf: Path, settings, tmp_path) -> None:
    work = tmp_path / "w"
    work.mkdir()
    ctx = JobContext("j", "r.pdf", report_pdf, work, settings)
    assert LayoutStage().run(ctx).status is StageStatus.DONE
    jc, _ = jc_for(answer())
    res = JudgmentStage(jc).run(ctx)
    assert ctx.facts["judgment_client"] is jc
    assert res.data["budget"]["spent_usd"] > 0 and "alt text draft" in res.summary


def test_tagged_file_gets_drafts_for_pictures_without_a_description(
    tmp_path: Path, settings
) -> None:
    src = make_tagged(tmp_path / "in.pdf")
    work = tmp_path / "w"
    work.mkdir()
    ctx = JobContext("j", "in.pdf", src, work, settings)
    assert LayoutStage().run(ctx).data["route"] == "repair"
    jc, f = jc_for(answer(alt_text="Gray square placeholder graphic", reviewer_note="check"))
    res = StructureStage(jc).run(ctx)
    assert res.status is StageStatus.DONE and res.data["judgment"]["alt_drafted"] == 1
    sent = alt_calls(f)[0]["messages"][0]["content"][-1]["text"]
    assert "Text above the picture:" in sent and "Skipped level" in sent
    fig = next(e for e in read_tree(ctx.current_path).elements if e.std == "Figure")
    assert fig.alt == "Gray square placeholder graphic"
    rp = RepairPlan.model_validate_json(ctx.facts["repair_path"].read_text())
    item = next(i for i in rp.items if i.kind == "figure_alt")
    assert item.alt_source == "claude"
    assert any("AI-drafted description to check (check)" in i for i in rp.open_items())


def test_reviewer_text_wins_over_a_draft_on_rewrite(tmp_path: Path) -> None:
    src = make_tagged(tmp_path / "in.pdf")
    first = repair(src, tmp_path / "a.pdf", assess(src))
    item = next(i for i in first.items if i.kind == "figure_alt")
    first.drafted_alts[item.id] = "AI draft"
    drafted = repair(src, tmp_path / "b.pdf", assess(src), first)
    assert next(e for e in read_tree(tmp_path / "b.pdf").elements if e.std == "Figure").alt == (
        "AI draft"
    )
    drafted.reviewed_alts[item.id] = "Reviewer text"
    final = repair(src, tmp_path / "c.pdf", assess(src), drafted)
    fig = next(e for e in read_tree(tmp_path / "c.pdf").elements if e.std == "Figure")
    assert fig.alt == "Reviewer text"
    assert next(i for i in final.items if i.id == item.id).alt_source == "reviewer"


def test_tagged_file_decorative_guess_is_only_a_note(tmp_path: Path, settings) -> None:
    src = make_tagged(tmp_path / "in.pdf")
    work = tmp_path / "w"
    work.mkdir()
    ctx = JobContext("j", "in.pdf", src, work, settings)
    LayoutStage().run(ctx)
    jc, _ = jc_for(answer(image_type="decorative", decorative=True, alt_text=""))
    StructureStage(jc).run(ctx)
    fig = next(e for e in read_tree(ctx.current_path).elements if e.std == "Figure")
    assert fig.alt == PLACEHOLDER_ALT  # the author's Figure tag stays; a person decides
    rp = RepairPlan.model_validate_json(ctx.facts["repair_path"].read_text())
    assert any("decoration only" in i for i in rp.open_items())


def test_claude_off_changes_nothing(tmp_path: Path, settings) -> None:
    src = make_tagged(tmp_path / "in.pdf")
    work = tmp_path / "w"
    work.mkdir()
    ctx = JobContext("j", "in.pdf", src, work, settings)  # settings: claude_enabled=False
    LayoutStage().run(ctx)
    res = StructureStage().run(ctx)
    assert "judgment" not in res.data
