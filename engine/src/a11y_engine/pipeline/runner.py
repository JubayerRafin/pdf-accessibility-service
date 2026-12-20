"""Runs the stages in a fixed order and times each one."""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence

from a11y_engine.pipeline.base import JobContext, Stage, StageResult, StageStatus
from a11y_engine.pipeline.stages import (
    BaselineStage,
    DeliverStage,
    IntakeStage,
    JudgmentStage,
    LayoutStage,
    ReviewStage,
    SettingsStage,
    StructureStage,
    TextLayerStage,
    ValidateStage,
)

STAGE_ORDER: tuple[str, ...] = (
    "intake",
    "baseline",
    "text_layer",
    "layout",
    "judgment",
    "structure",
    "settings",
    "validate",
    "review",
    "deliver",
)

# A failure here stops the job: nothing after it can be trusted.
STOP_ON_FAILURE = {"intake", "baseline", "settings", "validate"}


def build_pipeline() -> list[Stage]:
    stages: list[Stage] = [
        IntakeStage(),
        BaselineStage(),
        TextLayerStage(),
        LayoutStage(),
        JudgmentStage(),
        StructureStage(),
        SettingsStage(),
        ValidateStage(),
        ReviewStage(),
        DeliverStage(),
    ]
    assert tuple(s.name for s in stages) == STAGE_ORDER
    return stages


def run_pipeline(
    ctx: JobContext,
    stages: Sequence[Stage] | None = None,
    on_stage: Callable[[StageResult], None] | None = None,
) -> list[StageResult]:
    results: list[StageResult] = []
    for stage in stages or build_pipeline():
        t0 = time.perf_counter()
        try:
            res = stage.run(ctx)
        except Exception as exc:  # a bug in a stage must not leak file contents
            res = StageResult(
                stage.name, StageStatus.FAILED, f"Internal error ({type(exc).__name__})"
            )
        res.seconds = round(time.perf_counter() - t0, 3)
        results.append(res)
        if on_stage:
            on_stage(res)
        if res.status is StageStatus.FAILED and stage.name in STOP_ON_FAILURE:
            break
    return results
