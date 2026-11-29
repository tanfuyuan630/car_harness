"""多轮与中断恢复套件。"""
from __future__ import annotations

from typing import Any

from evals.bootstrap import ensure_env

ensure_env()

from evals import runner  # noqa: E402
from evals.suites.common import (  # noqa: E402
    keyword_hits,
    load_dataset,
    make_result,
    run_cases_with_progress,
)

_KIND_ALIASES = {
    "ask_user_for_input": "input_required",
    "input_required": "input_required",
    "recommendation": "recommendation",
    "final_recommendation": "recommendation",
}


async def evaluate(
    cases: list[dict[str, Any]] | None = None,
    limit: int | None = None,
    **_ignored: Any,
) -> list[dict[str, Any]]:
    """执行中断套件，返回逐条结果。"""
    items = cases if cases is not None else load_dataset("interrupt")
    if limit:
        items = items[:limit]

    return await run_cases_with_progress("interrupt", items, _evaluate_one)


async def _evaluate_one(case: dict[str, Any]) -> dict[str, Any]:
    case_id = str(case.get("id") or "")
    turns = [str(t) for t in (case.get("turns") or []) if str(t).strip()]
    if not turns:
        return make_result(case_id, "interrupt", False, detail="缺少 turns 字段")

    trace = await runner.run_turns(turns)
    if trace.errors:
        return make_result(case_id, "interrupt", False, detail="; ".join(trace.errors))

    expect = str(case.get("expect_interrupt") or "").strip()
    expect_kind = _KIND_ALIASES.get(expect, expect)
    problems: list[str] = []
    answers: list[str] = []

    if expect_kind in ("", "none"):
        if trace.interrupted:
            problems.append(f"期望不中断，实际中断类型={trace.interrupt_kind}")
        answers.append(trace.answer)
    else:
        if not trace.interrupted:
            problems.append(f"期望中断类型={expect_kind}，实际未触发中断")
        elif trace.interrupt_kind != expect_kind:
            problems.append(
                f"期望中断类型={expect_kind}，实际={trace.interrupt_kind}"
            )
        decision = str(case.get("decision") or "approve")
        if trace.interrupted and not problems:
            try:
                resumed = await runner.resume(
                    trace, decision, str(case.get("resume_message") or "")
                )
            except Exception as exc:
                problems.append(f"恢复失败：{type(exc).__name__}: {exc}")
                resumed = None
            if resumed is not None:
                if resumed.errors:
                    problems.append("; ".join(resumed.errors))
                if not resumed.answer.strip():
                    problems.append("恢复后回答为空")
                answers.append(resumed.answer)

    follow_up = str(case.get("follow_up") or "").strip()
    if follow_up and not problems:
        followed = await runner.run_turns([follow_up], thread_id=trace.thread_id)
        if followed.errors:
            problems.append("; ".join(followed.errors))
        if not followed.answer.strip():
            problems.append("追问回答为空")
        answers.append(followed.answer)
        keywords = list(case.get("follow_up_keywords") or [])
        hits_ok, missing = keyword_hits(followed.answer, keywords)
        if not hits_ok:
            problems.append(f"追问回答缺少关键字：{','.join(missing)}")

    keywords = list(case.get("expect_keywords") or [])
    if keywords:
        hits_ok, missing = keyword_hits("\n".join(answers), keywords)
        if not hits_ok:
            problems.append(f"回答缺少关键字：{','.join(missing)}")

    return make_result(
        case_id,
        "interrupt",
        not problems,
        detail="; ".join(problems) or "中断与恢复符合预期",
        interrupt_kind=trace.interrupt_kind,
        answer="\n".join(a for a in answers if a)[:1000],
    )
