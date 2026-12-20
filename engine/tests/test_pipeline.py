from pathlib import Path

from a11y_engine.pipeline import STAGE_ORDER, JobContext, StageResult, StageStatus, run_pipeline
from a11y_engine.pipeline.runner import build_pipeline


def ctx_for(path: Path, settings, tmp_path: Path) -> JobContext:
    work = tmp_path / "work"
    work.mkdir()
    return JobContext("j1", path.name, path, work, settings)


def test_order_is_fixed() -> None:
    assert [s.name for s in build_pipeline()] == list(STAGE_ORDER)
    assert len(STAGE_ORDER) == 10


def test_untagged_run(untagged_pdf: Path, settings, tmp_path: Path) -> None:
    results = run_pipeline(ctx_for(untagged_pdf, settings, tmp_path))
    by = {r.stage: r for r in results}
    assert [r.stage for r in results] == list(STAGE_ORDER)
    assert by["text_layer"].status is StageStatus.SKIPPED  # born digital: nothing to read
    assert by["layout"].status is StageStatus.DONE
    assert by["judgment"].status is StageStatus.SKIPPED  # Claude is off in tests
    assert "1 picture(s)" in by["judgment"].summary
    assert by["structure"].status is StageStatus.DONE, by["structure"].summary
    assert by["validate"].status is StageStatus.DONE, by["validate"].summary
    assert set(by["validate"].data["rules_fixed"]) == {
        "7.1-8",
        "7.1-10",
        "7.1-3",
        "7.1-11",
        "6.2-1",
    }
    integrity = by["validate"].data["integrity"]
    assert integrity["pages_rendering_differently"] == []
    assert by["review"].data["open_items"]
    assert by["deliver"].status is StageStatus.DONE
    assert all(r.seconds >= 0 for r in results)


def test_already_tagged_file_is_repaired_not_rebuilt(
    samples: Path, settings, tmp_path: Path
) -> None:
    results = run_pipeline(ctx_for(samples / "1-tagged-report.pdf", settings, tmp_path))
    by = {r.stage: r for r in results}
    assert by["layout"].status is StageStatus.DONE
    assert by["layout"].data["route"] == "repair"
    assert by["structure"].status is StageStatus.DONE, by["structure"].summary
    assert by["validate"].status is StageStatus.DONE, by["validate"].summary


def test_stops_after_intake_failure(samples: Path, settings, tmp_path: Path) -> None:
    results = run_pipeline(ctx_for(samples / "6-password-protected.pdf", settings, tmp_path))
    assert [r.stage for r in results] == ["intake"]
    assert results[0].data["code"] == "password"


def test_stage_exception_is_contained(untagged_pdf: Path, settings, tmp_path: Path) -> None:
    class Boom:
        name = "intake"

        def run(self, ctx):
            raise RuntimeError("secret text from the PDF")

    results = run_pipeline(ctx_for(untagged_pdf, settings, tmp_path), stages=[Boom()])
    assert results[0].status is StageStatus.FAILED
    assert "secret" not in results[0].summary


def test_regression_is_caught(untagged_pdf: Path, settings, tmp_path: Path) -> None:
    from a11y_engine.pipeline.stages import ValidateStage
    from a11y_engine.verapdf import RuleResult, VeraReport

    ctx = ctx_for(untagged_pdf, settings, tmp_path)
    ctx.facts["baseline"] = VeraReport("ua1", True, 106, 0, [])
    # the fake CLI reports failures for an untagged file, so every one looks "new"
    res = ValidateStage().run(ctx)
    assert res.status is StageStatus.FAILED
    assert res.data["rules_newly_failing"]
    assert isinstance(RuleResult("7.1", 3, 1, "x").rule_id, str)


def test_on_stage_callback(untagged_pdf: Path, settings, tmp_path: Path) -> None:
    seen: list[StageResult] = []
    run_pipeline(ctx_for(untagged_pdf, settings, tmp_path), on_stage=seen.append)
    assert len(seen) == 10
