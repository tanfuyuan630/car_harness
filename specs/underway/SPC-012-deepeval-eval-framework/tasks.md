# DeepEval 评测框架 - Implementation Plan

## Task 1: 评测目录与引导隔离
- **Status**: `completed`
- **Priority**: high
- **Depends On**: None
- **Description**:
  - 新建顶层 `evals/` 目录及 `evals/suites/__init__.py`
  - 新建 `evals/bootstrap.py`：写入 `CHECKPOINTER_TYPE=memory`、`FILESYSTEM_BACKEND=memory`、`WORKSPACE_DIR=evals/.runtime/workspace`，注入 `backend/` 到 `sys.path`，`chdir` 到 `backend/`
  - 提供幂等 `ensure_env()`，保证在导入 `app.*` 前执行
  - `.gitignore` 增加 `evals/reports/`、`evals/.runtime/`
- **Acceptance Criteria Addressed**: AC-07、AC-09
- **Test Requirements**:
  - `manual` TR-1.1: 在 `ensure_env()` 后导入 `app.core.config.settings`，确认 `CHECKPOINTER_TYPE=memory`、`FILESYSTEM_BACKEND=memory`
  - `manual` TR-1.2: 运行后 `backend/workspace` 无新增文件

## Task 2: judge 模型适配与配置
- **Status**: `completed`
- **Priority**: high
- **Depends On**: Task 1
- **Description**:
  - 新建 `evals/config.py`：默认阈值（忠实度 0.7、相关性 0.7）、judge 开关、用例上限
  - 新建 `evals/judge.py`：实现 `LangChainJudge(DeepEvalBaseLLM)`，包装 `ChatOpenAI`，同时实现 `generate` 与 `a_generate`
  - 读取 `EVAL_JUDGE_MODEL`（必填）、`EVAL_JUDGE_BASE_URL`、`EVAL_JUDGE_API_KEY`、`EVAL_JUDGE_TEMPERATURE`
  - 提供 `get_judge()` 单例与 `judge_configured()`；未配置模型时抛出明确异常
  - `backend/.env.example` 增加上述四项配置及用途说明
- **Acceptance Criteria Addressed**: AC-02
- **Test Requirements**:
  - `manual` TR-2.1: 未配置 `EVAL_JUDGE_MODEL` 时运行质量套件，退出码为 2 且提示明确
  - `manual` TR-2.2: 配置后 `get_judge().generate("你好")` 返回非空文本

## Task 3: agent 轨迹采集
- **Status**: `completed`
- **Priority**: high
- **Depends On**: Task 1
- **Description**:
  - 新建 `evals/runner.py`，实现 `async def run_case(case) -> CaseTrace`
  - 使用 `agent.astream_events`，按 `checkpoint_ns` 规则过滤子图事件，聚合主图 token 为 `answer`
  - 采集 `tool_calls`（name/args/output）、`subagents`（子图 ns 前缀去重）、`retrieval_context`（`search_knowledge_base` 结果 JSON 的 `results[*].content`）、`interrupt`
  - 实现 `resume(trace, decision)`，用 `Command(resume=...)` 续跑同一 `thread_id`
  - 支持多轮：按顺序传入多条 user message，复用同一 `thread_id`
  - 每条用例生成唯一 `thread_id`
- **Acceptance Criteria Addressed**: AC-04、AC-05
- **Test Requirements**:
  - `manual` TR-3.1: 单车测试问句能采集到工具调用与最终回答
  - `manual` TR-3.2: 多轮追问能复用同一 thread，第二轮回答能引用第一轮信息

## Task 4: 回答质量套件
- **Status**: `completed`
- **Priority**: high
- **Depends On**: Task 2、Task 3
- **Description**:
  - 新建 `evals/metrics.py`：构造 `FaithfulnessMetric`、`AnswerRelevancyMetric`，以及中文 `GEval`（不编造价格/配置、建议可执行、销售话术合规）
  - 新建 `evals/suites/quality.py`：加载用例、调用 runner、计算指标、合并关键字断言
  - 新建 `evals/datasets/quality.yaml`：10 条，覆盖车型推荐、车型对比、价格配置、保险理赔、保险投保、保养维修、售后政策、公司信息、到店路线、跨领域复合问题
  - 无检索上下文的用例跳过忠实度指标并在报告中标注
- **Acceptance Criteria Addressed**: AC-03
- **Test Requirements**:
  - `manual` TR-4.1: 10 条用例全部执行完成，报告含三项指标分数
  - `manual` TR-4.2: 人为构造一条编造价格的回答，GEval 判定为失败

## Task 5: 路由与工具调用套件
- **Status**: `completed`
- **Priority**: high
- **Depends On**: Task 3
- **Description**:
  - 新建 `evals/suites/routing.py`：按 `expect_subagent`、`expect_tools`、`forbid_tools` 做确定性断言，不调用 judge
  - 新建 `evals/datasets/routing.yaml`：10 条，覆盖现有 8 个领域子 Agent 与 2 条主 Agent 直答
  - 失败时输出实际子 Agent 列表与工具调用链
- **Acceptance Criteria Addressed**: AC-04
- **Test Requirements**:
  - `manual` TR-5.1: 保险理赔问句被路由到 `insurance_claims_agent`
  - `manual` TR-5.2: 纯闲聊问句不调用任何领域工具

## Task 6: 多轮与中断恢复套件
- **Status**: `completed`
- **Priority**: high
- **Depends On**: Task 3
- **Description**:
  - 新建 `evals/suites/interrupt.py`：断言中断工具名、执行 resume、断言恢复后回答与关键字
  - 新建 `evals/datasets/interrupt.yaml`：10 条，覆盖 `ask_user_for_input`、最终推荐审批 approve/reject、多轮追问上下文
  - 多轮用例断言后续回答包含前文提到的车型或预算信息
- **Acceptance Criteria Addressed**: AC-05
- **Test Requirements**:
  - `manual` TR-6.1: 信息不足的问句触发 `ask_user_for_input`，补充信息后返回完整回答
  - `manual` TR-6.2: 最终推荐审批 reject 后，回答不输出被拒绝的方案

## Task 7: 降级场景套件
- **Status**: `completed`
- **Priority**: high
- **Depends On**: Task 3
- **Description**:
  - 新建 `evals/suites/degrade.py`：按组件实现故障注入上下文管理器
  - 模型：替换模型调用抛异常，断言逐级降档且回答非空
  - RAG：让 `rag_service.retrieve` 抛异常，断言工具返回空结果与 `[Degrade] component=rag`
  - 检查点：独立子进程设置 `CHECKPOINTER_TYPE=redis` 且端口不可用，断言改用内存检查点
  - 子 Agent：令领域子 Agent 失败，断言主 Agent 仍产出回答
  - 新建 `evals/datasets/degrade.yaml`：四类组件共 10 条
- **Acceptance Criteria Addressed**: AC-06
- **Test Requirements**:
  - `manual` TR-7.1: 四类注入均触发对应降级标记，且最终回答非空
  - `manual` TR-7.2: 检查点用例在独立子进程执行，不污染主进程

## Task 8: HTTP 端到端套件
- **Status**: `completed`
- **Priority**: low
- **Depends On**: Task 3
- **Description**:
  - 新建 `evals/suites/http_e2e.py`：校验 `/api/health` 与登录后 `/api/chat`
  - 通过 `EVAL_HTTP_BASE_URL`、`EVAL_HTTP_USERNAME`、`EVAL_HTTP_PASSWORD` 配置
  - 未配置或未传 `--with-http` 时整组 `skipped`，不计入失败
- **Acceptance Criteria Addressed**: AC-08
- **Test Requirements**:
  - `manual` TR-8.1: 服务在线时两条用例通过
  - `manual` TR-8.2: 服务离线且未传 `--with-http` 时整组跳过，不报错

## Task 9: CLI 入口与报告
- **Status**: `completed`
- **Priority**: high
- **Depends On**: Task 4、Task 5、Task 6、Task 7、Task 8
- **Description**:
  - 新建 `evals/run.py`：解析 `--suite`、`--limit`、`--dry-run`、`--with-http`、`--output`、阈值参数
  - 逐条打印进度与结果，汇总输出 `evals/reports/{时间戳}.json` 与 `.md`
  - Markdown 含总表（套件、通过数、指标均值）与失败明细（期望 vs 实际）
  - 退出码：全通过 0，存在失败 1，配置错误 2
  - `--dry-run` 校验数据集字段完整性与 ID 唯一性
- **Acceptance Criteria Addressed**: AC-01、AC-08
- **Test Requirements**:
  - `manual` TR-9.1: `--dry-run` 输出 40 条用例统计且无模型调用
  - `manual` TR-9.2: 全量运行后报告文件存在且内容与终端输出一致

## Task 10: 基线快照与回归对比
- **Status**: `pending`
- **Priority**: high
- **Depends On**: Task 9
- **Description**:
  - `run.py` 增加 `--update-baseline`：全量运行成功后写入 `evals/baseline.json`（version、created_at、commit、suites 汇总、cases 明细）
  - 基线只记录通过状态与指标分数，不记录回答原文与密钥
  - 新建 `evals/compare.py`：读取基线 JSON 与当前报告 JSON，输出 Markdown 对比报告
  - 对比内容：套件总表（当前值 + 变化量）、用例翻转（通过转失败/失败转通过）、新增与缺失用例、回归明细
  - 回归判定：通过转失败、指标均值下降超过 `--max-drop`（默认 0.05）、基线用例缺失
  - 退出码：无回归 0，有回归 1；`--no-fail` 时恒为 0
  - 在 main 上执行一次 `--update-baseline` 并把 `evals/baseline.json` 提交入库
- **Acceptance Criteria Addressed**: AC-11
- **Test Requirements**:
  - `manual` TR-10.1: 篡改一条当前结果为失败后，`compare.py` 判定为回归并返回 1
  - `manual` TR-10.2: 人为下调一条指标均值 0.06，报告显示负变化且判定为回归

## Task 11: .doc 转换跨平台改造
- **Status**: `completed`
- **Priority**: high
- **Depends On**: None
- **Description**:
  - `backend/app/rag/doc_loader.py` 顶层移除 `pythoncom`、`win32com.client`，改为函数内延迟导入
  - `_convert_doc_to_docx` 按平台分流：Windows 保持 Word COM；非 Windows 调用 `soffice --headless --convert-to docx --outdir <目标目录> <源文件>`
  - 校验返回码与目标文件存在且非空；`soffice` 缺失时抛出明确异常，提示安装 LibreOffice
  - 魔数检测、缓存新鲜度、领域映射、元数据与 docx 读取逻辑保持不变
- **Acceptance Criteria Addressed**: AC-17
- **Test Requirements**:
  - `manual` TR-11.1: Windows 本地构建知识库，文档数量与改造前一致
  - `manual` TR-11.2: Linux 环境（CI）成功转换 5 个 `.doc`，知识库文档数量与 Windows 一致

## Task 12: GitHub Actions 自动回归
- **Status**: `completed`
- **Priority**: high
- **Depends On**: Task 10、Task 11
- **Description**:
  - 新建 `.github/workflows/eval-regression.yml`
  - 触发：`pull_request` 与 `push`(main) 且 paths 命中 `backend/app/agent/**`、`backend/app/rag/**`、`backend/app/core/config.py`、`backend/.env.example`、`data/docs/**`、`data/insurance/**`、`evals/**`；另加 `workflow_dispatch`（输入 suite）
  - `runs-on: ubuntu-latest`，Python 3.13；安装 `libreoffice-writer` 供 `.doc` 转换
  - 缓存 pip、`backend/.cache/rag_docs`、`data/chroma_db`，key 含 requirements 与知识库内容哈希
  - 从 base 分支读取基线：`git show origin/<base_ref>:evals/baseline.json`
  - 运行 `python evals/run.py --suite all --output evals/reports/current`
  - 运行 `python evals/compare.py`，把 Markdown 追加到 `$GITHUB_STEP_SUMMARY`
  - 上传 `evals/reports/` artifact，保留 30 天，`if: always()`
  - Secrets 缺失时跳过评测并在 Summary 说明，job 不报红
  - 仅申请 `contents: read`；`concurrency` 按 PR 分组取消旧运行；`timeout-minutes: 40`
  - 回归时 job 失败；报告与 artifact 始终产出
- **Acceptance Criteria Addressed**: AC-12、AC-13、AC-14、AC-15、AC-16
- **Test Requirements**:
  - `manual` TR-12.1: 创建命中路径的 PR，流水线自动触发并完成评测与对比
  - `manual` TR-12.2: 仅改 README 的 PR 不触发评测
  - `manual` TR-12.3: 人为制造回归后 job 变红，Step Summary 与 artifact 仍有完整报告

## Task 13: 依赖、文档与回归
- **Status**: `completed`
- **Priority**: medium
- **Depends On**: Task 9、Task 10、Task 12
- **Description**:
  - 新建 `evals/requirements.txt`，声明 `deepeval` 依赖
  - `.gitignore` 补充 `evals/reports/`、`evals/.runtime/`
  - 安装依赖并跑通 `--dry-run` 与质量、路由、中断三套件
  - 确认 `pytest` 默认收集结果不变
  - `git diff --stat` 确认 `backend/app/**` 仅 `doc_loader.py` 有改动
  - Spec 归档时同步更新 `README.md` 的主要功能与目录结构
- **Acceptance Criteria Addressed**: AC-09、AC-10
- **Test Requirements**:
  - `manual` TR-13.1: `pyenv exec python -m pytest -q` 结果与改造前一致
  - `manual` TR-13.2: `git diff --stat` 中 `backend/app/` 只有 `rag/doc_loader.py`

## 验证记录

### 已通过

- 数据集校验：`pyenv exec python evals/run.py --dry-run` 通过，4 个套件共 40 条用例，ID 全局唯一、必填字段完整。
- 编译检查：`pyenv exec python -m compileall evals backend\app` 通过。
- 轨迹采集冒烟：单条路由用例可进程内驱动 Agent 并产出回答与工具轨迹，报告正常写入 `evals/reports/`。
- 回归对比：用伪造基线与当前结果验证 `compare.py`，可识别“通过转失败”和 faithfulness 0.9→0.8 的指标下降，退出码为 1。
- 降级检查点：d-09（Redis 端口不可达）与 d-10（强制降级）均通过，断言使用内存检查点且出现 `component=checkpoint` 日志。
- pytest 回归：`backend/tests` 仅 `test_registry.py::test_subagents_skip_domains_when_rag_disabled` 失败（`KeyError: 'system_prompt'`）；该测试与本次改动无关，属既有失败，其余用例通过。
- 业务改动范围：`git diff --stat` 显示 `backend/app` 仅 `rag/doc_loader.py` 被修改。
- 文档与配置：README 已补充评测与回归章节、目录结构、运行命令与配置项；`backend/.env.example` 与 `.gitignore` 已同步。

### 受限未完成

- 业务模型返回 `403 Free quota exhausted`，无法完成质量、路由、中断套件以及模型/RAG/子 Agent 降级用例的真实运行，因此尚未生成 `evals/baseline.json`。
- 额度恢复后需执行：
  1. `pyenv exec python evals/run.py --suite all --update-baseline`
  2. `pyenv exec python evals/run.py --suite all --output evals/reports/current`
  3. `pyenv exec python evals/compare.py --baseline evals/baseline.json --current evals/reports/current.json`
- GitHub Actions 工作流已落盘，尚未在 GitHub 上实际触发验证。
