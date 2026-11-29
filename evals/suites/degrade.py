"""降级场景套件：每条用例在独立子进程中注入故障并断言。"""
from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from typing import Any

from evals.bootstrap import repo_root
from evals.suites.common import (
    load_dataset,
    make_result,
    run_cases_with_progress,
)


async def evaluate(
    cases: list[dict[str, Any]] | None = None,
    limit: int | None = None,
    **_ignored: Any,
) -> list[dict[str, Any]]:
    """执行降级套件，返回逐条结果。"""
    items = cases if cases is not None else load_dataset("degrade")
    if limit:
        items = items[:limit]

    return await run_cases_with_progress(
        "degrade",
        items,
        lambda case: asyncio.to_thread(_run_in_subprocess, case),
    )


def _run_in_subprocess(case: dict[str, Any]) -> dict[str, Any]:
    case_id = str(case.get("id") or "")
    command = [
        sys.executable,
        "-m",
        "evals.suites.degrade_worker",
        json.dumps(case, ensure_ascii=False),
    ]
    try:
        completed = subprocess.run(
            command,
            cwd=str(repo_root()),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
        )
    except subprocess.TimeoutExpired:
        return make_result(case_id, "degrade", False, detail="子进程执行超时（300s）")

    lines = [line for line in (completed.stdout or "").splitlines() if line.strip()]
    if not lines:
        return make_result(
            case_id,
            "degrade",
            False,
            detail=f"子进程无输出 rc={completed.returncode} stderr={completed.stderr[-300:]}",
        )
    try:
        payload = json.loads(lines[-1])
    except ValueError:
        return make_result(
            case_id,
            "degrade",
            False,
            detail=f"子进程输出无法解析：{lines[-1][:200]}",
        )

    return make_result(
        case_id,
        "degrade",
        bool(payload.get("passed")),
        scores=payload.get("scores") or {},
        detail=str(payload.get("detail") or ""),
        component=payload.get("component") or "",
        answer=payload.get("answer") or "",
        subagents=payload.get("subagents") or [],
        tools=payload.get("tools") or [],
    )
