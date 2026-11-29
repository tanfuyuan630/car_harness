"""评测结果与基线对比，输出回归判定与 Markdown 报告。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def _load(path: str) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _signed(value: float) -> str:
    return f"{value:+.4f}"


def compare(
    baseline: dict[str, Any],
    current: dict[str, Any],
    max_drop: float,
) -> dict[str, Any]:
    base_cases = baseline.get("cases") or {}
    cur_cases = current.get("cases") or {}
    regressions: list[dict[str, str]] = []
    improvements: list[str] = []
    missing: list[str] = []
    added: list[str] = []

    for case_id, base in base_cases.items():
        now = cur_cases.get(case_id)
        if now is None:
            missing.append(case_id)
            continue
        if base.get("passed") and not now.get("passed"):
            regressions.append(
                {"id": case_id, "kind": "通过转失败", "detail": "基线通过，当前失败"}
            )
        elif not base.get("passed") and now.get("passed"):
            improvements.append(case_id)

    for case_id in cur_cases:
        if case_id not in base_cases:
            added.append(case_id)

    metric_drops: list[dict[str, Any]] = []
    metric_rows: list[dict[str, Any]] = []
    for suite, base_suite in (baseline.get("suites") or {}).items():
        cur_suite = (current.get("suites") or {}).get(suite) or {}
        for name, base_value in (base_suite.get("metrics") or {}).items():
            cur_value = (cur_suite.get("metrics") or {}).get(name)
            if cur_value is None:
                continue
            delta = round(float(cur_value) - float(base_value), 4)
            metric_rows.append(
                {
                    "suite": suite,
                    "metric": name,
                    "baseline": float(base_value),
                    "current": float(cur_value),
                    "delta": delta,
                }
            )
            if delta < -max_drop:
                metric_drops.append(metric_rows[-1])

    return {
        "regressions": regressions,
        "improvements": improvements,
        "missing": missing,
        "added": added,
        "metric_rows": metric_rows,
        "metric_drops": metric_drops,
        "has_regression": bool(regressions or missing or metric_drops),
    }


def render(
    baseline: dict[str, Any],
    current: dict[str, Any],
    outcome: dict[str, Any],
    max_drop: float,
) -> str:
    lines = ["# 评测回归对比", ""]
    lines.append(
        f"- 基线 commit：{baseline.get('commit') or '-'}（{baseline.get('created_at') or '-'}）"
    )
    lines.append(
        f"- 当前 commit：{current.get('commit') or '-'}（{current.get('created_at') or '-'}）"
    )
    lines.append(f"- 回归判定：{'存在回归' if outcome['has_regression'] else '无回归'}")
    lines.append(f"- 指标下降阈值：{max_drop}")
    lines.append("")

    lines.append("## 套件总表")
    lines.append("")
    lines.append("| 套件 | 通过(基线→当前) | 指标 | 基线 | 当前 | 变化 |")
    lines.append("|------|-----------------|------|------|------|------|")
    base_suites = baseline.get("suites") or {}
    cur_suites = current.get("suites") or {}
    for suite in sorted(set(base_suites) | set(cur_suites)):
        base_suite = base_suites.get(suite) or {}
        cur_suite = cur_suites.get(suite) or {}
        passed_text = f"{base_suite.get('passed', '-')}→{cur_suite.get('passed', '-')}"
        rows = [
            row for row in outcome["metric_rows"] if row["suite"] == suite
        ]
        if not rows:
            lines.append(f"| {suite} | {passed_text} | - | - | - | - |")
            continue
        for row in rows:
            lines.append(
                f"| {suite} | {passed_text} | {row['metric']} | {row['baseline']} | "
                f"{row['current']} | {_signed(row['delta'])} |"
            )

    lines.append("")
    lines.append("## 用例变化")
    lines.append("")
    if not outcome["regressions"] and not outcome["missing"]:
        lines.append("无通过转失败或缺失用例。")
    for item in outcome["regressions"]:
        lines.append(f"- 回归：{item['id']}（{item['kind']}，{item['detail']}）")
    for case_id in outcome["missing"]:
        lines.append(f"- 缺失：{case_id}（基线存在，当前未执行）")
    if outcome["improvements"]:
        lines.append(f"- 改善：{', '.join(outcome['improvements'])}")
    if outcome["added"]:
        lines.append(f"- 新增用例：{', '.join(outcome['added'])}")

    if outcome["metric_drops"]:
        lines.append("")
        lines.append("## 指标下降明细")
        lines.append("")
        lines.append("| 套件 | 指标 | 基线 | 当前 | 变化 |")
        lines.append("|------|------|------|------|------|")
        for row in outcome["metric_drops"]:
            lines.append(
                f"| {row['suite']} | {row['metric']} | {row['baseline']} | "
                f"{row['current']} | {_signed(row['delta'])} |"
            )
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="评测基线与当前结果对比")
    parser.add_argument("--baseline", required=True)
    parser.add_argument("--current", required=True)
    parser.add_argument("--out", default=None)
    parser.add_argument("--max-drop", type=float, default=0.05)
    parser.add_argument("--no-fail", action="store_true")
    args = parser.parse_args()

    baseline = _load(args.baseline)
    current = _load(args.current)
    outcome = compare(baseline, current, args.max_drop)
    text = render(baseline, current, outcome, args.max_drop)
    print(text)
    if args.out:
        path = Path(args.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    if args.no_fail:
        return 0
    return 1 if outcome["has_regression"] else 0


if __name__ == "__main__":
    sys.exit(main())
