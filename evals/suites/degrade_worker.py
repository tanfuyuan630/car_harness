"""在独立进程中执行单个降级用例，避免故障注入污染主进程。

用法：python -m evals.suites.degrade_worker '<case-json>'
输出：最后一行 JSON，结构为单条用例结果。
"""
from __future__ import annotations

import asyncio
import json
import logging
import sys
from typing import Any

from evals.bootstrap import ensure_env

ensure_env()


class _Collector(logging.Handler):
    """收集 WARNING 及以上日志，用于断言降级日志。"""

    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.messages.append(record.getMessage())
        except Exception:
            pass


def _has_log(logs: list[str], needle: str) -> bool:
    return any(needle in message for message in logs)


async def _run_checkpoint(case: dict[str, Any], logs: list[str]) -> dict[str, Any]:
    from app.agent.degrade import DegradeComponent, is_component_degraded
    from app.core.config import settings
    from app.services import checkpoint_store

    if case.get("force"):
        # 强制降级只在使用 Redis 检查点配置时才会命中强制分支
        settings.CHECKPOINTER_TYPE = "redis"
        settings.DEGRADE_FORCE = True
    else:
        settings.CHECKPOINTER_TYPE = "redis"
        settings.REDIS_PORT = 1
        settings.REDIS_SOCKET_TIMEOUT_SECONDS = 1
        settings.REDIS_RETRY_ATTEMPTS = 1

    saver = await checkpoint_store.setup_checkpointer()
    from langgraph.checkpoint.memory import MemorySaver

    passed = (
        isinstance(saver, MemorySaver)
        and is_component_degraded(DegradeComponent.CHECKPOINT)
        and _has_log(logs, "component=checkpoint")
    )
    return {
        "passed": passed,
        "detail": f"saver={type(saver).__name__} degraded={is_component_degraded(DegradeComponent.CHECKPOINT)}",
        "scores": {},
    }


async def _run_agent_case(case: dict[str, Any], logs: list[str]) -> dict[str, Any]:
    from evals import runner

    component = str(case.get("component") or "")
    from app.core.config import settings

    if component == "model":
        from app.agent.llm import _FALLBACK_LEVELS  # noqa: F401
        import app.agent.llm as llm_module
        from app.agent.tiering import ComplexityLevel

        settings.LLM_TIER_ENABLED = True
        settings.LLM_TIER_HIGH_MODEL = "eval-nonexistent-high"
        settings.LLM_TIER_MEDIUM_MODEL = "eval-nonexistent-medium"
        settings.LLM_TIER_LOW_MODEL = settings.OPENAI_MODEL

        async def _always_high(messages, thread_id):
            return ComplexityLevel.COMPLEX

        async def _sub_high(messages, thread_id, subagent_name="-"):
            return ComplexityLevel.COMPLEX

        llm_module.resolve_main_level = _always_high
        llm_module.resolve_subagent_level = _sub_high

    elif component == "rag":
        from app.rag.service import rag_service

        def _boom(*args, **kwargs):
            raise RuntimeError("eval-injected rag failure")

        rag_service.retrieve = _boom  # type: ignore[method-assign]

    elif component == "subagent":
        import deepagents.middleware.subagents as subagents_module
        from langchain_core.runnables import RunnableLambda

        def _broken_create(spec, **kwargs):
            def _fail(_state):
                raise RuntimeError("eval-injected subagent failure")

            return RunnableLambda(_fail)

        subagents_module.create_sub_agent = _broken_create  # type: ignore[assignment]

    else:
        return {"passed": False, "detail": f"未知组件：{component}", "scores": {}}

    trace = await runner.run_turns([str(case.get("input") or "")])
    answer_ok = bool(trace.answer.strip())
    log_ok = _has_log(logs, f"component={component}")
    errors_ok = not trace.errors
    problems: list[str] = []
    if not answer_ok:
        problems.append("最终回答为空")
    if not log_ok:
        problems.append(f"未捕获 component={component} 降级日志")
    if not errors_ok:
        problems.append("; ".join(trace.errors))
    return {
        "passed": not problems,
        "detail": "; ".join(problems) or "降级生效且回答非空",
        "scores": {},
        "answer": trace.answer[:500],
        "subagents": trace.subagents,
        "tools": trace.tool_names,
    }


async def _main(case: dict[str, Any]) -> dict[str, Any]:
    collector = _Collector()
    logging.getLogger().addHandler(collector)
    logging.getLogger().setLevel(logging.WARNING)
    try:
        if str(case.get("component")) == "checkpoint":
            outcome = await _run_checkpoint(case, collector.messages)
        else:
            outcome = await _run_agent_case(case, collector.messages)
    except Exception as exc:
        outcome = {
            "passed": False,
            "detail": f"{type(exc).__name__}: {exc}",
            "scores": {},
        }
    outcome["id"] = str(case.get("id") or "")
    outcome["suite"] = "degrade"
    outcome["component"] = str(case.get("component") or "")
    return outcome


if __name__ == "__main__":
    payload = json.loads(sys.argv[1])
    result = asyncio.run(_main(payload))
    print(json.dumps(result, ensure_ascii=False))
