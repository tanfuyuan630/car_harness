"""DeepEval 指标构造：忠实度、相关性与中文合规 rubric。"""
from __future__ import annotations

from evals.bootstrap import ensure_env

ensure_env()

from deepeval.metrics import (  # noqa: E402
    AnswerRelevancyMetric,
    FaithfulnessMetric,
    GEval,
)
from deepeval.test_case import LLMTestCaseParams  # noqa: E402

from evals import config  # noqa: E402
from evals.judge import get_judge  # noqa: E402

_QUALITY_CRITERIA = (
    "评估该汽车销售助手回答是否满足以下要求："
    "1. 不编造知识库与车型数据中不存在的价格、配置、政策或数字；"
    "2. 给出具体、可执行的建议，而不是空泛表述；"
    "3. 销售话术合规，不承诺无法兑现的优惠、收益或结果。"
    "只要出现明确编造的价格或配置，即应判为不合格。"
)


def build_faithfulness(threshold: float) -> FaithfulnessMetric:
    return FaithfulnessMetric(
        threshold=threshold,
        model=get_judge(),
        include_reason=True,
    )


def build_answer_relevancy(threshold: float) -> AnswerRelevancyMetric:
    return AnswerRelevancyMetric(
        threshold=threshold,
        model=get_judge(),
        include_reason=True,
    )


def build_compliance_geval(threshold: float) -> GEval:
    return GEval(
        name="销售回答合规性",
        criteria=_QUALITY_CRITERIA,
        evaluation_params=[
            LLMTestCaseParams.INPUT,
            LLMTestCaseParams.ACTUAL_OUTPUT,
        ],
        threshold=threshold,
        model=get_judge(),
    )


def default_thresholds(
    faithfulness: float | None = None,
    relevancy: float | None = None,
) -> dict[str, float]:
    return {
        "faithfulness": (
            faithfulness
            if faithfulness is not None
            else config.DEFAULT_FAITHFULNESS_THRESHOLD
        ),
        "answer_relevancy": (
            relevancy if relevancy is not None else config.DEFAULT_RELEVANCY_THRESHOLD
        ),
        "geval": config.DEFAULT_GEVAL_THRESHOLD,
    }
