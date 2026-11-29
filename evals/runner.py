"""进程内驱动 Agent 并采集轨迹。

只复用现有公开入口：get_agent() 与 astream_events，不修改业务代码。
"""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from typing import Any

from evals.bootstrap import ensure_env

ensure_env()

from langgraph.types import Command  # noqa: E402

from app.agent.degrade import reset_request_degrade  # noqa: E402
from app.agent.harness import get_agent  # noqa: E402
from app.agent.registry import _DOMAIN_SUBAGENTS  # noqa: E402
from app.services.checkpoint_store import setup_checkpointer  # noqa: E402
from app.services.interrupts import (  # noqa: E402
    build_resume_value,
    interrupt_kind,
    pending_actions,
)

# 已知子 Agent 名称，用于从 checkpoint_ns 前缀识别路由
_SUBAGENT_NAMES = {"car_model_expert", *(row[0] for row in _DOMAIN_SUBAGENTS)}

_MAX_TOOL_OUTPUT = 50000


@dataclass
class CaseTrace:
    """单条用例的执行轨迹。"""

    thread_id: str
    answer: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    subagents: list[str] = field(default_factory=list)
    retrieval_context: list[str] = field(default_factory=list)
    interrupt_value: Any = None
    interrupt_kind: str = ""
    errors: list[str] = field(default_factory=list)

    @property
    def tool_names(self) -> list[str]:
        return [str(call["name"]) for call in self.tool_calls]

    @property
    def interrupted(self) -> bool:
        return self.interrupt_value is not None


def _config(thread_id: str) -> dict[str, Any]:
    return {
        "configurable": {"thread_id": thread_id},
        "run_name": "eval",
        "tags": ["car-sales-agent", "eval"],
        "metadata": {"thread_id": thread_id, "scenario": "eval"},
    }


def _event_subagent(meta: dict[str, Any]) -> str | None:
    """从子图 checkpoint_ns 前缀提取子 Agent 名称。"""
    ns = str((meta or {}).get("checkpoint_ns") or "")
    if not ns:
        return None
    head = ns.split(":", 1)[0]
    return head if head in _SUBAGENT_NAMES else None


def _is_main_graph(meta: dict[str, Any]) -> bool:
    """主图事件：checkpoint_ns 为空或以 model: 开头，与 /api/chat/stream 一致。"""
    ns = str((meta or {}).get("checkpoint_ns") or "")
    return not ns or ns.startswith("model:")


def _parse_retrieval(output: str) -> list[str]:
    """从知识库工具返回的 JSON 中提取检索片段。"""
    try:
        payload = json.loads(output)
    except (ValueError, TypeError):
        return []
    results = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(results, list):
        return []
    contexts: list[str] = []
    for item in results:
        if isinstance(item, dict) and item.get("content"):
            contexts.append(str(item["content"]))
    return contexts


async def _consume(stream, trace: CaseTrace) -> None:
    """消费事件流，聚合主图回答并采集工具与子 Agent 轨迹。"""
    pending: dict[str, dict[str, Any]] = {}
    async for event in stream:
        etype = event.get("event")
        data = event.get("data") or {}
        meta = event.get("metadata") or {}

        subagent = _event_subagent(meta)
        if subagent and subagent not in trace.subagents:
            trace.subagents.append(subagent)

        if etype == "on_chat_model_stream":
            if not _is_main_graph(meta):
                continue
            chunk = data.get("chunk")
            text = getattr(chunk, "content", "") if chunk is not None else ""
            if isinstance(text, list):
                text = "".join(
                    str(item.get("text", "")) if isinstance(item, dict) else str(item)
                    for item in text
                )
            if text:
                trace.answer += str(text)
        elif etype == "on_tool_start":
            run_id = str(event.get("run_id") or "")
            name = str(event.get("name") or data.get("name") or "")
            args = data.get("input") if isinstance(data.get("input"), dict) else {}
            pending[run_id] = {"name": name, "args": args, "output": ""}
            if name == "task":
                target = str(args.get("subagent_type") or args.get("name") or "")
                if target in _SUBAGENT_NAMES and target not in trace.subagents:
                    trace.subagents.append(target)
        elif etype == "on_tool_end":
            run_id = str(event.get("run_id") or "")
            record = pending.pop(run_id, None)
            if record is None:
                record = {
                    "name": str(event.get("name") or data.get("name") or ""),
                    "args": {},
                    "output": "",
                }
            record["output"] = str(data.get("output") or "")[:_MAX_TOOL_OUTPUT]
            trace.tool_calls.append(record)
            if record["name"] == "search_knowledge_base":
                trace.retrieval_context.extend(_parse_retrieval(record["output"]))


async def _capture_interrupt(agent, config: dict[str, Any], trace: CaseTrace) -> None:
    """流结束后读取图状态，记录待处理的中断。"""
    state = await agent.aget_state(config)
    for task in getattr(state, "tasks", []) or []:
        for interrupt in getattr(task, "interrupts", []) or []:
            trace.interrupt_value = interrupt.value
            trace.interrupt_kind = interrupt_kind(interrupt.value)
            return


async def ensure_ready() -> None:
    """初始化检查点（评测强制内存模式）并返回可用的 Agent。"""
    await setup_checkpointer()


async def run_turns(turns: list[str], thread_id: str | None = None) -> CaseTrace:
    """按顺序执行多轮用户消息，复用同一 thread，返回最后一轮结束后的轨迹。"""
    await ensure_ready()
    agent = get_agent()
    tid = thread_id or f"eval-{uuid.uuid4().hex[:12]}"
    config = _config(tid)
    trace = CaseTrace(thread_id=tid)
    for message in turns:
        reset_request_degrade()
        trace.answer = ""
        try:
            stream = agent.astream_events(
                {"messages": [{"role": "user", "content": message}]},
                config=config,
                version="v2",
            )
            await _consume(stream, trace)
        except Exception as exc:
            trace.errors.append(f"{type(exc).__name__}: {exc}")
            return trace
        await _capture_interrupt(agent, config, trace)
    return trace


async def resume(trace: CaseTrace, decision: str, message: str = "") -> CaseTrace:
    """按决策恢复中断，返回恢复后的轨迹。"""
    await ensure_ready()
    agent = get_agent()
    config = _config(trace.thread_id)
    state = await agent.aget_state(config)
    actions = pending_actions(state)
    if not actions:
        raise RuntimeError("该线程没有待处理的中断，无法恢复")
    value = build_resume_value(actions, decision, message)
    next_trace = CaseTrace(thread_id=trace.thread_id)
    try:
        stream = agent.astream_events(Command(resume=value), config=config, version="v2")
        await _consume(stream, next_trace)
    except Exception as exc:
        next_trace.errors.append(f"{type(exc).__name__}: {exc}")
        return next_trace
    await _capture_interrupt(agent, config, next_trace)
    return next_trace
