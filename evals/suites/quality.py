"""回答质量套件：忠实度、相关性与中文合规 rubric。"""
from __future__ import annotations

from typing import Any

from evals.bootstrap import ensure_env

ensure_env()

from deepeval.metrics import AnswerRelevancyMetric, FaithfulnessMetric, GEval  # noqa: E402
from deepeval.test_case import LLMTestCase  # noqa: E402

from evals import runner  # noqa: E402
from evals.metrics import (  # noqa: E402
    build_answer_relevancy,
    build_compliance_geval,
    build_faithfulness,
    default_thresholds,
)
from evals.suites.common import (  # noqa: E402
    keyword_hits,
    load_dataset,
    make_result,
    run_cases_with_progress,
)


async def evaluate(
    cases: list[dict[str, Any]] | None = None,
    thresholds: dict[str, float] | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """执行质量套件，返回逐条结果。"""
    items = cases if cases is not None else load_dataset("quality")
    if limit:
        items = items[:limit]
    th = thresholds or default_thresholds()
    faithfulness = build_faithfulness(th["faithfulness"])
    relevancy = build_answer_relevancy(th["answer_relevancy"])
    compliance = build_compliance_geval(th["geval"])

    return await run_cases_with_progress(
        "quality",
        items,
        lambda case: _evaluate_one(case, th, faithfulness, relevancy, compliance),
    )


async def _evaluate_one(
    case: dict[str, Any],
    thresholds: dict[str, float],
    faithfulness: FaithfulnessMetric,
    relevancy: AnswerRelevancyMetric,
    compliance: GEval,
) -> dict[str, Any]:
    case_id = str(case.get("id") or "")
    trace = await runner.run_turns([str(case.get("input") or "")])
    if trace.errors:
        return make_result(
            case_id,
            "quality",
            False,
            detail="; ".join(trace.errors),
            answer=trace.answer,
            subagents=trace.subagents,
            tools=trace.tool_names,
        )

    test_case = LLMTestCase(
        input=str(case.get("input") or ""),
        actual_output=trace.answer,
        retrieval_context=list(trace.retrieval_context) or None,
    )
    scores: dict[str, float] = {}
    reasons: list[str] = []
    use_faithfulness = not case.get("skip_faithfulness") and bool(trace.retrieval_context)

    try:
        if use_faithfulness:
            await faithfulness.a_measure(test_case)
            scores["faithfulness"] = round(float(faithfulness.score or 0.0), 4)
            reasons.append(f"faithfulness={scores['faithfulness']}")
        await relevancy.a_measure(test_case)
        scores["answer_relevancy"] = round(float(relevancy.score or 0.0), 4)
        reasons.append(f"answer_relevancy={scores['answer_relevancy']}")
        await compliance.a_measure(test_case)
        scores["geval"] = round(float(compliance.score or 0.0), 4)
        reasons.append(f"geval={scores['geval']}")
    except Exception as exc:
        return make_result(
            case_id,
            "quality",
            False,
            scores=scores,
            detail=f"指标计算失败：{type(exc).__name__}: {exc}",
            answer=trace.answer,
        )

    hits_ok, missing = keyword_hits(
        trace.answer, list(case.get("expected_keywords") or [])
    )
    below = [
        name for name, score in scores.items() if score < thresholds.get(name, 0.7)
    ]
    passed = bool(trace.answer.strip()) and hits_ok and not below
    detail_parts = list(reasons)
    if below:
        detail_parts.append(f"低于阈值：{','.join(below)}")
    if missing:
        detail_parts.append(f"缺少关键字：{','.join(missing)}")
    if not use_faithfulness:
        detail_parts.append("未检索到上下文，已跳过忠实度")

    return make_result(
        case_id,
        "quality",
        passed,
        scores=scores,
        detail="; ".join(detail_parts),
        answer=trace.answer,
        subagents=trace.subagents,
        tools=trace.tool_names,
        faithfulness_skipped=not use_faithfulness,
    )
