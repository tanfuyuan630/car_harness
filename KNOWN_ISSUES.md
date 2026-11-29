# 遗留问题

记录尚未闭环的技术问题，便于后续接手。按时间倒序排列，最新在最上方。

---

## 2026-11-29 - degrade 模型降档用例未触发降级

### 现象

修复 `ComplexityLevel.HIGH` 枚举错误后，`d-01`~`d-03` 不再抛 `AttributeError`，但断言仍失败：`未捕获 component=model 降级日志`，且回答正常返回，说明模型没有尝试不存在的高/中档，而是直接使用低档。

同批验证中 `d-07`、`d-08`（子 Agent 失败注入）已通过。

### 已确认

单独脚本中验证注入逻辑本身有效：

```
resolved_level: ComplexityLevel.COMPLEX
candidates: (COMPLEX, MODERATE, SIMPLE)
complex_model: eval-nonexistent-high
low_model: Qwen3.8-27B
```

即 `settings.LLM_TIER_ENABLED=True` 赋值生效、`resolve_main_level` 替换生效、候选降档链正确。

### 推测原因

评测 worker 中的注入没有作用于实际 Agent 的模型请求路径，可能方向：

- Agent 或模型实例在注入前已被创建（`registry._llm` 懒加载单例、`harness._agent` 单例）。
- deepagents 对模型做了 `bind_tools` 包装，实际请求路径与直接调用 `TieredChatOpenAI._resolve_level` 不同。
- 流式路径下 `run_manager.metadata` 缺少 `thread_id`，导致档位解析走默认分支。

### 后续

1. 在 worker 注入后重置 `harness._agent`、`registry._llm`、`registry._subagents` 缓存，再执行用例。
2. 在 `_resolve_level` 增加临时日志，确认真实请求中是否被调用以及返回值。
3. 验证通过后回归完整 degrade 套件。

### 复现

```powershell
pyenv exec python -m evals.suites.degrade_worker "<d-01 的 case JSON>"
```

观察子进程 stderr 是否出现 404 与 `[Degrade] component=model`。

## 2026-11-29 - r-08 车型对比：工具重复调用与最终回答为空

### 现象

评测用例 `r-08`（“比亚迪汉和特斯拉 Model 3 有什么区别，哪个更适合家用？”）失败，表现为：

1. `car_model_expert` 对同一批车型重复发起相同参数的工具调用。
2. 单次 run 工具返回总量远超模型 32K 上下文。
3. 主 Agent 最终回答为空。

### 关键数据

| 阶段 | 工具返回字符 | 耗时 | `get_car_detail` | `compare_cars` | 最终回答 |
|------|--------------|------|------------------|----------------|----------|
| 修改前 | 189,042 | 466.8s | 20 次（6 个 id 各 2 次） | 2 次 | 空 |
| 提示词 + 工具描述调整后 | 18,051 | 263.5s | 0 次 | 6 次（3 组 × 2） | 空 |
| 加去重中间件后 | 15,178 | 228.2s | 0 次 | 仍 2 次 | 空 |

### 根因

1. **提示词引导错误（已修复）**：原 `car_model_agent.md` 要求“先 search_cars 定位，再 get_car_detail 读取完整配置”，模型在对比场景逐个查详情，单条返回约 8.2KB，20 次即约 164KB。
2. **模型重复生成并行工具调用（未解决）**：Qwen3.8-27B 在同一次响应里对相同参数生成两次调用，`search_cars`、`get_car_detail`、`compare_cars` 均呈“每样两遍”的稳定模式。
3. **去重中间件在流式路径下拿不到完整 tool_calls（未解决）**：`awrap_model_call` 收到的 `AIMessage.tool_calls` 不完整，日志显示单次响应只有 1–2 个调用，实际发出了 4 个 search、2 个 compare，导致按响应内去重失效。
4. **对比结论触发推荐审批（未解决，另一问题）**：上下文收敛后主 Agent 恢复生成，但把“哪个更适合家用”的结论当作最终购车推荐，调用 `final_recommendation_tool` 触发 `recommendation` 中断，因此 `answer` 为空。

### 已做改动

- `backend/app/agent/prompts/car_model_agent.md`：对比场景改为 `search_cars` 定位后直接 `compare_cars`，禁止逐个 `get_car_detail`；后者仅用于单车型详情。
- `backend/app/agent/tools/car_tools.py`：`compare_cars` 描述增加“对比场景必须优先使用”；`get_car_detail` 描述去掉“全部字段”诱导。
- `backend/app/agent/tool_dedupe.py`（新增）：`DedupeToolCallsMiddleware`，在模型响应内按“工具名 + 参数”去重 `tool_calls`；主 Agent 与子 Agent 均已注册。非流式路径有效，流式路径因 `tool_calls` 不完整而基本无效。
- `backend/app/agent/tools/car_tools.py`：为 `compare_cars_tool` 增加 30 秒同参缓存，相同 `model_ids` 的第二次调用复用上次结果。**改动已写入但验证未跑完**。

### 待办

1. 验证 `compare_cars` 同参缓存的真实效果：确认工具只执行一次，重复调用返回缓存。
2. 若缓存有效，将同样的缓存策略应用到 `search_cars`（当前仍有“全参数”与“仅车系”两种近似重复调用）。
3. 评估中间件去重是否需要改为在 `after_model` 阶段基于完整状态处理（可能需要 `RemoveMessage` 替换原消息），或在框架升级后重新验证流式路径的 `tool_calls` 完整性。
4. 明确“车型对比结论是否算最终购车推荐”的产品规则，决定 r-08 的断言应改为允许 `recommendation` 中断后继续审批，还是限制对比场景不触发推荐。
5. `r-08` 重新验证通过后，回归 `quality` / `routing` 套件中同类车型对比用例（q-01、q-02、q-10）。

### 复现方式

```powershell
# 复跑 routing 套件，观察 r-08 结果
pyenv exec python evals/run.py --suite routing

# 查看工具调用轨迹：临时诊断脚本会输出每个工具的名称、参数、返回长度与耗时
# 脚本位置：C:\Users\tanfy\AppData\Local\Temp\trace_r08.py
pyenv exec python C:\Users\tanfy\AppData\Local\Temp\trace_r08.py
```

诊断脚本会打印 `duration`、`llm_calls`、`answer_len` 与完整 timeline，可直接判断 `compare_cars` 是否仍重复、工具返回总量是否下降。
