"""评测唯一 CLI 入口。

用法：
    python evals/run.py --suite all
    python evals/run.py --suite quality --limit 5
    python evals/run.py --dry-run
"""
from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evals.bootstrap import ensure_env, repo_root  # noqa: E402

ensure_env()

from evals import config  # noqa: E402
from evals.judge import judge_configured  # noqa: E402
from evals.suites import degrade, http_e2e, interrupt, quality, routing  # noqa: E402
from evals.suites.common import format_duration, load_dataset  # noqa: E402

_REQUIRED_FIELDS = {
    "quality": ["id", "input"],
    "routing": ["id", "input"],
    "interrupt": ["id", "turns"],
    "degrade": ["id", "component"],
}


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="DeepEval 评测")
    parser.add_argument(
        "--suite",
        default="all",
        choices=["all", *config.ALL_SUITES, "http"],
    )
    parser.add_argument("--limit", type=int, default=None, help="每个套件最多执行条数")
    parser.add_argument("--dry-run", action="store_true", help="只校验数据集，不调用模型")
    parser.add_argument("--with-http", action="store_true", help="启用 HTTP 端到端套件")
    parser.add_argument("--output", default=None, help="报告输出前缀")
    parser.add_argument("--update-baseline", action="store_true", help="运行后写入基线")
    parser.add_argument("--faithfulness-threshold", type=float, default=None)
    parser.add_argument("--relevancy-threshold", type=float, default=None)
    return parser.parse_args()


def _selected_suites(name: str) -> list[str]:
    if name == "all":
        return list(config.ALL_SUITES)
    return [name]


def _validate_datasets(suites: list[str]) -> list[str]:
    problems: list[str] = []
    seen: dict[str, str] = {}
    for suite in suites:
        required = _REQUIRED_FIELDS.get(suite)
        if required is None:
            continue
        try:
            cases = load_dataset(suite)
        except Exception as exc:
            problems.append(f"{suite}: 加载失败 {type(exc).__name__}: {exc}")
            continue
        if not cases:
            problems.append(f"{suite}: 数据集为空")
        for index, case in enumerate(cases):
            case_id = str(case.get("id") or "")
            if not case_id:
                problems.append(f"{suite}[{index}]: 缺少 id")
                continue
            if case_id in seen:
                problems.append(f"{case_id}: id 重复（{seen[case_id]} 与 {suite}）")
            seen[case_id] = suite
            for field in required:
                value = case.get(field)
                if value is None or (isinstance(value, str) and not value.strip()):
                    if field == "input" and case.get("component") == "checkpoint":
                        continue
                    problems.append(f"{case_id}: 缺少字段 {field}")
    return problems


async def _run_suites(args: argparse.Namespace) -> list[dict[str, Any]]:
    suites = _selected_suites(args.suite)
    thresholds = {
        "faithfulness": args.faithfulness_threshold
        or config.DEFAULT_FAITHFULNESS_THRESHOLD,
        "answer_relevancy": args.relevancy_threshold
        or config.DEFAULT_RELEVANCY_THRESHOLD,
        "geval": config.DEFAULT_GEVAL_THRESHOLD,
    }
    results: list[dict[str, Any]] = []
    for index, suite in enumerate(suites, 1):
        print(f"[进度] 套件 {index}/{len(suites)}：{suite}", flush=True)
        if suite == "quality":
            results.extend(
                await quality.evaluate(thresholds=thresholds, limit=args.limit)
            )
        elif suite == "routing":
            results.extend(await routing.evaluate(limit=args.limit))
        elif suite == "interrupt":
            results.extend(await interrupt.evaluate(limit=args.limit))
        elif suite == "degrade":
            results.extend(await degrade.evaluate(limit=args.limit))
    if args.with_http or args.suite == "http":
        results.extend(await http_e2e.evaluate(with_http=True))
    return results


def _summarize(results: list[dict[str, Any]], include_details: bool) -> dict[str, Any]:
    suites: dict[str, dict[str, Any]] = {}
    cases: dict[str, dict[str, Any]] = {}
    for result in results:
        suite = str(result.get("suite") or "")
        aggregate = suites.setdefault(
            suite, {"passed": 0, "total": 0, "skipped": 0, "metrics": {}}
        )
        aggregate["total"] += 1
        if result.get("skipped"):
            aggregate["skipped"] += 1
        elif result.get("passed"):
            aggregate["passed"] += 1
        scores = result.get("scores") or {}
        for name, value in scores.items():
            aggregate["metrics"].setdefault(name, []).append(float(value))
        cases[str(result.get("id"))] = {
            "suite": suite,
            "passed": bool(result.get("passed")),
            "scores": scores,
        }
    for aggregate in suites.values():
        aggregate["metrics"] = {
            name: round(sum(values) / len(values), 4)
            for name, values in aggregate["metrics"].items()
            if values
        }
    report: dict[str, Any] = {
        "version": 1,
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "commit": _git_commit(),
        "suites": suites,
        "cases": cases,
    }
    if include_details:
        report["details"] = results
    return report


def _git_commit() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(repo_root()),
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except Exception:
        return ""


def _write_markdown(path: Path, report: dict[str, Any]) -> None:
    lines = ["# 评测报告", "", f"- 生成时间：{report['created_at']}", f"- Commit：{report['commit'] or '-'}", ""]
    lines.append("## 套件总表")
    lines.append("")
    lines.append("| 套件 | 通过 | 总数 | 跳过 | 指标均值 |")
    lines.append("|------|------|------|------|----------|")
    for suite, aggregate in report["suites"].items():
        metrics = ", ".join(f"{k}={v}" for k, v in aggregate["metrics"].items()) or "-"
        lines.append(
            f"| {suite} | {aggregate['passed']} | {aggregate['total']} | {aggregate['skipped']} | {metrics} |"
        )
    failures = [item for item in report.get("details", []) if not item.get("passed")]
    lines.append("")
    lines.append("## 失败明细")
    lines.append("")
    if not failures:
        lines.append("无")
    else:
        lines.append("| 用例 | 套件 | 原因 |")
        lines.append("|------|------|------|")
        for item in failures:
            detail = str(item.get("detail") or "").replace("|", "/")
            lines.append(f"| {item.get('id')} | {item.get('suite')} | {detail[:300]} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _print_result(result: dict[str, Any]) -> None:
    status = "SKIP" if result.get("skipped") else ("PASS" if result.get("passed") else "FAIL")
    scores = result.get("scores") or {}
    score_text = " ".join(f"{k}={v}" for k, v in scores.items())
    print(f"[{status}] {result.get('id')} {score_text} {result.get('detail') or ''}".rstrip())


def main() -> int:
    args = _parse_args()
    suites = _selected_suites(args.suite)

    problems = _validate_datasets(suites)
    total_cases = 0
    for suite in suites:
        if suite in _REQUIRED_FIELDS:
            total_cases += len(load_dataset(suite))
    if problems:
        for problem in problems:
            print(f"[数据集错误] {problem}", file=sys.stderr)
        return 2
    print(f"数据集校验通过，共 {total_cases} 条用例")
    if args.dry_run:
        return 0

    if "quality" in suites and not judge_configured():
        print(
            "[配置错误] 未配置 EVAL_JUDGE_MODEL，无法运行质量套件。"
            "请在 backend/.env 或 CI Secrets 中指定独立的裁判模型。",
            file=sys.stderr,
        )
        return 2

    run_start = time.perf_counter()
    results = asyncio.run(_run_suites(args))
    print(f"[进度] 全部套件执行完成，总用时 {format_duration(time.perf_counter() - run_start)}", flush=True)
    for result in results:
        _print_result(result)

    report = _summarize(results, include_details=True)
    if args.output:
        output = Path(args.output)
        if not output.is_absolute():
            output = repo_root() / output
    else:
        output = config.REPORTS_DIR / datetime.now().strftime("%Y%m%d-%H%M%S")
    output.parent.mkdir(parents=True, exist_ok=True)
    json_path = output.with_suffix(".json")
    md_path = output.with_suffix(".md")
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_markdown(md_path, report)
    print(f"报告已写入：{json_path} / {md_path}")

    if args.update_baseline:
        baseline = _summarize(results, include_details=False)
        config.BASELINE_PATH.write_text(
            json.dumps(baseline, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"基线已更新：{config.BASELINE_PATH}")

    failed = [result for result in results if not result.get("passed") and not result.get("skipped")]
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
