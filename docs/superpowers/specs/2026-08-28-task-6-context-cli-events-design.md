# Task 6 上下文管理、持续 CLI 与事件日志设计

## 文档上下文

- 项目：CodingAgent
- 用途：定义 Roadmap Task 6 的组件边界、数据流、错误处理和验收测试
- 适用范围：进程内会话、活动上下文构造、结构化事件和 Linux-first CLI
- 当前状态：已实现并通过针对性测试；完整集成目录、端到端和覆盖率尚未运行
- 日期：2026-08-28
- 权威来源：`docs/REQUIREMENTS.md`、已生效 ADR、`docs/ARCHITECTURE.md` 和 `docs/ROADMAP.md` Task 6

## 1. 目标与非目标

Task 6 完成 REQ-001、REQ-003、REQ-018 和 REQ-019 的第一版能力，并补全 REQ-002、REQ-017 的上下文与恢复边界。系统需要在同一进程内连续处理多个任务，为每次模型调用构造确定、受预算限制的活动上下文，记录脱敏的结构化事件，并提供 `/help`、`/clear`、`/exit`。

本阶段不实现退出后的会话恢复、精确厂商 tokenizer、`--plan-only`、图形界面、Windows PowerShell 原生命令适配或完整端到端演示。完整消息仍只保存在进程内；需要持久化时由后续 `SessionStore` 增量实现。

## 2. 方案选择

采用类型化会话摘要、独立 ConversationManager、可注入 EventSink 和薄 CLI 的分层方案：

1. `SessionState` 保存完整进程内消息、类型化任务摘要及当前任务起点；
2. `ConversationManager` 只负责从状态构造活动上下文，不调用模型或执行工具；
3. `AgentController` 仍是唯一编排器，负责调用 ConversationManager、生成摘要和发出事件；
4. EventSink 负责事件保存或展示，脱敏发生在事件进入外部 sink 前；
5. CLI 只负责输入、命令、依赖装配和结果展示。

没有选择继续用无类型字典表示摘要，因为字段漂移会削弱序列化边界；也没有把上下文、事件和命令直接写入 Controller，因为这会违反分层单 Agent ADR，并使每一项行为难以独立测试。

## 3. 会话与任务摘要

在 `src/coding_agent/session.py` 增加可序列化 `TaskSummary`：

```text
user_request: str
result: str
files_changed: list[str]
verification_commands: list[str]
verification_results: list[str]
limitations: list[str]
```

所有字符串字段使用明确的构造期校验，列表在序列化和反序列化时复制，避免外部修改内部状态。`SessionState.task_summaries` 从普通字典列表收紧为 `TaskSummary` 列表。

`SessionState` 增加 `active_task_start_index: int | None`。Controller 开始任务时记录当前消息长度并追加用户消息；任务终止后生成一次摘要并把该字段恢复为 `None`。完整原始消息继续留在 `messages` 中供进程内审计，但后续模型请求只引用历史摘要和当前任务片段，不重复发送先前任务的全部工具输出。

每种终止原因都生成摘要。成功任务使用 `finish_task.summary` 作为结果；非成功任务使用最终文本、脱敏错误或终止原因。Controller 在当前任务内记录成功的 `write_file`、`replace_text` 路径，以及验证工具名称、命令和结构化结果，按首次出现顺序去重。

## 4. 活动上下文构造

`ConversationManager.build_context(state) -> list[Message]` 返回新的消息对象，不修改完整历史。第一版使用字符数作为确定性保守估算，构造参数可注入测试：

- `max_context_chars=60_000`；
- `target_ratio=0.75`；
- `max_tool_message_chars=8_000`。

预算数值不声称等同于模型 token 上限；后续可以替换估算器而不改变 Controller 接口。

保留优先级从高到低为：

1. 所有系统约束；
2. 当前用户任务；
3. 当前计划的结构化文本；
4. 当前任务最近一次错误；
5. 当前任务近期完整交互组；
6. 已完成任务摘要；
7. 较旧普通交互和工具细节。

assistant 工具调用及其对应 tool 消息作为一个交互组选择，避免发送不完整的工具协议片段。选择可选内容时从最近交互向前填充到目标预算，再按原始顺序输出。历史摘要在模型上下文中渲染为单独的 system 消息，当前计划和最近错误也使用明确标签的 system 消息；它们不是写回完整历史的新消息。

活动上下文中的单个 tool 消息超过上限时，生成包含 `truncated=true`、`original_chars`、`head` 和 `tail` 的 JSON 文本。完整 `SessionState.messages` 和工具完成事件保持原值。这样模型获得可解释的有界观察，事件审计仍能记录工具 Runtime 已返回的完整有界结果。

每次构造后更新 `state.context_statistics`：预算、目标、估算字符数、遗漏消息数、截断工具消息数和 `exhausted`。若系统约束、当前任务、当前计划和最近错误这些强制内容本身超过最大预算，则仍返回这些强制内容并设置 `exhausted=true`；Controller 随后由现有 `TerminationPolicy` 以 `context_exhausted` 停止，不调用模型。

## 5. 结构化事件与脱敏

`src/coding_agent/observability/events.py` 定义：

- `EventKind`：任务开始、上下文构造、状态转换、模型调用开始/完成/失败、模型重试、工具调用开始/完成、计划更新和任务终止；
- `AgentEvent`：事件类型、时间戳、会话 ID 和 JSON 兼容数据；
- `EventSink` Protocol；
- `NullEventSink`、`RecordingEventSink` 和用于 CLI 的 `ConsoleEventSink`。

事件数据在 sink 保存或输出前递归脱敏。字段名按大小写和分隔符归一化后，`authorization`、`api_key`、`access_token`、`password`、`secret` 等凭据字段整体替换为 `[REDACTED]`；构造 sink 时提供的非空敏感值也在任意字符串中替换。`prompt_tokens`、`completion_tokens` 和 `total_tokens` 属于使用量，不按普通 `token` 关键字误删。

Controller 发出上下文、阶段、模型、工具、计划和终止事件。模型调用完成事件记录 duration 和内部 `UsageInfo`，工具完成事件记录成功状态、结构化错误和 Runtime metadata。事件 sink 异常不得破坏 Agent 主循环；Controller 忽略 sink 异常并继续核心任务。

DeepSeekProvider 的有限重试发生在 Controller 之外，因此为 Provider 增加可选的重试事件回调或 EventSink。只在可恢复错误实际准备重试时发出 `model_retry`，记录尝试次数、分类、等待时间、状态码和 request ID，不记录请求头、API Key 或完整请求消息。默认不注入 sink 时保持现有 Provider 行为和构造接口兼容。

## 6. Controller 接入

`AgentController` 构造函数增加可选 `conversation_manager` 和 `event_sink`，默认分别创建 ConversationManager 和 NullEventSink。模型调用前执行以下顺序：

1. `build_context(state)`；
2. 发出 context_built；
3. 检查 `context_statistics.exhausted` 及其他终止条件；
4. 以活动上下文调用 Provider；
5. 把完整标准化响应继续追加到 `SessionState.messages`。

所有现有状态转换、计划校验和完成证据规则保持不变。任务结束通过一个统一 finalization 路径生成 TaskSummary 和 termination 事件，确保成功、普通 assistant 文本、取消、模型失败及内部错误不会遗漏摘要或重复记录。

`KeyboardInterrupt` 不作为内部错误。Controller 将其映射为 `user_cancelled`，保持已产生的消息和工具结果一致，并允许同一 InteractiveSession 继续处理后续任务。同步 Provider 调用能否立即中断仍由 Python 和底层 SDK 决定；本阶段不引入线程或异步取消。

## 7. 持续 CLI

`src/coding_agent/cli.py` 提供 `InteractiveSession` 和 `main()`：

- `InteractiveSession` 接收已装配的 Controller、SessionState、输入和输出函数，便于 FakeModel 集成测试；
- 普通非空输入调用 `controller.run_task()`；
- `/help` 展示三条基础命令；
- `/clear` 清空 messages、task_summaries、current_plan、活动任务标记、计数和上下文统计，但保留 session_id 与 workspace_root；
- `/exit` 和 EOF 正常结束进程；
- 输入阶段 Ctrl+C 取消当前输入并继续；任务阶段 Ctrl+C 由 Controller 转换为取消报告，CLI 展示后继续；
- 空白输入不创建任务。

`main()` 使用 argparse 解析可选工作区路径，构造 AgentConfig、DeepSeekProvider、默认 ToolRuntime、SessionState、ConversationManager、ConsoleEventSink 和 AgentController。配置错误以不包含凭据的简洁消息返回非零退出码。`pyproject.toml` 增加 `coding-agent = "coding_agent.cli:main"` 入口。

CLI 的普通输出是简洁进度和 TaskReport；ConsoleEventSink 根据结构化事件生成脱敏的单行状态，不写持久日志。持久 JSONL 日志和会话恢复不属于本阶段。

## 8. 测试策略

严格按 TDD 分四个切片实施：

1. `tests/unit/test_context_manager.py`：类型/参数校验、保留优先级、交互组完整性、确定性选择、工具头尾截断、强制内容耗尽和完整历史不变；
2. `tests/unit/test_events.py`：事件往返、递归字段脱敏、显式敏感值替换、usage 保留、Recording/Console sink 和 sink 异常隔离；
3. Controller/Provider 测试：活动上下文而非完整历史进入 FakeModel、任务摘要只生成一次、状态/模型/工具/终止事件、重试事件和 Ctrl+C 取消；
4. `tests/integration/test_cli_session.py`：连续两个任务、摘要进入第二个任务、`/help`、`/clear`、`/exit`、EOF、Ctrl+C、空白输入和工作区保持。

每个切片先运行新增测试并观察因接口或行为缺失导致的 RED，再实现最小 GREEN。默认验证不联网、不读取 `.env`、不调用真实 DeepSeek。完整集成、端到端、覆盖率、依赖安装和真实 API 测试仍需用户另行批准。

## 9. 文档与兼容性

实现后同步 README、`docs/ARCHITECTURE.md`、`docs/DEVELOPMENT.md`、`docs/REQUIREMENTS.md`、`docs/TESTING.md` 和 `docs/PROJECT_STATE.md`。只有实际通过对应测试后才能把 Task 6 需求标为完成。

现有 DeepSeekProvider 消息转换、ToolRuntime、PlanManager、TerminationPolicy 和内部模型类型边界保持兼容。Task 6 不启用 DeepSeek thinking；`reasoning_content` 的存储、裁剪和回传需要独立设计与真实多轮契约测试。

## 10. 已知限制

- 字符预算只是确定性近似，不是厂商精确 token 计算；
- 完整历史和任务摘要仅在当前进程内保存；
- ConsoleEventSink 不提供持久审计文件；
- 同步模型调用期间的 Ctrl+C 依赖底层调用响应中断，不提供线程级抢占；
- 工作区安全能力仍是路径、超时、输出和危险命令护栏，不是系统级沙箱。

## 11. 验证与更新触发条件

实现前应检查本设计与需求、ADR 和当前代码边界一致。实现后以针对性 pytest、Ruff、compileall、`git diff --check`、凭据扫描和 Git 状态作为证据。当上下文预算、会话数据模型、事件字段、CLI 命令、模型重试接口或安全边界变化时，必须同步更新本文及对应权威文档。
