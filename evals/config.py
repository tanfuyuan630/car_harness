"""评测配置：阈值、并发与路径常量。"""
from __future__ import annotations

from evals.bootstrap import evals_dir, repo_root

# 质量指标默认通过阈值
DEFAULT_FAITHFULNESS_THRESHOLD = 0.7
DEFAULT_RELEVANCY_THRESHOLD = 0.7
DEFAULT_GEVAL_THRESHOLD = 0.7

# 回归判定：指标均值允许的最大下降幅度
DEFAULT_MAX_DROP = 0.05

DATASETS_DIR = evals_dir() / "datasets"
REPORTS_DIR = evals_dir() / "reports"
BASELINE_PATH = evals_dir() / "baseline.json"

# 四类套件的数据集文件
SUITE_FILES = {
    "quality": DATASETS_DIR / "quality.yaml",
    "routing": DATASETS_DIR / "routing.yaml",
    "interrupt": DATASETS_DIR / "interrupt.yaml",
    "degrade": DATASETS_DIR / "degrade.yaml",
}

ALL_SUITES = list(SUITE_FILES)
