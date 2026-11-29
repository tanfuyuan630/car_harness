"""模型响应内重复工具调用去重。

部分模型在并行工具调用时会重复生成参数完全相同的调用（例如同一次响应里对同一批
车型 ID 调用两次 compare_cars），重复执行会让工具返回与上下文成倍增长。该中间件
在模型响应返回后按「工具名 + 参数」去重，只保留第一个调用。
"""
from __future__ import annotations

import json
import logging
from typing import Any

from langchain.agents.middleware.types import AgentMiddleware, ModelResponse
from langchain_core.messages import AIMessage

logger = logging.getLogger(__name__)


def _tool_call_key(tool_call: dict[str, Any]) -> str:
    """生成工具调用的去重键：工具名 + 规范化参数。"""
    args = tool_call.get("args") or {}
    payload = json.dumps(args, ensure_ascii=False, sort_keys=True, default=str)
    return f"{tool_call.get('name', '')}:{payload}"


def _dedupe_response(response: ModelResponse) -> ModelResponse:
    """去掉响应中重复的 tool_calls，保留首次出现的调用。"""
    changed = False
    normalized: list[Any] = []
    for message in response.result:
        if not isinstance(message, AIMessage) or not message.tool_calls:
            normalized.append(message)
            continue

        seen: set[str] = set()
        unique_calls = []
        for tool_call in message.tool_calls:
            key = _tool_call_key(tool_call)
            if key in seen:
                continue
            seen.add(key)
            unique_calls.append(tool_call)

        if len(unique_calls) == len(message.tool_calls):
            normalized.append(message)
            continue

        changed = True
        logger.info(
            "[工具去重] %s 调用 %d 个，去重后保留 %d 个",
            message.tool_calls[0].get("name", ""),
            len(message.tool_calls),
            len(unique_calls),
        )
        normalized.append(message.model_copy(update={"tool_calls": unique_calls}))

    if not changed:
        return response
    return ModelResponse(
        result=normalized,
        structured_response=response.structured_response,
    )


class DedupeToolCallsMiddleware(AgentMiddleware):
    """同一次模型响应内相同参数的 tool_calls 只保留第一个。"""

    def wrap_model_call(self, request, handler):
        return _dedupe_response(handler(request))

    async def awrap_model_call(self, request, handler):
        return _dedupe_response(await handler(request))
