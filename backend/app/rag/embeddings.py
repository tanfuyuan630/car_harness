"""Embedding 组件：支持 DashScope 与私有部署两种后端，通过配置切换。

dashscope 模式复用业务模型的端点与密钥，保持原有行为；
private 模式使用独立的 RAG_EMBEDDING_BASE_URL / RAG_EMBEDDING_API_KEY，未配置端点时直接报错。
"""
from __future__ import annotations

from llama_index.embeddings.openai_like import OpenAILikeEmbedding

from app.core.config import settings

# 模块级单例缓存
_embedding: OpenAILikeEmbedding | None = None


def _resolve_endpoint() -> tuple[str, str]:
    """按后端类型解析 embedding 端点与密钥。"""
    provider = (settings.RAG_EMBEDDING_PROVIDER or "dashscope").strip().lower()
    if provider == "private":
        if not settings.RAG_EMBEDDING_BASE_URL:
            raise ValueError("RAG_EMBEDDING_PROVIDER=private 时必须配置 RAG_EMBEDDING_BASE_URL")
        return settings.RAG_EMBEDDING_BASE_URL, settings.RAG_EMBEDDING_API_KEY or "EMPTY"
    if provider != "dashscope":
        raise ValueError(f"不支持的 RAG_EMBEDDING_PROVIDER：{provider}")
    return (
        settings.RAG_EMBEDDING_BASE_URL or settings.OPENAI_API_BASE,
        settings.RAG_EMBEDDING_API_KEY or settings.OPENAI_API_KEY,
    )


def get_embedding() -> OpenAILikeEmbedding:
    """获取 Embedding 实例，首次调用时按配置创建并缓存。"""
    global _embedding
    if _embedding is None:
        api_base, api_key = _resolve_endpoint()
        _embedding = OpenAILikeEmbedding(
            model_name=settings.RAG_EMBEDDING_MODEL,
            api_base=api_base,
            api_key=api_key,
            embed_batch_size=10,
        )
    return _embedding
