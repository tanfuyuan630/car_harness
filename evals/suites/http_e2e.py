"""HTTP 端到端套件：默认跳过，需要服务、MySQL 与 Redis 在线。"""
from __future__ import annotations

import os
import uuid
from typing import Any

from evals.suites.common import make_result

_SKIP_REASON = "未启用 HTTP 套件或缺少 EVAL_HTTP_BASE_URL/EVAL_HTTP_USERNAME/EVAL_HTTP_PASSWORD"


def _skipped(detail: str) -> list[dict[str, Any]]:
    return [
        make_result("h-01", "http", True, detail=f"skipped: {detail}", skipped=True),
        make_result("h-02", "http", True, detail=f"skipped: {detail}", skipped=True),
    ]


async def evaluate(with_http: bool = False, **_ignored: Any) -> list[dict[str, Any]]:
    """执行 HTTP 端到端用例；未启用时整组跳过。"""
    base = os.getenv("EVAL_HTTP_BASE_URL", "").rstrip("/")
    user_id = os.getenv("EVAL_HTTP_USERNAME", "")
    password = os.getenv("EVAL_HTTP_PASSWORD", "")
    if not with_http or not base or not user_id or not password:
        return _skipped(_SKIP_REASON)

    import requests

    results: list[dict[str, Any]] = []

    try:
        resp = requests.get(f"{base}/api/health", timeout=10)
        ok = resp.status_code == 200
        results.append(
            make_result(
                "h-01",
                "http",
                ok,
                detail=f"status={resp.status_code}",
            )
        )
    except Exception as exc:
        results.append(
            make_result("h-01", "http", False, detail=f"{type(exc).__name__}: {exc}")
        )
        return results

    try:
        login = requests.post(
            f"{base}/api/auth/login",
            json={"user_id": user_id, "user_pwd": password},
            timeout=10,
        )
        if login.status_code != 200:
            results.append(
                make_result(
                    "h-02",
                    "http",
                    False,
                    detail=f"登录失败 status={login.status_code} body={login.text[:200]}",
                )
            )
            return results
        token = str(login.json().get("token") or "")
        chat = requests.post(
            f"{base}/api/chat",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "thread_id": f"eval-http-{uuid.uuid4().hex[:8]}",
                "message": "你好，请用一句话介绍你自己。",
            },
            timeout=180,
        )
        content = ""
        if chat.status_code == 200:
            content = str(chat.json().get("content") or "")
        ok = chat.status_code == 200 and bool(content.strip())
        results.append(
            make_result(
                "h-02",
                "http",
                ok,
                detail=f"status={chat.status_code} content_len={len(content)}",
                answer=content[:500],
            )
        )
    except Exception as exc:
        results.append(
            make_result("h-02", "http", False, detail=f"{type(exc).__name__}: {exc}")
        )
    return results
