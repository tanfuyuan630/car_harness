# 代码改动记录日志

本文件记录所有**非 Spec 流程**的代码改动。Spec 流程的改动记录在对应 spec 的 tasks.md 中，不在此记录。

按时间倒序排列，最新改动在最上方。

---

## 记录模板

```
### YYYY-MM-DD HH:MM - 简短描述

- **改动文件**：文件路径列表
- **改动原因**：为什么改
- **改动方案**：怎么改的，预期效果
```

---

## 2026-11-29 - 修复降级评测的三个框架 bug

- **改动文件**：`backend/.env`、`evals/suites/degrade_worker.py`
- **改动原因**：degrade 套件 10 条中有 5 条因评测框架自身问题失败，没有真正测到降级逻辑。
- **改动方案**：
  1. `EVAL_JUDGE_MODEL` 由 `qwen3.8-27B` 修正为 `Qwen3.8-27B`，与 vLLM 服务模型名大小写一致，避免 judge 请求 404。
  2. `ComplexityLevel.HIGH` 改为 `ComplexityLevel.COMPLEX`（当前枚举仅有 `SIMPLE` / `MODERATE` / `COMPLEX`），修复 d-01~d-03 的 `AttributeError`。
  3. `_broken_create(spec)` 改为 `_broken_create(spec, **kwargs)`，兼容 `create_sub_agent` 传入的 `state_schema` 等关键字参数，修复 d-07/d-08 的 `TypeError`。

## 2026-11-29 - 模型响应内重复工具调用去重

- **改动文件**：`backend/app/agent/tool_dedupe.py`（新增）、`backend/app/agent/harness.py`、`backend/app/agent/registry.py`
- **改动原因**：Qwen3.8-27B 在并行工具调用时会重复生成参数完全相同的调用，r-08 中 `compare_cars` 每组参数调用两次、`search_cars` 每个车系调用两次，导致工具返回与上下文成倍增长。
- **改动方案**：新增 `DedupeToolCallsMiddleware`，在模型响应返回后按「工具名 + 规范化参数」去重 `tool_calls`，只保留首次出现的调用。主 Agent 通过 `create_deep_agent(middleware=...)` 注册，子 Agent 通过 spec 的 `middleware` 字段注册。去重逻辑已用构造的重复调用单元验证通过。

## 2026-11-29 - 车型对比场景收敛工具调用

- **改动文件**：`backend/app/agent/prompts/car_model_agent.md`、`backend/app/agent/tools/car_tools.py`
- **改动原因**：r-08 车型对比用例中，`car_model_expert` 逐个调用 `get_car_detail` 12 次（单条约 8.2KB），未使用 `compare_cars`，单次 run 工具返回累计 189K 字符，超出 32K 上下文导致最终回答为空。
- **改动方案**：提示词明确对比场景在 `search_cars` 定位后直接调用 `compare_cars`，禁止为对比逐个查询详情；`compare_cars` 工具描述增加优先使用约束；`get_car_detail` 描述收窄为仅用于单车型详情，去掉“全部字段”诱导。预期对比链路收敛为 search ×2 → compare ×1。

## 2026-11-29 - 评测增加逐条进度输出

- **改动文件**：`evals/suites/common.py`、`evals/suites/quality.py`、`evals/suites/routing.py`、`evals/suites/interrupt.py`、`evals/suites/degrade.py`、`evals/run.py`
- **改动原因**：全量评测耗时长，原实现只在结束时输出结果，日志重定向后无法判断当前执行到哪条用例。
- **改动方案**：新增 `run_cases_with_progress` 统一执行器，逐条输出序号/总数、状态、单条耗时、平均耗时、预计剩余时间与累计通过/失败/跳过；`run.py` 增加跨套件序号与总用时输出，所有进度行使用 flush 保证实时写入日志。

## 2026-11-29 - RAG embedding / rerank 支持私有部署与 DashScope 切换

- **改动文件**：`backend/app/core/config.py`、`backend/app/rag/embeddings.py`、`backend/app/rag/reranker.py`、`backend/app/rag/service.py`、`backend/.env.example`
- **改动原因**：业务模型切换到私有部署后，embedding 仍固定复用 `OPENAI_API_BASE`，私有端点未提供 `/v1/embeddings` 时知识库检索不可用；rerank 固定依赖 DashScope SDK，私有化场景无法工作。
- **改动方案**：新增 `RAG_EMBEDDING_PROVIDER` / `RAG_RERANK_PROVIDER`（`dashscope` | `private`）及对应的独立端点、密钥配置。`dashscope` 模式保持原有行为，复用 `OPENAI_API_BASE` / `OPENAI_API_KEY`；`private` 模式使用独立配置，端点缺失时直接报错。rerank 新增私有 OpenAI 兼容 `POST /rerank` 客户端。Chroma 目录写入 embedding 签名文件，检测到后端或模型变化时自动删除旧集合并重建，避免新旧向量空间混用。

## 2026-11-23 - 重命名规则文件为 AGENTS.md

- **改动文件**：`agent.md` → `AGENTS.md`
- **改动原因**：Trae 仅自动加载根目录下名为 `AGENTS.md`（全大写）的项目规则文件，原 `agent.md`（小写）不会被自动注入上下文，导致代码改动决策规约、记录要求等规则未生效。
- **改动方案**：重命名为 `AGENTS.md`，文件内容不变，内部相对链接（code_changes.md、specs/spec.md、README.md）不受影响。

## 2026-11-23 - 接入 deepagents skills 机制

- **改动文件**：`backend/app/agent/registry.py`（新增 skills_sources 属性）、`backend/app/agent/harness.py`（create_deep_agent 传入 skills）、`backend/workspace/skills/car-purchase-consulting/SKILL.md`（示例技能）
- **改动原因**：用户希望 Agent 能使用 skills 复用操作手册/工作流模板，与现有子 Agent 能力互补。
- **改动方案**：
  - registry.py 新增 `skills_sources` 属性，返回 `["/skills"]`（相对于 FilesystemBackend 的 root_dir）
  - harness.py 在 `create_deep_agent` 中传入 `skills=registry.skills_sources`，启用 SkillsMiddleware
  - 创建示例技能目录 `workspace/skills/car-purchase-consulting/SKILL.md`，含购车咨询六步流程
  - SkillsMiddleware 按渐进式披露：启动时加载技能元数据注入提示词，模型按需 read_file 读取完整指令

## 2026-11-23 - 飞书渠道流式输出改造

- **改动文件**：`backend/app/channels/base.py`（DeltaCallback + MessageHandler 签名）、`backend/app/channels/router.py`（dispatch 透传 on_delta）、`backend/app/channels/handler.py`（_run 改 astream_events 流式）、`backend/app/channels/feishu.py`（占位消息 + 节流更新）
- **改动原因**：用户反馈在飞书上提问没有流式输出。飞书 IM 不支持真正的 SSE 逐字推送，需模拟流式效果。
- **改动方案**：
  - base.py 新增 `DeltaCallback` 类型，`MessageHandler` 签名改为接收 `on_delta` 回调，`reply` 返回消息 ID
  - router.py 的 dispatch 透传 on_delta
  - handler.py 的 `_run` 改用 `astream_events` 累积主 Agent 输出，每收到 token 调用 `on_delta(full_content)`；流结束后 `aget_state` 处理 interrupt 场景
  - feishu.py 新增 `_StreamUpdater` 节流类（每 1.2 秒更新一次），`_worker` 先 reply 占位消息"思考中..."，再随流式更新该消息，结束后 patch 最终完整回答
  - 修正 SDK 调用：`UpdateMessageRequest` 对应 `message.update()`（PUT），非 `message.patch()`
  - 前置条件：飞书应用需开通「更新消息」权限（im:message:update）

---

## 2026-11-21 - 修复 get_interrupts 接口 resume_runnable 属性错误

- **改动文件**：`backend/app/main.py`（get_interrupts 函数）
- **改动原因**：前端请求 `/api/threads/{thread_id}/interrupts` 返回 500 错误，日志显示 `AttributeError: 'Interrupt' object has no attribute 'resume_runnable'`。当前 LangGraph 版本的 Interrupt 对象没有该属性。
- **改动方案**：移除 interrupts 返回字典中的 `resume_runnable` 字段，仅保留前端实际使用的 `value` 字段。

## 2026-11-20 - 修复人机协同审批后页面无响应

- **改动文件**：`backend/app/main.py`（resume_thread）、`backend/app/services/conversation_store.py`（新增 update_last_assistant）、`frontend/src/stores/chat.js`（新增 setLastMessage）、`frontend/src/views/ChatView.vue`（handleApproval）
- **改动原因**：用户点击审批卡片"批准"后页面无更新，但 LangSmith 链路显示 Agent 已完成执行。根因是 resume_thread 恢复执行后未持久化最终回答，且前端未使用接口返回的 content 更新消息。
- **改动方案**：
  - conversation_store.py 新增 `update_last_assistant()` 方法，更新最后一轮助手消息
  - main.py 的 resume_thread 调用该方法持久化最终回答，并返回 interrupted 状态
  - chat.js 新增 `setLastMessage()` 方法替换最后一条消息内容
  - ChatView.vue 的 handleApproval 使用返回的 content 调用 setLastMessage 更新界面

---
