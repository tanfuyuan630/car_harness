"""评测环境引导：必须在导入 app.* 之前调用 ensure_env()。

app.core.config 在导入时即实例化 Settings，因此环境变量、sys.path 与工作目录
必须在本模块中提前就绪。评测强制使用内存检查点与内存文件系统，不连接 Redis/MySQL。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

_EVALS_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _EVALS_DIR.parent
_BACKEND_DIR = _REPO_ROOT / "backend"
_RUNTIME_DIR = _EVALS_DIR / ".runtime"

_READY = False


def _load_env_file(path: Path) -> None:
    """把 .env 的键值写入进程环境变量，不覆盖已存在的真实环境变量。"""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


def ensure_env() -> Path:
    """初始化评测环境并返回 backend 目录路径。幂等，可反复调用。"""
    global _READY
    if _READY:
        return _BACKEND_DIR

    # 评测强隔离：忽略 .env 中的 Redis/本地文件系统配置
    os.environ["CHECKPOINTER_TYPE"] = "memory"
    os.environ["FILESYSTEM_BACKEND"] = "memory"
    os.environ["WORKSPACE_DIR"] = str(_RUNTIME_DIR / "workspace")
    # DeepEval 关闭遥测与自动 dotenv，避免读取到非评测配置
    os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "1")
    os.environ.setdefault("DEEPEVAL_DISABLE_DOTENV", "1")
    # 评测不写 LangSmith，避免未配置 tracer 时产生大量告警
    os.environ["LANGCHAIN_TRACING_V2"] = "false"
    os.environ["LANGSMITH_TRACING"] = "false"

    _load_env_file(_BACKEND_DIR / ".env")

    _RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    (_RUNTIME_DIR / "workspace").mkdir(parents=True, exist_ok=True)

    backend = str(_BACKEND_DIR)
    if backend not in sys.path:
        sys.path.insert(0, backend)
    os.chdir(_BACKEND_DIR)
    _READY = True
    return _BACKEND_DIR


def repo_root() -> Path:
    return _REPO_ROOT


def evals_dir() -> Path:
    return _EVALS_DIR
