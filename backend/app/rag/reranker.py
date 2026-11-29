"""Rerank 组件：支持 DashScope SDK 与私有部署两种后端，通过配置切换。

dashscope 模式调用 DashScope 文本重排 SDK；private 模式调用私有部署的 OpenAI 兼容
POST /rerank 接口。两种实现对外都提供 postprocess_nodes 方法。
"""
from __future__ import annotations

import requests
from llama_index.core.schema import NodeWithScore, QueryBundle
from llama_index.postprocessor.dashscope_rerank import DashScopeRerank

from app.core.config import settings

# 模块级单例缓存
_reranker: DashScopeRerank | PrivateReranker | None = None


class PrivateReranker:
    """调用私有部署的 OpenAI 兼容 /rerank 接口对召回结果重排。"""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        top_n: int,
        timeout: float = 30.0,
    ) -> None:
        self._url = f"{base_url.rstrip('/')}/rerank"
        self._api_key = api_key
        self._model = model
        self._top_n = top_n
        self._timeout = timeout

    def postprocess_nodes(
        self,
        nodes: list[NodeWithScore],
        query_bundle: QueryBundle | None = None,
    ) -> list[NodeWithScore]:
        """请求私有 rerank 接口并按返回的 relevance_score 重排、截断。"""
        if not nodes:
            return []

        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        payload = {
            "model": self._model,
            "query": query_bundle.query_str if query_bundle else "",
            "documents": [node.node.get_content() for node in nodes],
            "top_n": self._top_n,
        }
        resp = requests.post(self._url, json=payload, headers=headers, timeout=self._timeout)
        resp.raise_for_status()

        ranked: list[NodeWithScore] = []
        for item in resp.json().get("results") or []:
            index = int(item.get("index", -1))
            if 0 <= index < len(nodes):
                ranked.append(
                    NodeWithScore(
                        node=nodes[index].node,
                        score=float(item.get("relevance_score", 0.0)),
                    )
                )
        return ranked[: self._top_n]


def get_reranker() -> DashScopeRerank | PrivateReranker:
    """获取 Reranker 实例，首次调用时按配置创建并缓存。"""
    global _reranker
    if _reranker is None:
        provider = (settings.RAG_RERANK_PROVIDER or "dashscope").strip().lower()
        if provider == "private":
            if not settings.RAG_RERANK_BASE_URL:
                raise ValueError("RAG_RERANK_PROVIDER=private 时必须配置 RAG_RERANK_BASE_URL")
            _reranker = PrivateReranker(
                base_url=settings.RAG_RERANK_BASE_URL,
                api_key=settings.RAG_RERANK_API_KEY or "EMPTY",
                model=settings.RAG_RERANK_MODEL,
                top_n=settings.RAG_RERANK_TOP_N,
            )
        elif provider == "dashscope":
            _reranker = DashScopeRerank(
                model=settings.RAG_RERANK_MODEL,
                top_n=settings.RAG_RERANK_TOP_N,
                api_key=settings.RAG_RERANK_API_KEY or settings.OPENAI_API_KEY,
            )
        else:
            raise ValueError(f"不支持的 RAG_RERANK_PROVIDER：{provider}")
    return _reranker
