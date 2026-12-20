import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from a11y_engine.config import Settings
from a11y_engine.llm.client import JudgmentClient
from a11y_engine.pipeline import JobContext, StageStatus
from a11y_engine.pipeline.stages import JudgmentStage, LayoutStage
from a11y_engine.structure.content import read_pages
from a11y_engine.structure.judgment import run_judgment
from a11y_engine.structure.layout import analyse


@pytest.fixture(autouse=True)
def _own_data_dir(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("A11Y_DATA_DIR", str(tmp_path / "var"))


class Scripted:
    """Answers by step: alt text calls get `alt`, reading-order calls get `order`."""

    def __init__(self, alt: dict, order: dict) -> None:
        self.alt, self.order = alt, order
        self.calls: list[dict] = []

    def create(self, **kw):
        self.calls.append(kw)
        body = self.order if "reading order" in kw["system"] else self.alt
        return SimpleNamespace(
            model=kw["model"],
            stop_reason="end_turn",
            usage=SimpleNamespace(input_tokens=2000, output_tokens=100),
            content=[SimpleNamespace(type="text", text=json.dumps(body))],
        )


def client(alt: dict, order: dict) -> tuple[JudgmentClient, Scripted]:
    m = Scripted(alt, order)
    fake = SimpleNamespace(messages=m, beta=SimpleNamespace(messages=m))
    return JudgmentClient(Settings(claude_fallbacks=False), client=fake), m


def alt(**kw) -> dict:
    base = {
        "image_type": "chart",
        "decorative": False,
        "alt_text": "Bar chart: 40 sites tested each month",
        "long_description": "",
        "text_in_image": "",
        "confidence": "high",
        "reviewer_note": "",
    }
    return base | kw


ALT = alt()


def test_alt_text_draft_and_image_sent(report_pdf: Path) -> None:
    plan = analyse(read_pages(report_pdf))
    jc, m = client(ALT, {"order_ok": True, "problem_block_ids": [], "reason": "fine"})
    rep = run_judgment(jc, plan, report_pdf, order_below=0.99)
    fig = next(b for b in plan.blocks() if b.role == "figure")
    assert fig.alt.startswith("Bar chart") and fig.alt_source == "claude" and fig.needs_review
    assert rep.alt_drafted == 1
    content = m.calls[0]["messages"][0]["content"]
    assert content[0]["type"] == "image" and content[0]["source"]["media_type"] == "image/png"
    assert "Figure 1" in content[-1]["text"]  # the caption is context
    assert rep.as_dict()["cost_usd"] > 0


def test_decorative_answer(report_pdf: Path) -> None:
    plan = analyse(read_pages(report_pdf))
    jc, _ = client(alt(decorative=True, image_type="decorative", alt_text=""), {})
    run_judgment(jc, plan, report_pdf, order_below=-2)
    fig = next(b for b in plan.blocks() if b.role == "figure")
    assert "decorative" in fig.flags and fig.alt == ""


def test_order_check_flags_blocks(report_pdf: Path) -> None:
    plan = analyse(read_pages(report_pdf))
    first = plan.pages[0].order[2]
    jc, _ = client(ALT, {"order_ok": False, "problem_block_ids": [first], "reason": "x"})
    rep = run_judgment(jc, plan, report_pdf, order_below=1.01)
    assert rep.pages_flagged == [1]
    assert "order_check_failed" in plan.pages[0].flags
    assert "order_flagged" in plan.pages[0].block(first).flags


def test_judgment_errors_are_contained(report_pdf: Path) -> None:
    plan = analyse(read_pages(report_pdf))
    jc, _ = client({"nope": 1}, {"nope": 1})
    rep = run_judgment(jc, plan, report_pdf, order_below=1.01)
    assert rep.errors and rep.alt_drafted == 0
    fig = next(b for b in plan.blocks() if b.role == "figure")
    assert fig.alt_source == "placeholder"


def test_stage_uses_injected_client(report_pdf: Path, settings, tmp_path: Path) -> None:
    work = tmp_path / "w"
    work.mkdir()
    ctx = JobContext("j", "r.pdf", report_pdf, work, settings)
    assert LayoutStage().run(ctx).status is StageStatus.DONE
    jc, _ = client(ALT, {"order_ok": True, "problem_block_ids": [], "reason": "ok"})
    res = JudgmentStage(jc).run(ctx)
    assert res.status is StageStatus.DONE and res.data["alt_drafted"] == 1
    assert (work / "plan.json").exists()
