# CodingAgent 架构设计

## 文档上下文

- 项目：CodingAgent
- 用途：定义第一版正式方案的系统边界、组件职责、状态机、数据流和安全模型
- 适用范围：迭代一已实现架构，以及迭代二可靠交互工作台的已确认目标架构
- 当前状态：迭代一核心架构已实现；迭代二目标架构已确认、尚未实施
- 最后核对日期：2026-08-29
- 权威内容：组件接口边界、运行阶段和核心策略

## 1. 架构目标

系统需要在不使用 Agent 框架的前提下，清晰实现以下闭环：用户任务进入持续 CLI，Agent 检查工作区并生成计划，通过模型工具调用执行本地文件和 Bash 操作，根据观察结果修正行为，运行验证，最后在满足完成条件后返回报告。

用户可见特色是“规划、执行、验证”；底层核心是工程可靠性。系统选择分层单 Agent 状态机，在可解释性和开发成本之间取得平衡。

## 2. 系统边界

系统负责：

- 维护本地会话和模型活动上下文；
- 调用 DeepSeek 兼容 Chat Completions API；
- 定义、解析、校验和执行本地工具；
- 管理任务计划及 Agent 阶段；
- 执行有限重试、超时和终止判断；
- 记录结构化运行事件；
- 输出计划、执行进度和最终报告。

系统不负责：

- 在服务端执行代码或保存文件；
- 对恶意模型或恶意项目提供强隔离；
- 自动提交或推送 Git；
- 自动安装任意依赖；
- 多 Agent 调度；
- 图形界面。

## 3. 逻辑架构

```text
CLI / InteractiveSession
            |
      AgentController
       |-- AgentStateMachine
       |-- ConversationManager
       |-- PlanManager
       |-- TerminationPolicy
       |-- ModelProvider
       |    `-- DeepSeekProvider
       `-- ToolRuntime
            |-- ToolRegistry
            |-- ToolPolicy
            |-- FileTools
            |-- BashTool
            `-- ControlTools
```

### 3.1 CLI 与持续会话

CLI 负责解析工作区和运行参数、读取用户输入、展示事件并处理 `/help`、`/clear`、`/exit`。它不得包含模型选择、工具分发或终止判断。一个进程内可顺序执行多个用户任务；每个任务拥有独立计划，但可引用此前任务摘要。

### 3.2 AgentController

Controller 是唯一主编排器。它接收 `SessionState`，构造模型请求，解析标准化响应，调用工具运行时，写回工具结果，推进计划和状态，并在每轮末调用终止策略。它不直接读写文件、启动子进程或依赖 DeepSeek SDK 类型。

### 3.3 ModelProvider

Provider 隔离模型厂商协议。核心接口接收内部 `Message` 列表和工具 Schema，返回内部 `ModelResponse`。当前已实现厂商无关协议、确定性 `FakeModelProvider` 和同步 `DeepSeekProvider`。DeepSeek 适配器通过 OpenAI Python 客户端调用 Chat Completions，默认 Base URL 为 `https://api.deepseek.com`，默认模型为 `deepseek-v4-flash`，两者均可由环境变量覆盖；SDK 响应在 Provider 边界立即转换为内部类型，不进入 Controller 或 `SessionState`。

模型返回的工具参数始终视为不可信输入。Provider 只接受 JSON 对象形式的 tool arguments，并把非法 JSON、非对象参数或畸形响应转换为不可重试的 `invalid_response`；ToolRuntime 继续负责字段、类型、工具存在性和权限等语义校验。

当前 Provider 在每次请求中显式设置 `thinking.type=disabled`。DeepSeek 当前思考模式的工具调用要求把每轮 `reasoning_content` 完整回传，而内部 `Message` 尚未保存该字段；在扩展内部类型和上下文策略前不得仅开启参数而丢失协议状态。

### 3.4 ConversationManager

SessionState 保存完整进程内消息历史；ConversationManager 从该状态为每次请求构造新的受预算限制活动上下文，不修改原始消息。完整消息历史和发送给模型的上下文是两个不同概念：前者用于进程内审计，后者用于当前决策。

保留优先级从高到低为：系统约束、当前任务、当前计划、最近错误、近期交互、已完成任务摘要、较旧工具细节。默认总体预算为 60,000 字符，目标占用为 75%，活动上下文中的单个 tool 消息上限为 8,000 字符；第一版采用保守字符估算和确定性头尾截断，不依赖精确厂商 tokenizer。assistant 工具调用与对应 tool 结果作为原子交互组选择，避免产生不完整协议片段；强制内容自身超限时设置 `context_statistics.exhausted=true` 并由终止策略停止任务。

### 3.5 PlanManager

计划项包含稳定 ID、描述、状态和验证方法。状态为 `pending`、`in_progress`、`completed` 或 `blocked`。计划由模型通过 `update_plan` 创建或更新，Manager 在替换 `SessionState.current_plan` 前原子校验完整快照，并保存隔离的内存变更历史。

当前规则要求计划非空、ID 唯一、同时最多一个 `in_progress`。新 ID 不能直接以 `completed` 出现，`pending` 或 `blocked` 不能跳过 `in_progress` 直接完成；验证失败时，`completed` 可以重新进入 `in_progress`。非法更新不改变当前计划。

第一轮计划展示后自动执行。底层保留 `stop_after_plan` 和 `require_plan_approval` 策略位置，以便增量实现 `--plan-only` 或用户批准。

### 3.6 ToolRuntime

ToolRegistry 保存工具实现并按注册顺序生成 API 所需 JSON Schema。ToolRuntime 校验项目使用的 JSON Schema 子集、分发调用，并把预期错误和隐藏堆栈的内部错误统一转换成 `ToolResult`。WorkspacePolicy 与 CommandPolicy 分别处理路径和危险命令边界。

第一版工具：

- `list_directory`
- `read_file`
- `search_text`
- `write_file`
- `replace_text`
- `run_command`
- `update_plan`
- `finish_task`

多工具调用按响应顺序执行，以避免读写依赖和并发冲突。

前六个本地工具由默认 Runtime 注册；Controller 再注册绑定当前 PlanManager 的 `update_plan` 和只表达完成意图的 `finish_task`。默认限制为：Bash 30 秒，stdout 与 stderr 各 20,000 字符，单文件读取 100,000 字符，目录列表 500 项，搜索结果 200 条，单个搜索文件 1 MB。

### 3.7 TerminationPolicy

终止判断集中管理。模型调用 `finish_task` 只表示完成意图；只有计划非空且全部完成、完成请求包含非空 summary 和 verification，并且 Controller 在当前任务实际观察到有效验证工具结果时，TerminationPolicy 才接受正式成功。不满足条件时返回 `completion_requirements_not_met` 结构化拒绝，让模型继续处理。

有效证据包括退出码为 0 且未超时的 `run_command`，以及成功的 `list_directory`、`read_file` 或 `search_text`；写文件、替换文本、计划更新、普通文本、失败工具、非零命令和超时命令均不算验证证据。成功的文件写入或替换会清空此前证据，后续失败或超时的验证尝试也会使旧证据失效，确保完成依据晚于最近一次修改且没有被更新的失败结果推翻。

已实现的非成功终止包括：用户取消、最大轮数、任务总超时、连续错误、重复动作、上下文耗尽、模型失败、内部异常和普通文本响应。默认总超时为 300 秒，连续错误和重复动作阈值均为 3；阈值和单调时钟可注入测试。ConversationManager 设置 `context_statistics.exhausted` 后，Controller 会在调用模型前由终止策略停止任务。

### 3.8 Observability

事件系统通过可注入 EventSink 记录状态转换、上下文构造、模型调用、工具调用、计划更新、Provider 重试和终止原因。模型完成事件包含耗时与内部 UsageInfo，工具完成事件包含成功状态、结构化错误与 Runtime metadata。RecordingEventSink 用于测试，ConsoleEventSink 为 CLI 输出脱敏单行事件，NullEventSink 保持默认静默；sink 异常由 `emit_safely` 隔离，不得破坏 Agent 主循环。字段名和显式敏感值在进入外部 sink 前递归脱敏，API Key、认证头和密码不得输出。当前不持久化事件文件，也不输出内部堆栈。

## 4. 内部数据模型

```text
Message
  role: system | user | assistant | tool
  content: string
  tool_call_id: optional string
  tool_calls: list[ToolCall]

ToolCall
  id: string
  name: string
  arguments: dictionary

ModelResponse
  message: Message
  finish_reason: string
  usage: UsageInfo

ToolResult
  call_id: string
  tool_name: string
  success: bool
  data: serializable value
  error: optional ToolError
  metadata: duration and truncation information

PlanItem
  id: string
  description: string
  status: pending | in_progress | completed | blocked
  verification: string

SessionState
  session_id
  workspace_root
  messages
  task_summaries
  current_plan
  phase
  iteration_count
  consecutive_error_count
  context_statistics
  active_task_start_index

TaskSummary
  user_request
  result
  files_changed
  verification_commands
  verification_results
  limitations
```

这些类型必须可以转换为普通字典，以支持测试、日志和后续会话持久化。API Key、环境变量快照和其他凭据不得进入 `SessionState`。

## 5. 状态机

```text
INITIALIZING
      |
  PLANNING ---- plan-only ----> COMPLETED
      |
  EXECUTING <---- recoverable failure ----+
      |                                    |
  VERIFYING -------- validation failed ----+
      |
  COMPLETED

任意活动状态可因用户取消或不可恢复错误进入 CANCELLED / FAILED。
```

第一轮实际策略为：生成计划后自动进入执行，不等待用户批准。Plan 模式是后续策略增量，不是另一套 Agent 实现。

当前 `AgentStateMachine` 使用显式转换表。`INITIALIZING`、`PLANNING`、`EXECUTING` 和 `VERIFYING` 可进入 `FAILED` 或 `CANCELLED`；终态不能通过普通转换重新进入活动状态。规划阶段没有有效计划时，普通执行工具返回 `plan_required`；完成请求也会被拒绝并停留在 PLANNING。

## 6. 单轮数据流

1. ConversationManager 从 `SessionState` 构造模型上下文，并记录字符预算统计。
2. ModelProvider 调用 DeepSeek 并返回标准化 `ModelResponse`。
3. Controller 区分普通文本、工具调用和异常响应。
4. ToolRuntime 顺序校验并执行工具调用。
5. 每个 `ToolResult` 写入消息历史和事件日志。
6. PlanManager 更新计划状态。
7. TerminationPolicy 检查成功、失败或继续条件。
8. 若继续，进入下一轮；若结束，生成结构化任务摘要并返回 CLI。

Controller 收到普通文本且没有工具调用时，以 `assistant_response` 停止并明确保持非成功状态。`finish_task` 被拒绝时会把结构化错误写回消息历史并从 VERIFYING 返回 EXECUTING；只有 TerminationPolicy 接受后才进入 COMPLETED。

## 7. 上下文策略

每次请求必须保留系统约束、当前用户任务、当前计划和最近错误，并优先选择近期完整交互组。单次工具输出在活动上下文副本中按独立上限保留头尾；总体选择以默认 75% 目标占用为界，旧任务的原始工具细节不再发送。完整 `SessionState.messages` 不因构造或截断而改变。

每个已完成任务生成 `TaskSummary`，包含用户请求、结果、修改文件、验证命令、验证结果和限制。后续任务携带摘要，而不是此前全部原始工具输出。`/clear` 清空活动历史和任务摘要，但不回滚工作区文件。

## 8. 错误和恢复

- 配置错误：CLI 从 CodingAgent 项目根目录 `.env` 读取认可字段，并以进程环境同名值覆盖；该隔离映射不写回 `os.environ`。`AgentConfig.from_env()` 在启动阶段拒绝缺失 API Key、非正数轮数或非法超时，不进入 Agent 循环；配置对象的调试表示不包含 Key。
- 可恢复 API 错误：连接、超时、限流和服务端错误在 Provider 内最多调用三次，等待间隔依次为 0.5 秒、1 秒；认证及其他客户端错误不盲目重试。
- 非法模型输出：Provider 返回不可重试的 `invalid_response`，不执行工具；Controller 层的结构化反馈与重新生成留到后续错误恢复阶段实现。
- 权限或路径错误：拒绝执行，不允许模型绕过策略。
- 命令非零退出：作为有效观察结果返回，不等同于运行时崩溃。
- 命令超时：终止进程组并记录部分输出。
- 内部异常：保留会话一致性，普通模式隐藏敏感堆栈。
- Controller 错误：模型异常映射为 `model_failure`；未预期编排异常映射为固定脱敏的 `internal_error`。连续失败工具结果达到阈值时停止，任一成功工具结果清零连续错误计数。
- 用户中断：Controller 将 `KeyboardInterrupt` 映射为 `user_cancelled` 并生成任务摘要；输入阶段 Ctrl+C 只取消当前输入。同步 Provider 调用能否立即响应中断取决于 Python 和底层 SDK，本阶段不提供线程级抢占。

## 9. 安全模型

文件路径先相对于工作区解析，再规范化并检查最终真实路径仍位于根目录内。必须考虑绝对路径、`..` 和符号链接逃逸。

BashTool 通过外层 `bash -lc` 加载登录环境，再由内层启用 `errexit` 和 `pipefail` 的 Bash 执行原始命令；两层之间以位置参数传递命令，不重新拼接模型文本。工具固定工作目录、创建独立进程组、限制时长和输出，并保留显式退出码。未被 `if`、`&&` 或 `||` 等条件结构处理的顺序命令或管道失败会停止后续执行，避免尾部成功命令掩盖失败；调用方仍可用 Bash 条件结构明确表达可接受的失败。

CommandPolicy 在启动 Bash 前识别明显危险命令。当前没有审批界面，递归删除、提权与系统控制、磁盘设备操作、破坏性 Git 命令和依赖变更一律返回 `approval_required`，且不启动子进程。由于未识别命令仍以当前用户权限运行，理论上可能访问工作区外资源；因此该设计只能称为安全护栏。需要强隔离时，应由用户在容器或受限账户中运行整个 Agent。

## 10. 增量扩展点

- 迭代二：完整设计见 `docs/ITERATION_2.md`，实施计划见 `docs/superpowers/plans/2026-08-29-iteration-2-reliable-workbench.md`。
- Plan 模式：将 AgentPhase 与 PermissionMode 解耦，使用 `submit_plan` 和具体计划版本审批。
- 会话恢复：按项目和 session ID 隔离 `SessionJournal`、快照和工作区绑定。
- 流式模型：以 Provider `stream()` 和严格 assembler 取代同步响应作为底层标准接口。
- TUI：Textual 只消费 ApplicationRunner、LiveEventBus 和 InteractionBroker，不直接依赖 Controller 内部状态。
- 其他模型：实现新的 `ModelProvider`。
- 新工具：实现统一 Tool 接口并注册，不改 Controller。

## 11. 迭代二目标架构

```text
Plain CLI ─┐
           ├─ InteractionPort ── ApplicationRunner ── AgentController
Textual TUI┘         │                  │                    │
                     │                  │                    ├─ ModelProvider.stream
                     │                  │                    ├─ PermissionGate
                     │                  │                    ├─ PlanManager
                     │                  │                    └─ ToolRuntime
                     │                  │
                     │                  ├─ LiveEventBus
                     │                  ├─ InteractionBroker
                     │                  └─ CancellationToken
                     │
                     └─ SessionStore / SessionJournal
```

实施顺序必须为领域契约、流式 Provider、持久会话、权限与 Plan、ApplicationRunner、Textual TUI、离线集成收口。该顺序先稳定跨层协议，再接界面，避免 TUI、恢复和取消分别重构 Provider 与 Controller。

实时事件与可靠事实属于不同通道：LiveEventBus 可容忍消费者故障并允许合并文本 delta；SessionJournal 的关键写入不能静默失败。模型流只有完整结束并通过 assembler 校验后才生成持久 assistant Message。修改性工具执行前必须持久化调用意图和权限决定；工具已经执行但结果记录失败时终止为 `persistence_ambiguous`，恢复后不得自动重跑。

一个项目可以包含多个 session，一个 session 的 project_id 创建后不可变。迭代二只实现共享工作区绑定，未来再增加每会话 Git worktree。Textual 运行在主线程，Agent 在单 worker 中同步运行；两者只通过严格事件、等待式 Broker 和 CancellationToken 协作。

## 12. 验证与维护

验证本文时，应检查代码目录与组件职责、状态枚举、工具清单、内部类型、`docs/ITERATION_2.md` 和测试名称是否一致。新增跨组件依赖、状态或安全边界时必须更新本文；重大选择同时记录 ADR。本文不能把目标架构表述为已实现事实，实际状态以 `docs/PROJECT_STATE.md` 为准。
