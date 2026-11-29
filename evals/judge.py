"""裁判模型适配：复用 langchain-openai，避免再配置一套供应商凭据。

裁判模型必须通过 EVAL_JUDGE_MODEL 独立指定，未配置时直接报错，
不静默回退到业务模型，避免“模型给自己打分”的偏差。
"""
from __future__ import annotations

import os

from deepeval.models import DeepEvalBaseLLM
from langchain_openai import ChatOpenAI

from evals.bootstrap import ensure_env

_JUDGE: "LangChainJudge | None" = None


class JudgeNotConfigured(RuntimeError):
    """未配置裁判模型时抛出。"""


def judge_configured() -> bool:
    """是否已配置裁判模型。"""
    ensure_env()
    return bool(os.getenv("EVAL_JUDGE_MODEL", "").strip())


def _resolve_default(key: str, fallback: str) -> str:
    """优先读取评测专用变量，其次回退到业务 OPENAI_* 配置。"""
    from app.core.config import settings

    return os.getenv(key) or getattr(settings, fallback)


class LangChainJudge(DeepEvalBaseLLM):
    """用 ChatOpenAI 包装出的 DeepEval 裁判模型。"""

    def __init__(self) -> None:
        ensure_env()
        model = os.getenv("EVAL_JUDGE_MODEL", "").strip()
        if not model:
            raise JudgeNotConfigured(
                "未配置 EVAL_JUDGE_MODEL。请在 backend/.env 或 CI Secrets 中指定一个独立的裁判模型。"
            )
        api_key = _resolve_default("EVAL_JUDGE_API_KEY", "OPENAI_API_KEY")
        base_url = os.getenv("EVAL_JUDGE_BASE_URL") or _resolve_default(
            "EVAL_JUDGE_BASE_URL", "OPENAI_API_BASE"
        )
        temperature = float(os.getenv("EVAL_JUDGE_TEMPERATURE", "0"))
        self._client = ChatOpenAI(
            model=model,
            api_key=api_key,
            base_url=base_url,
            temperature=temperature,
        )

    def load_model(self):
        return self._client

    def generate(self, prompt: str) -> str:
        return str(self._client.invoke(prompt).content)

    async def a_generate(self, prompt: str) -> str:
        result = await self._client.ainvoke(prompt)
        return str(result.content)

    def get_model_name(self) -> str:
        return str(self._client.model_name)


def get_judge() -> LangChainJudge:
    """返回裁判模型单例。"""
    global _JUDGE
    if _JUDGE is None:
        _JUDGE = LangChainJudge()
    return _JUDGE
