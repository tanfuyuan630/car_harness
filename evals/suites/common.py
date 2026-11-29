"""套件公共工具：数据集加载、结果结构与进度输出。"""
from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from typing import Any

import yaml

from evals import config


def format_duration(seconds: float) -> str:
    """把秒数格式化为便于阅读的时长。"""
    total = max(0, int(round(seconds)))
    if total < 60:
        return f"{total}s"
    minutes, rest = divmod(total, 60)
    if minutes < 60:
        return f"{minutes}m{rest:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h{minutes:02d}m"


async def run_cases_with_progress(
    suite: str,
    items: list[dict[str, Any]],
    evaluate_one: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]],
) -> list[dict[str, Any]]:
    """逐条执行用例并输出进度，返回全部结果。

    每条打印状态、单条耗时、平均耗时与预计剩余时间，长时间评测时可据此判断进度。
    """
    total = len(items)
    print(f"[{suite}] 开始，共 {total} 条", flush=True)

    results: list[dict[str, Any]] = []
    passed = failed = skipped = 0
    suite_start = time.perf_counter()

    for index, case in enumerate(items, 1):
        case_start = time.perf_counter()
        result = await evaluate_one(case)
        results.append(result)

        elapsed = time.perf_counter() - case_start
        suite_elapsed = time.perf_counter() - suite_start
        avg = suite_elapsed / index
        eta = avg * (total - index)

        status = "SKIP" if result.get("skipped") else ("PASS" if result.get("passed") else "FAIL")
        if status == "PASS":
            passed += 1
        elif status == "FAIL":
            failed += 1
        else:
            skipped += 1

        scores = " ".join(f"{k}={v}" for k, v in (result.get("scores") or {}).items())
        line = (
            f"[{suite}] {index}/{total} {status} {result.get('id')} {elapsed:.1f}s "
            f"avg={avg:.1f}s eta={format_duration(eta)} "
            f"pass={passed} fail={failed} skip={skipped}"
        )
        if scores:
            line += f" {scores}"
        detail = str(result.get("detail") or "")
        if detail and status != "PASS":
            line += f" | {detail[:200]}"
        print(line, flush=True)

    print(
        f"[{suite}] 完成：通过 {passed} 失败 {failed} 跳过 {skipped}，"
        f"用时 {format_duration(time.perf_counter() - suite_start)}",
        flush=True,
    )
    return results


def load_dataset(suite: str) -> list[dict[str, Any]]:
    """加载指定套件的 YAML 数据集。"""
    path = config.SUITE_FILES[suite]
    if not path.exists():
        raise FileNotFoundError(f"数据集不存在：{path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"数据集格式错误，应为列表：{path}")
    return [item for item in data if isinstance(item, dict)]


def make_result(
    case_id: str,
    suite: str,
    passed: bool,
    scores: dict[str, float] | None = None,
    detail: str = "",
    **extra: Any,
) -> dict[str, Any]:
    """构造统一的单条用例结果。"""
    result: dict[str, Any] = {
        "id": case_id,
        "suite": suite,
        "passed": bool(passed),
        "scores": scores or {},
        "detail": detail,
    }
    result.update(extra)
    return result


def keyword_hits(answer: str, keywords: list[str]) -> tuple[bool, list[str]]:
    """检查回答是否命中全部关键字，返回 (是否全命中, 缺失列表)。"""
    text = answer.lower()
    missing = [kw for kw in keywords if kw.lower() not in text]
    return not missing, missing
