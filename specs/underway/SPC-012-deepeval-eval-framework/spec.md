# Spec: DeepEval 评测框架

## 1. Problem

项目当前只有 `backend/tests/` 下的 pytest 单元与集成测试，覆盖的是确定性逻辑（鉴权、检查点、降级、接口返回结构）。这类测试无法回答以下问题：

1. **回答质量无法量化**：prompt、子 Agent、RAG 检索参数调整后，回答是否更忠实于知识库、是否更切题，只能靠人工试用主观判断。
2. **路由正确性无法回归**：用户问保险理赔，是否被正确委派给 `insurance_claims_agent`；问车型对比，是否调用了正确的工具。现有测试只断言组件能跑通，不断言“选对了专家”。
3. **多轮与中断链路缺少端到端验收**：`ask_user_for_input`、最终推荐审批触发中断后恢复，是否产出可用回答，没有自动化用例。
4. **降级场景缺少可重复验证**：SPC-011 的降级验证是通过一次性故障注入脚本完成的，脚本未入库，无法在后续迭代中重复执行。
5. **缺少标准数据集**：没有固定问句集，每次评测口径不一致，结果无法纵向对比。

## 2. Users

- **开发者**：修改 prompt、模型档位、子 Agent 注册、RAG 参数后，用同一套用例做回归，判断质量是否退化。
- **产品/运营**：查看 Markdown 报告，了解当前 Agent 在典型销售场景中的表现。

## 3. Goals

1. 在项目顶层新增 `evals/` 评测框架，基于 DeepEval 指标，补齐 LLM 行为层面的质量评测。
2. 覆盖四类能力，每类 10 条基准用例，合计 40 条：
   - 回答质量（忠实度、相关性、中文 rubric）
   - 路由与工具调用（子 Agent 选择、工具调用）
   - 多轮与中断恢复
   - 降级场景（四类依赖故障注入）
3. 评测结果可重复、可纵向对比：输出带时间戳的 JSON 与 Markdown 报告，并以入库的 `evals/baseline.json` 作为对比基准。
4. 与现有 pytest 完全隔离：不进入 `pytest` 默认收集，不拖慢常规单测。
5. 评测过程不依赖真实 Redis 与 MySQL，本地一条命令可跑完主体用例。
6. 接入 GitHub Actions：修改 Prompt、Agent 逻辑、RAG 或知识库的 PR 自动跑回归，在 PR 页面输出与基线对比的报告，并对退化给出明确判定。

## 4. Non-Goals

- 不评测前端 UI、SSE 逐字渲染、飞书消息展示效果。
- 不接入 DeepEval 云平台（Confident AI）上传，不申请账号、不上传数据。
- 不做线上流量回放或用户真实会话采样。
- 不追求指标绝对分数，只用于同数据集下的纵向对比与阈值卡口。
- 不替换或合并现有 `backend/tests/` pytest 用例。
- 不新增前端页面、不做可视化看板。
- 不为评测修改业务代码；如发现必须的观测缺口，单独开 Spec 处理。
- CI 不自动更新或提交 `evals/baseline.json`：基线只能由人工在本地运行 `--update-baseline` 后提交，避免“用退化结果当基准”。
- CI 不自动合并、不自动关闭 PR，只输出检查结果与报告。
- 不在 CI 中运行 HTTP 端到端套件（需要 MySQL、Redis 与常驻服务）。

## 5. Constraints

- **目录位置**：评测代码位于仓库顶层 `evals/`，与 `backend/`、`frontend/` 平级。
- **最小业务改动**：评测只调用已有的 `app.agent.harness.ainvoke_agent`、`build_agent` 与 `agent.astream_events`。唯一允许的业务代码改动是 `backend/app/rag/doc_loader.py` 的 `.doc` 转换跨平台改造（见 FR-13），其余 `backend/app/**` 不改。
- **导入顺序**：`app.core.config` 在导入时即实例化 `Settings`，因此 `evals/bootstrap.py` 必须在任何 `app.*` 导入之前完成环境变量设置、`sys.path` 注入与工作目录切换。
- **环境隔离**：评测默认 `CHECKPOINTER_TYPE=memory`、`FILESYSTEM_BACKEND=memory`，`WORKSPACE_DIR` 指向临时目录；不连接 Redis、不写 MySQL、不污染 `backend/workspace`。
- **用例隔离**：每条用例使用独立 `thread_id`，避免多轮历史互相污染；多轮用例内部按轮次顺序复用同一 `thread_id`。
- **裁判模型独立**：judge 模型通过 `EVAL_JUDGE_MODEL`、`EVAL_JUDGE_BASE_URL`、`EVAL_JUDGE_API_KEY` 独立配置；未配置 `EVAL_JUDGE_MODEL` 时直接报错退出，不静默回退到业务模型。
- **成本可控**：支持 `--limit`、`--suite`、`--dry-run`（只打印用例不调用模型）。
- **环境**：Windows + PowerShell；解释器沿用 `PYTHON_EXE > pyenv exec python > python` 的解析顺序。
- **报告不入库**：`evals/reports/`、`evals/.runtime/` 加入 `.gitignore`；`evals/baseline.json` 入库。
- **CI 平台**：GitHub 托管 runner 均不含 Microsoft Office，因此 CI 使用 `ubuntu-latest`，通过 LibreOffice（`soffice --headless --convert-to docx`）转换旧版 `.doc`；Windows 本地继续使用 Word COM。`doc_loader.py` 需延迟导入 `pythoncom`/`win32com`，避免 Linux 导入即失败。
- **CI Python 版本与本地一致**：3.13（与开发机一致，避免依赖行为差异）。
- **CI 凭据**：业务模型与裁判模型的 key 只能来自 GitHub Secrets，禁止写入仓库；fork PR 拿不到 Secrets 时明确跳过评测并输出提示，不得判为失败。
- **基线只读**：PR 流水线读取的是 base 分支的 `evals/baseline.json`（`git show origin/<base_ref>:evals/baseline.json`），防止 PR 自行修改基线掩盖退化。

## 6. 目录结构

```
evals/
  bootstrap.py        # 环境变量、sys.path、cwd 初始化，必须最先导入
  config.py           # judge 配置、阈值、并发、默认模型
  judge.py            # DeepEvalBaseLLM 适配器，包装 langchain ChatOpenAI
  runner.py           # 进程内驱动 agent，采集轨迹与中断
  metrics.py          # Faithfulness、AnswerRelevancy、GEval 中文 rubric
  suites/
    __init__.py
    quality.py        # 回答质量
    routing.py        # 路由与工具调用
    interrupt.py      # 多轮与中断恢复
    degrade.py        # 降级场景
    http_e2e.py       # HTTP 端到端（默认跳过）
  datasets/
    quality.yaml      # 10 条
    routing.yaml      # 10 条
    interrupt.yaml    # 10 条
    degrade.yaml      # 10 条
  compare.py          # 基线与当前结果对比，输出回归判定
  baseline.json       # 人工更新的回归基线，入库
  reports/            # 运行产物，不入库
  run.py              # 唯一 CLI 入口
  requirements.txt    # deepeval 及评测专属依赖

.github/
  workflows/
    eval-regression.yml   # PR 自动回归与对比报告
```

## 7. Functional Requirements

### FR-1: 引导与环境隔离

新建 `evals/bootstrap.py`，在模块顶层按顺序完成：

1. 解析仓库根目录与 `backend/` 绝对路径。
2. `os.environ.setdefault` 写入 `CHECKPOINTER_TYPE=memory`、`FILESYSTEM_BACKEND=memory`，并把 `WORKSPACE_DIR` 指向 `evals/.runtime/workspace`。
3. `sys.path.insert(0, backend_dir)`。
4. `os.chdir(backend_dir)`，保证 `.env`、`DATA_DIR=../data` 等相对路径与后端运行一致。
5. 提供 `ensure_env()` 幂等函数，供 `run.py` 与各 suite 在导入 `app.*` 之前调用。

### FR-2: judge 适配

新建 `evals/judge.py`：

- 实现 `DeepEvalBaseLLM` 子类 `LangChainJudge`，内部持有 `ChatOpenAI`。
- 读取 `EVAL_JUDGE_MODEL`（必填）、`EVAL_JUDGE_BASE_URL`（默认取 `OPENAI_API_BASE`）、`EVAL_JUDGE_API_KEY`（默认取 `OPENAI_API_KEY`）、`EVAL_JUDGE_TEMPERATURE`（默认 0）。
- `generate` 与 `a_generate` 同时实现；`load_model` 返回内部客户端。
- 提供 `get_judge()` 单例，未配置 `EVAL_JUDGE_MODEL` 时抛出明确异常并提示补充 `.env`。
- 提供 `judge_configured() -> bool` 供 CLI 在 `--dry-run` 时跳过初始化。

### FR-3: 轨迹采集

新建 `evals/runner.py`，提供 `async def run_case(case: dict) -> CaseTrace`：

- 使用 `agent.astream_events(..., version="v2")` 驱动，与 `/api/chat/stream` 相同的过滤规则：只处理主图事件，`checkpoint_ns` 非空且不以 `model:` 开头时视为子图事件。
- `CaseTrace` 字段：`answer`（主图 token 聚合）、`tool_calls`（一次调用一个 `{name, args, output}`）、`subagents`（从子图 `checkpoint_ns` 前缀提取的去重列表）、`retrieval_context`（`search_knowledge_base` 返回 JSON 的 `results[*].content`）、`interrupt`（首个中断的值）、`degraded`（本次请求是否出现降级标记）。
- 中断场景支持 `resume(trace, decision)`：用 `Command(resume=...)` 继续同一 `thread_id`，返回新的 `CaseTrace`。
- 多轮场景支持逐步传入多个 user message，复用同一 `thread_id`。
- 每条用例结束不主动清理 checkpoint（内存检查点随进程结束释放）。

### FR-4: 质量套件

`evals/suites/quality.py` 与 `evals/datasets/quality.yaml`：

- 10 条覆盖：车型推荐、车型对比、价格与配置、保险理赔、保险投保、保养维修、售后政策、公司信息、到店路线、跨领域复合问题。
- 指标：
  - `FaithfulnessMetric`：使用 `retrieval_context`；无检索上下文的用例跳过该指标并在报告中标注。
  - `AnswerRelevancyMetric`：全部用例。
  - `GEval`：中文 criteria，评估“是否编造价格/配置、是否给出可执行建议、销售话术是否合规”。
- 数据集字段：`id`、`input`、`expected_keywords`（必须出现的关键信息，大小写不敏感）、`rubric`（可选用例级补充标准）、`skip_faithfulness`（无检索场景置 true）。
- 判定：三项指标均达到 `config.py` 阈值（默认 0.7），且 `expected_keywords` 全部命中才通过。

### FR-5: 路由套件

`evals/suites/routing.py` 与 `evals/datasets/routing.yaml`：

- 10 条覆盖现有 8 个领域子 Agent 与 2 条主 Agent 直答场景。
- 数据集字段：`id`、`input`、`expect_subagent`（可选）、`expect_tools`（可选，全部命中）、`forbid_tools`（可选，不得出现）。
- 纯确定性断言，不使用 LLM judge，保证结果稳定。
- 失败时报告实际 `subagents` 与 `tool_calls`，便于定位是提示词问题还是注册问题。

### FR-6: 中断套件

`evals/suites/interrupt.py` 与 `evals/datasets/interrupt.yaml`：

- 10 条覆盖：
  - `ask_user_for_input`：信息不足时触发，恢复后应产出可用回答。
  - 最终推荐审批：触发中断后 approve、reject 两种决策各若干条。
  - 多轮追问：上一轮中断恢复后，下一轮追问能沿用上下文。
- 数据集字段：`id`、`turns`（字符串数组）、`expect_interrupt`（预期中断的工具名）、`resume`（`approve` / `reject`）、`expect_keywords`。
- 断言：中断工具名一致；恢复后 `answer` 非空且命中关键字；多轮用例的历史信息在后续回答中体现。

### FR-7: 降级套件

`evals/suites/degrade.py` 与 `evals/datasets/degrade.yaml`：

- 10 条覆盖四类组件：
  - 模型：注入模型调用异常，断言逐级降档并最终产出回答。
  - RAG：令 `rag_service.retrieve` 抛异常，断言工具返回空结果、回答仍生成、出现 `[Degrade] component=rag`。
  - 检查点：`CHECKPOINTER_TYPE=redis` 且指向不可用端口，断言改用内存检查点。
  - 子 Agent：令某个领域子 Agent 执行失败，断言主 Agent 继续完成回答。
- 复用 `backend/tests/` 中已有的 monkeypatch 注入方式，按进程级配置与请求级注入区分：进程级（检查点）在独立子进程中执行，请求级（模型/RAG/子 Agent）在当前进程用上下文管理器临时替换。
- 断言维度：最终回答非空、捕获到对应组件的降级日志/状态、未抛出未处理异常。

### FR-8: HTTP 端到端套件（少量，默认关闭）

- 2 条用例：`/api/health` 返回正常；登录后调用 `/api/chat` 返回非空回答。
- 通过 `EVAL_HTTP_BASE_URL`、`EVAL_HTTP_USERNAME`、`EVAL_HTTP_PASSWORD` 配置；未配置或未传 `--with-http` 时整组标记 `skipped`，不计入失败。
- 该组需要 MySQL、Redis 与服务在线，属于可选验收，不进默认流程。

### FR-9: CLI 与报告

`evals/run.py`：

```text
python evals/run.py --suite all|quality|routing|interrupt|degrade
                    [--limit N] [--dry-run] [--with-http]
                    [--faithfulness-threshold 0.7] [--relevancy-threshold 0.7]
                    [--output evals/reports/current] [--update-baseline]
```

- 逐条执行并实时打印：用例 ID、通过/失败、指标分数、失败原因。
- `--output` 指定报告输出前缀，默认 `evals/reports/{YYYYMMDD-HHMMSS}`；CI 固定传 `evals/reports/current`。
- `--update-baseline` 在全部套件成功执行后写入 `evals/baseline.json`，仅限本地或手动运行。
- 汇总输出 `{output}.json` 与 `{output}.md`：
  - Markdown 含总表（套件、通过数/总数、指标均值）与失败明细（期望值 vs 实际值）。
- 退出码：全部通过为 0，存在失败为 1，配置错误为 2，便于后续接入 CI。
- `--dry-run` 只加载并校验数据集（字段完整性、ID 唯一），不调用任何模型。

### FR-10: 依赖与仓库同步

- `evals/requirements.txt` 声明 `deepeval`，装进后端现有解释器环境（评测需导入 app 全套依赖）。
- `.gitignore` 增加 `evals/reports/` 与 `evals/.runtime/`。
- `backend/.env.example` 增加 `EVAL_JUDGE_MODEL`、`EVAL_JUDGE_BASE_URL`、`EVAL_JUDGE_API_KEY`、`EVAL_JUDGE_TEMPERATURE` 四项，注明仅评测使用。
- Spec 完成归档时，按项目规约同步更新 `README.md` 的主要功能与目录结构章节。

### FR-11: 回归基线与对比

**基线文件 `evals/baseline.json`（入库）**，结构固定：

```json
{
  "version": 1,
  "created_at": "2026-11-29T10:00:00+08:00",
  "commit": "<生成时的 git commit>",
  "suites": {
    "quality": {"passed": 8, "total": 10, "metrics": {"faithfulness": 0.82, "answer_relevancy": 0.85, "geval": 0.79}}
  },
  "cases": {
    "q-01": {"passed": true, "scores": {"faithfulness": 0.9, "answer_relevancy": 0.88, "geval": 0.8}}
  }
}
```

- `run.py --update-baseline`：全量运行成功后写入基线，**只允许本地或手动执行**，CI 不调用。
- 基线只记录通过状态与指标分数，不记录回答原文、密钥与用户信息。

**对比脚本 `evals/compare.py`**：

```text
python evals/compare.py --baseline <base.json> --current <current.json>
                        [--out <comparison.md>] [--max-drop 0.05] [--no-fail]
```

- 当前评测报告与基线采用同一套 `suites` / `cases` 结构，便于逐用例比对。

- 输出 Markdown 对比报告，包含：
  - 套件总表：通过数、总数、各指标均值，显示当前值与变化量（带正负号）。
  - 用例翻转：原本通过、现在失败（回归）；原本失败、现在通过（改善）；新增用例；缺失用例。
  - 回归明细：用例 ID、变化指标、基线值、当前值、失败原因。
- 回归判定（任一命中即视为回归）：
  1. 任一基线中通过的用例在当前结果中失败。
  2. 任一指标均值下降超过 `--max-drop`（默认 0.05）。
  3. 基线中存在、当前结果缺失的用例。
- 新增用例不参与回归判定，只在报告中列出。
- 退出码：无回归 0，存在回归 1；`--no-fail` 时始终返回 0，只输出报告。
- judge 分数本身存在波动，报告同时展示变化量，便于人工判断是抖动还是真实退化。

### FR-12: GitHub Actions 自动回归

新建 `.github/workflows/eval-regression.yml`：

**触发条件**

- `pull_request`，仅当改动命中以下路径时触发：
  - `backend/app/agent/**`（Prompt、子 Agent、工具、编排）
  - `backend/app/rag/**`
  - `backend/app/core/config.py`、`backend/.env.example`（模型与检索配置）
  - `data/docs/**`、`data/insurance/**`（知识库内容）
  - `evals/**`
  - `.github/workflows/eval-regression.yml`
- `push` 到 `main`，同样按上述 paths 过滤，覆盖“直接推 main、不开 PR”的场景；该场景以仓库内 `evals/baseline.json` 为基线。
- `workflow_dispatch`：手动触发，输入 `suite`（默认 `all`）。

**执行环境**

- `runs-on: ubuntu-latest`，`python-version: 3.13`，与本地环境一致。
- 依赖安装前执行 `sudo apt-get update && sudo apt-get install -y --no-install-recommends libreoffice-writer`，供 `doc_loader.py` 转换 `.doc`。
- 缓存：pip 缓存、`backend/.cache/rag_docs`、`data/chroma_db`；缓存 key 包含 `backend/requirements.txt`、`evals/requirements.txt` 与 `data/docs`、`data/insurance` 的内容哈希，知识与依赖变化时自动失效。
- shell 使用 `bash`。

**流水线步骤**

1. `actions/checkout`，`fetch-depth: 0`（需要读取 base 分支的基线）。
2. 检测 Secrets 是否可用：`OPENAI_API_KEY`、`EVAL_JUDGE_API_KEY` 任一缺失即设置 `available=false`，后续评测步骤全部跳过，仅在 Step Summary 输出“未配置密钥，已跳过评测”。
3. `setup-python` + 安装 `backend/requirements.txt`、`evals/requirements.txt`。
4. 取对比基线：PR 场景执行 `git show origin/${{ github.base_ref }}:evals/baseline.json > evals/baseline.base.json`，防止 PR 改动基线掩盖退化；`push` 与 `workflow_dispatch` 场景直接使用工作区内的 `evals/baseline.json`；基线不存在时跳过第 6-9 步的对比与回归判定，只在 Summary 提示“缺少基线”，不影响评测本身。
5. 运行评测：`python evals/run.py --suite ${{ inputs.suite || 'all' }} --output evals/reports/current`。
6. 运行对比：`python evals/compare.py --baseline evals/baseline.base.json --current evals/reports/current.json --out evals/reports/comparison.md`。
7. 把对比报告追加到 `$GITHUB_STEP_SUMMARY`，PR 页面直接可见。
8. 上传 artifact：`evals/reports/`（JSON、Markdown、对比报告），保留 30 天。
9. 对比脚本退出码非 0 时，该 job 失败，PR 检查显示红色；报告与 artifact 使用 `if: always()` 保证仍然产出。

**配置与安全**

- Secrets：`OPENAI_API_BASE`、`OPENAI_API_KEY`、`OPENAI_MODEL`、`EVAL_JUDGE_BASE_URL`、`EVAL_JUDGE_MODEL`、`EVAL_JUDGE_API_KEY`；以环境变量注入，不写 `.env` 文件。
- 使用 `pull_request` 事件，不使用 `pull_request_target`，避免在带 Secrets 的环境中执行 PR 代码。
- 仅申请 `contents: read` 权限；报告通过 Step Summary 与 artifact 展示，不依赖 PR 评论权限。
- `concurrency` 按 PR 编号分组并 `cancel-in-progress: true`，同一 PR 只保留最新一次运行。
- `timeout-minutes: 40`。
- 报告中禁止出现 API Key、`.env` 内容与用户数据。

### FR-13: `.doc` 转换跨平台改造

改动 `backend/app/rag/doc_loader.py`，使知识库构建在 Linux 上可用：

- 顶层移除 `import pythoncom` 与 `import win32com.client`，改为在 Word 转换函数内部延迟导入，保证 Linux 可以正常导入模块。
- `_convert_doc_to_docx` 按平台选择唯一转换后端：
  - Windows：沿用现有 Word COM 实现（`DispatchEx("Word.Application")` + `SaveAs2`）。
  - 非 Windows：执行 `soffice --headless --convert-to docx --outdir <目标目录> <源文件>`，检查返回码，并校验目标文件存在且非空。
  - `soffice` 不存在或转换失败时抛出带明确提示的异常（提示安装 LibreOffice），不静默跳过文档。
- 以下逻辑保持不变：文件头魔数检测、`_is_cache_fresh` 缓存复用、领域映射、元数据写入、docx 读取流程。
- 该改造是平台适配，不是兜底：每个平台只运行一个转换后端，缺少依赖直接报错。

## 8. 场景覆盖矩阵

| 套件 | 用例数 | 判定方式 | 依赖外部服务 | 主要风险 |
|------|--------|----------|--------------|----------|
| quality | 10 | Faithfulness + AnswerRelevancy + GEval + 关键字 | LLM、RAG（Chroma + embedding） | judge 波动导致误判，用阈值与温度 0 抑制 |
| routing | 10 | 子 Agent 与工具调用确定性比对 | LLM、RAG | 模型随机性导致偶发选错，报告保留实际轨迹 |
| interrupt | 10 | 中断工具名、resume 后回答、多轮上下文 | LLM、RAG | 中断可能不触发，需 prompt 与数据集配套 |
| degrade | 10 | 降级状态/日志 + 回答非空 | LLM | 进程级注入需隔离子进程 |
| http | 2 | HTTP 状态码与响应内容 | MySQL、Redis、后端服务 | 默认关闭，不影响主体流程 |
| ci 回归 | 40 | 基线对比 + 指标下降阈值 | GitHub Secrets、ubuntu runner、LibreOffice | fork PR 无 Secrets 只能跳过；judge 波动需结合变化量判断 |

## 9. Acceptance Criteria

- **AC-01**：`python evals/run.py --dry-run` 能加载 40 条用例，字段完整、ID 全局唯一，不发起任何模型调用。
- **AC-02**：未配置 `EVAL_JUDGE_MODEL` 时，运行质量套件给出明确错误并退出码 2，不静默使用业务模型。
- **AC-03**：质量套件 10 条全部执行，报告给出每条三项指标分数与关键字命中情况。
- **AC-04**：路由套件能准确识别实际调用的子 Agent 与工具，失败用例报告“期望 vs 实际”。
- **AC-05**：中断套件能识别 `ask_user_for_input` 与最终推荐审批两类中断，并成功执行 resume。
- **AC-06**：降级套件四类故障注入均被执行，且断言“回答非空 + 出现降级标记”，检查点用例在独立子进程完成。
- **AC-07**：评测全程不连接 Redis 与 MySQL（HTTP 套件除外），不向 `backend/workspace` 写入文件。
- **AC-08**：报告同时输出 JSON 与 Markdown 到 `--output` 指定的前缀（默认带时间戳），内容包含总表与失败明细。
- **AC-09**：现有 `pytest` 运行结果不受影响，`evals/` 不被默认收集。
- **AC-10**：`backend/app/**` 仅有 `doc_loader.py` 的跨平台改造，其余文件无改动（以 `git diff --stat` 为证）。
- **AC-11**：`--update-baseline` 生成结构完整的 `evals/baseline.json`；`compare.py` 能识别“通过转失败”与指标均值下降两类回归，并输出带变化量的 Markdown 报告。
- **AC-12**：PR 或直推 main 修改 `backend/app/agent/**`、`backend/app/rag/**`、`data/docs/**`、`evals/**` 时触发评测；仅修改前端或 README 时不触发。
- **AC-13**：流水线在 `ubuntu-latest` 上完成 LibreOffice 安装、依赖安装、40 条评测与基线对比；对比报告出现在 Step Summary，`evals/reports/` 作为 artifact 可下载。
- **AC-17**：`doc_loader.py` 在 Linux 上通过 LibreOffice 成功转换 5 个 `.doc`，知识库文档数量与 Windows 本地一致；Windows 本地行为不变。
- **AC-14**：未配置 Secrets 时（如 fork PR），流水线跳过评测并在 Step Summary 给出原因，job 不因“无法评测”报红，也不产生虚假的通过结论。
- **AC-15**：存在回归时 job 失败；报告与 artifact 通过 `if: always()` 仍然产出。
- **AC-16**：PR 流水线读取的是 base 分支的 `evals/baseline.json`，PR 内对基线的改动不影响本次判定。
