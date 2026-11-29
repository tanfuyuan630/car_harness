"""路由与工具调用套件：确定性断言，不调用裁判模型。"""
from __future__ import annotations

from typing import Any

from evals.bootstrap import ensure_env

ensure_env()

from evals import runner  # noqa: E402
from evals.suites.common import (  # noqa: E402
    load_dataset,
    make_result,
    run_cases_with_progress,
)


async def evaluate(
    cases: list[dict[str, Any]] | None = None,
    limit: int | None = None,
    **_ignored: Any,
) -> list[dict[str, Any]]:
    """执行路由套件，返回逐条结果。"""
    items = cases if cases is not None else load_dataset("routing")
    if limit:
        items = items[:limit]

    return await run_cases_with_progress("routing", items, _evaluate_one)


async def _evaluate_one(case: dict[str, Any]) -> dict[str, Any]:
    case_id = str(case.get("id") or "")
    trace = await runner.run_turns([str(case.get("input") or "")])
    if trace.errors:
        return make_result(
            case_id, "routing", False, detail="; ".join(trace.errors)
        )

    problems: list[str] = []
    expect_subagent = case.get("expect_subagent")
    if expect_subagent and expect_subagent not in trace.subagents:
        problems.append(f"期望子 Agent={expect_subagent}，实际={trace.subagents}")

    if not expect_subagent and trace.subagents:
        problems.append(f"期望主 Agent 直答，实际委派={trace.subagents}")

    missing_tools = [
        name
        for name in (case.get("expect_tools") or [])
        if name not in trace.tool_names
    ]
    if missing_tools:
        problems.append(f"缺少工具调用={missing_tools}，实际={trace.tool_names}")

    forbidden = [
        name for name in (case.get("forbid_tools") or []) if name in trace.tool_names
    ]
    if forbidden:
        problems.append(f"出现禁止的工具={forbidden}")

    if not trace.answer.strip():
        problems.append("最终回答为空")

    return make_result(
        case_id,
        "routing",
        not problems,
        detail="; ".join(problems) or "路由与工具符合预期",
        subagents=trace.subagents,
        tools=trace.tool_names,
        answer=trace.answer,
    )
