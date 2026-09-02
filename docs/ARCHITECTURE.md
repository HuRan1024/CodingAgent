# CodingAgent 架构设计

## 文档上下文

- 项目：CodingAgent
- 用途：定义当前系统的边界、组件职责、状态机、数据流和安全模型
- 适用范围：迭代一 Agent 核心与迭代二可靠交互工作台的已实现架构
- 当前状态：Task 9 至 Task 15 已接入同一可恢复、可审批、可取消的垂直闭环
- 最后核对日期：2026-08-30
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
- 按项目和会话保存 journal、原子 snapshot 与待处理交互；
- 在本地权限门内执行 Plan 审批、工具审批和硬拒绝；
- 通过 plain CLI 或 Textual TUI 展示会话、计划、上下文和工具时间线；
- 输出计划、执行进度和最终报告。

系统不负责：

- 在服务端执行代码或保存文件；
- 对恶意模型或恶意项目提供强隔离；
- 自动提交或推送 Git；
- 自动安装任意依赖；
- 多 Agent 调度；
- 多会话并发修改隔离或自动 Git worktree 管理；
- checkpoint/undo、MCP、Subagent、任意运行中 steering 或长期记忆。

## 3. 逻辑架构

```text
Plain CLI ─┐
           ├─ InteractionPort ── ApplicationRunner ── AgentController
Textual TUI┘         │                  │                    │
                     │                  │                    ├─ ModelProvider.stream
                     │                  │                    ├─ ConversationManager
                     │                  │                    ├─ PlanManager
                     │                  │                    ├─ TerminationPolicy
                     │                  │                    └─ PermissionGate / ToolRuntime
                     │                  │
                     │                  ├─ LiveEventBus
                     │                  ├─ InteractionBroker
                     │                  └─ CancellationToken
                     │
                     └─ SessionStore / SessionJournal / atomic snapshot
```

### 3.1 plain CLI 与 Textual TUI

CLI 负责解析工作区和运行参数、读取用户输入、展示事件并处理 `/help`、`/plan`、`/context`、`/status`、`/new`、`/sessions`、`/resume`、`/rename`、`/archive`、`/clear` 和 `/exit`。交互 TTY 且安装 `tui` extra 时默认进入 Textual；`--plain` 或非 TTY 使用行式界面，`--tui` 条件不满足时明确失败。plain 默认终端把同一模型响应的文本增量连续写在一行，并在模型或工具事件边界结束该行，避免逐 token 输出噪声。两个前端只做展示和输入，不包含模型选择、工具分发、权限规则或终止判断。

Textual 主线程维护不可变 `WorkbenchState` 的渲染副本，时间线增量、计划、字符估算和最近 API usage 由严格 `AgentEvent` 归约。界面使用最大 100 列的居中单栏；历史消息与实时草稿分别更新，恢复会话时从 `SessionState.messages` 回填。普通工具按同一模型轮次分组并默认折叠，只展示脱敏动作摘要、状态和短结果；展开 `run_command` 活动时额外显示实际执行命令，但仍不显示完整 stdout、原始 JSON 或其他工具正文。Plan、Context、Session、命令帮助和等待式交互均在 Composer 下方按需展开，不常驻占用主区。长计划审批正文限制在可滚动区域，批准、修改、拒绝和取消动作始终留在可视区；规划提问的建议项使用可滚动纵向卡片完整展示标题和说明，自由输入及拒绝栏固定在建议区下方。Slash 补全保留完整匹配集，由 `OptionList` 管理高亮和自动滚动，不在数据层截断不可见命令。时间线以 Textual 的 anchor 生命周期记录用户是否正在跟随底部，不以内容重组瞬间的滚动位置误报新内容；用户主动上滚才解除跟随。动态历史条目使用不参与文本选区的稳定根容器，避免 Textual 重组后的陈旧鼠标命中项访问已经脱离 DOM 的父节点。单次只运行一个会话 worker，不提供并发修改工作区；运行中允许编辑并保留下一份草稿，但 Enter 不排队提交，标记为运行期可用的只读 slash 命令仍可执行，因此 `/plan`、`/context` 和 `/help` 等不会被 busy 状态吞掉。

### 3.2 ApplicationRunner 与交互边界

`ApplicationRunner` 为一个已持久化会话拥有单 Agent worker、每任务独立 `CancellationToken`、`InteractionBroker` 和 `LiveEventBus`。`start()` 拒绝并发任务，并在新任务写入前持久取消恢复后已无 worker 等待的孤立交互；`cancel()` 设置协作式令牌并取消当前 worker 的待处理交互，`wait()` 返回脱敏 `TaskReport`，`close()` 先取消再等待。

`InteractionBroker` 保证同一会话最多一个待处理请求；请求在 worker 等待前写 journal，决定在唤醒前写 journal。plain CLI 和 TUI 都只通过 `InteractionPort` 回答严格 `InteractionRequest`。同进程等待恢复沿用原 request ID；进程中断后不伪造已经消失的模型轮次，新任务开始时将孤立请求记录为取消，不重放模型调用。

### 3.3 AgentController

Controller 是唯一主编排器。它接收 `SessionState`，构造模型请求，解析标准化响应，调用工具运行时，写回工具结果，推进计划和状态，并在每轮末调用终止策略。它不直接读写文件、启动子进程或依赖 DeepSeek SDK 类型。

### 3.4 ModelProvider

Provider 隔离模型厂商协议。标准接口 `stream(messages, tools, cancellation_token)` 只产生项目自有 `ModelStreamEvent`；`complete()` 与 Controller 都通过同一个严格 `ModelStreamAssembler` 聚合文本、reasoning、交错多工具参数、finish 和 usage。DeepSeek 适配器使用 Chat Completions `stream=True`，默认 Base URL 为 `https://api.deepseek.com`、模型为 `deepseek-v4-flash`；SDK chunk 在边界立即转换，不进入 Controller 或 `SessionState`。

模型返回的工具参数始终视为不可信输入。Provider 只接受 JSON 对象形式的 tool arguments，并把已收到 finish 但参数为非法 JSON、非对象或其他畸形响应转换为不可重试的 `invalid_response`；流迭代结束却没有 finish 则单独分类为可恢复的 `incomplete_stream`。ToolRuntime 继续负责字段、类型、工具存在性和权限等语义校验。

`Message.reasoning_content` 只允许 assistant 携带，并参与序列化、恢复、上下文预算和 DeepSeek 工具调用历史回放。thinking 默认开启，可通过 `DEEPSEEK_THINKING` 显式关闭；有效 delta 后发生网络异常仍不静默重试。若 SDK 迭代正常结束但缺少 finish，Controller 丢弃当前实时草稿并只重试同一模型轮次一次；两次均不完整才停止。assembler 未完成时不追加 assistant 消息或执行部分工具参数，既有已完成工具也不会因该重试再次执行。界面不展示原始 reasoning，只给出固定中文分析状态。

### 3.5 ConversationManager

SessionState 保存完整进程内消息历史；ConversationManager 从该状态为每次请求构造新的受预算限制活动上下文，不修改原始消息。完整消息历史和发送给模型的上下文是两个不同概念：前者用于进程内审计，后者用于当前决策。

保留优先级从高到低为：系统约束、当前任务、活动检查点、当前计划、最近错误、近期完整交互组和已完成任务摘要。生产 CLI/TUI 为 `ConversationManager` 注入 Provider 暴露的 `ModelCapabilities`：DeepSeek V4 目录默认使用 1,048,576 token 窗口和 32,768 token 最大输出，未知模型保守回退到 65,536 token，也允许环境变量覆盖。输入预算预留输出与协议空间，80% 触发压缩、50% 为压缩目标；首次使用保守 token 估算，后续以 API `prompt_tokens` 校准。未提供模型能力的兼容调用仍使用原有字符预算。assistant 工具调用与对应 tool 结果作为原子交互组选择，避免产生不完整协议片段；压缩后强制内容仍超过硬输入上限才设置耗尽并停止。

### 3.6 PlanManager 与权限模式

计划项包含稳定 ID、描述、状态和验证方法。状态为 `pending`、`in_progress`、`completed` 或 `blocked`。计划由模型通过 `update_plan` 创建或更新，Manager 在替换 `SessionState.current_plan` 前原子校验完整快照，并保存隔离的内存变更历史。

当前规则要求计划非空、ID 唯一、同时最多一个 `in_progress`。新 ID 不能直接以 `completed` 出现，`pending` 或 `blocked` 不能跳过 `in_progress` 直接完成；验证失败时，`completed` 可以重新进入 `in_progress`。非法更新不改变当前计划。

计划结构拥有单调版本；状态变化不增加结构版本，描述、验证标准或步骤集合变化会撤销批准。基础 `plan` 模式只允许读取、规划和提问；模型用 `submit_plan` 提交当前有效版本，用户批准该版本后当前任务临时进入 `ask`，任务结束恢复基础模式。`ask` 对修改和 Shell 请求审批，`accept_edits` 自动允许普通工作区文件修改但仍审批敏感文件与命令。

### 3.7 ToolRuntime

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

多工具调用按响应顺序执行，以避免读写依赖和并发冲突。`PermissionGate` 在 Runtime 副作用前执行本地硬拒绝、模式判断和用户审批；修改性调用在执行前持久化权限决定与调用意图，执行后持久化结果。

前六个本地工具由默认 Runtime 注册；Controller 再注册绑定当前 PlanManager 的 `update_plan` 和只表达完成意图的 `finish_task`。默认限制为：Bash 30 秒，stdout 与 stderr 各 20,000 字符，单文件读取 100,000 字符，目录列表 500 项，搜索结果 200 条，单个搜索文件 1 MB。

### 3.8 TerminationPolicy

终止判断集中管理。模型调用 `finish_task` 只表示完成意图；只有计划非空且全部完成、完成请求包含非空 summary 和 verification，并且 Controller 在当前任务实际观察到有效验证工具结果时，TerminationPolicy 才接受正式成功。不满足条件时返回 `completion_requirements_not_met` 结构化拒绝，让模型继续处理。

有效证据包括退出码为 0 且未超时的 `run_command`，以及成功的 `list_directory`、`read_file` 或 `search_text`；写文件、替换文本、计划更新、普通文本、失败工具、非零命令和超时命令均不算验证证据。成功的文件写入或替换会清空此前证据，后续失败或超时的验证尝试也会使旧证据失效，确保完成依据晚于最近一次修改且没有被更新的失败结果推翻。

已实现的非成功终止包括：用户取消、显式任务总超时、连续错误、重复动作、无进展、上下文耗尽、模型失败、普通持久化失败、`persistence_ambiguous`、内部异常和普通文本响应。工具已产生副作用但结果无法记录时立即停止，报告“工作区可能已改变且不会自动重试”，恢复后不执行该调用。任务默认不设置总超时；每 60 个模型轮次结束一个执行周期，创建检查点并自动进入下一周期，累计轮次只用于展示和审计。动态上下文模式下连续错误或重复动作第一次达到阈值会压缩并恢复一次，再次达到同一阈值才停止；连续两个周期的可靠进展指纹相同则以无进展停止。

### 3.9 实时事件与可靠事实

实时 `LiveEventBus` 记录状态转换、上下文构造、模型 delta、工具、计划、重试和终止，只用于进程内界面；消费者异常被隔离，不影响 worker。可靠 `SessionJournal` 逐条 fsync 用户/assistant 消息、计划、交互、权限、工具意图/结果和任务边界；`JournalSessionRecorder` 是 Controller 使用的持久化端口，不能通过 `emit_safely` 静默失败。Snapshot 使用同目录临时文件、fsync 和原子替换保存完整状态。事件输出继续递归脱敏，API Key、认证头和密码不得进入任一通道。

## 4. 内部数据模型

```text
Message
  role: system | user | assistant | tool
  content: string
  reasoning_content: optional assistant-only string
  tool_call_id: optional string
  tool_calls: list[ToolCall]

ModelStreamEvent
  kind: text_delta | reasoning_delta | tool_start | tool_delta | usage | finish
  variant-specific JSON-safe fields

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

ProjectMetadata / SessionMetadata
  immutable project binding
  shared WorkspaceBinding
  session title and archive state

InteractionRequest / InteractionDecision
  session-scoped request ID
  permission | plan_approval | ask_user
  JSON-safe options and response
```

这些类型必须构造即校验并可转换为普通字典，以支持测试、journal、snapshot 和恢复。厂商 SDK 对象、Textual 控件、API Key、环境变量快照和其他不可序列化状态不得进入领域对象或 `SessionState`。

## 5. 状态机

```text
INITIALIZING
      |
  PLANNING <---- plan changed / rejected ----+
      |                                      |
      +---- submit_plan ----> WAITING_FOR_USER
                                  |
                              approved
                                  |
  EXECUTING <---- recoverable failure ----+
      |                                    |
      +---- permission / ask_user ----> WAITING_FOR_USER
      |                                    |
  VERIFYING -------- validation failed ----+
      |
  COMPLETED

任意活动状态可因用户取消或不可恢复错误进入 CANCELLED / FAILED。
```

`AgentStateMachine` 使用显式转换表，并把 `PermissionMode` 保持为独立策略。默认基础模式为 `plan`：有效计划必须经 `submit_plan` 等待用户批准后才能进入执行；计划结构变化会回到规划并撤销批准。`INITIALIZING`、`PLANNING`、`EXECUTING`、`VERIFYING` 和 `WAITING_FOR_USER` 可进入 `FAILED` 或 `CANCELLED`，终态不能通过普通转换重新进入活动状态。

## 6. 单轮数据流

1. ConversationManager 从 `SessionState` 构造模型上下文，记录模型窗口、Token 预算、校准估算、裁剪和压力状态。
2. Provider 产生严格流式事件；LiveEventBus 向前端发送 delta，assembler 独立生成唯一 `ModelResponse`。
3. 完整 assistant 消息先写 journal，再进入消息历史；失败草稿只存在于实时界面。
4. Controller 顺序处理工具调用；PermissionGate 在任何副作用前执行硬拒绝、持久化和用户审批。
5. 工具结果、计划更新和交互决定写 journal；界面同时消费脱敏状态事件。
6. TerminationPolicy 检查成功、失败、取消、持久化歧义或继续条件。
7. 若继续，进入下一轮；若结束，写任务边界与原子 snapshot，生成结构化摘要并返回当前前端。

Controller 收到普通文本且没有工具调用时，以 `assistant_response` 停止并明确保持非成功状态。`finish_task` 被拒绝时会把结构化错误写回消息历史并从 VERIFYING 返回 EXECUTING；只有 TerminationPolicy 接受后才进入 COMPLETED。

## 7. 上下文策略

每次请求必须保留系统约束、原始用户任务、活动检查点、当前计划和最近错误，并优先选择检查点后的近期完整交互组。单次工具输出在活动上下文副本中按独立上限保留头尾；达到模型能力对应的压缩阈值后，Controller 先保存宿主生成的权威事实，再用无工具模型请求补充设计决定、待办和下一步；摘要失败时只使用确定性事实。完整 `SessionState.messages` 和 journal 不因构造或压缩而删除。

每个任务生成 `TaskSummary`；异常中断还保存 `ActiveTaskCheckpoint`，包含原始请求、Plan、执行周期、文件与验证证据、已完成工具调用 ID、最近错误和下一步。重新打开会话本身不调用模型；TUI 明确提供“继续中断任务”和“结束该任务”。继续时从检查点恢复而不创建新的原始任务，也不重新发送中断前旧 assistant 长文本；批准签名仍有效时恢复执行，否则安全回到规划审批。`/context` 展示模型窗口、有效输入、估算/实际 Token、阈值、压缩次数和执行周期。运行中执行 `/compact` 时只标记请求并在下一安全边界压缩；中断任务空闲时立即生成不调用模型的确定性检查点；已完成任务空闲时移除详细消息但保留 `TaskSummary`，并通过 journal 与 snapshot 持久化。`/clear` 仍会同时清除消息和任务摘要，不回滚工作区文件或删除 journal。

## 8. 错误和恢复

- 配置错误：CLI 从 CodingAgent 项目根目录 `.env` 读取认可字段，并以进程环境同名值覆盖；该隔离映射不写回 `os.environ`。`AgentConfig.from_env()` 在启动阶段拒绝缺失 API Key、非正数轮数或非法超时，不进入 Agent 循环；配置对象的调试表示不包含 Key。
- 可恢复 API 错误：连接、超时、限流和服务端错误在 Provider 内最多调用三次，等待间隔依次为 0.5 秒、1 秒；认证及其他客户端错误不盲目重试。
- 非法或中断模型流：已结束但结构非法的响应返回不可重试 `invalid_response`，取消返回 `cancelled`；缺少 finish 的正常流结束返回 `incomplete_stream`，Controller 清除界面草稿并重试当前模型轮次一次。所有路径都不持久化半成品 assistant、不执行部分工具参数，也不重放既有工具。
- 权限或路径错误：拒绝执行，不允许模型绕过策略。
- 命令非零退出：作为有效观察结果返回，不等同于运行时崩溃。
- 命令超时：终止进程组并记录部分输出。
- 内部异常：保留会话一致性，普通模式隐藏敏感堆栈。
- Controller 错误：模型异常映射为 `model_failure`；未预期编排异常映射为固定脱敏的 `internal_error`。连续失败工具结果达到阈值时停止，任一成功工具结果清零连续错误计数。
- 持久化错误：关键事实无法写入时停止为 `persistence_error`；修改性工具已经完成而结果无法写入时停止为 `persistence_ambiguous`，提示可能存在副作用并禁止自动重跑。
- 用户中断：ApplicationRunner 设置 CancellationToken；Provider 在 chunk 边界关闭流，Shell 终止进程组，文件原子写完成后再报告取消。底层网络迭代器若阻塞，抢占时机仍取决于 SDK 返回控制。
- 进程中断后恢复：只恢复 journal 中完整持久事实，不恢复流式草稿，也不自动重放工具。下一任务继承原始需求和持久计划的中断摘要；无人等待的旧审批先持久取消，再由新模型轮次根据当前工作区重新规划。

## 9. 安全模型

文件路径先相对于工作区解析，再规范化并检查最终真实路径仍位于根目录内。必须考虑绝对路径、`..` 和符号链接逃逸。

BashTool 通过外层 `bash -lc` 加载登录环境，再由内层启用 `errexit` 和 `pipefail` 的 Bash 执行原始命令；两层之间以位置参数传递命令，不重新拼接模型文本。工具固定工作目录、创建独立进程组、限制时长和输出，并保留显式退出码。未被 `if`、`&&` 或 `||` 等条件结构处理的顺序命令或管道失败会停止后续执行，避免尾部成功命令掩盖失败；调用方仍可用 Bash 条件结构明确表达可接受的失败。

CommandPolicy 在启动 Bash 前识别明显危险命令。提权、系统控制、磁盘设备和删除工作区根目录属于不可审批硬拒绝；其他高风险命令只允许单次批准，普通 Shell 仍按当前权限运行。文件审批基于相对目标和调用摘要，等待期间目标变化会使预览失效。由于未识别命令理论上仍可访问工作区外资源，该设计只能称为安全护栏；需要强隔离时应在容器或受限账户中运行整个 Agent。

## 10. 增量扩展点

- 迭代二已实现；设计见 `docs/ITERATION_2.md`，执行记录见实施计划和 `docs/PROJECT_STATE.md`。
- 会话绑定当前只支持 `shared`；未来可在 `WorkspaceBinding` 边界增加 Git worktree，但不在当前实现中管理 worktree。
- 可选后续包括工作区 undo、会话导出、受控 steering 和长期项目记忆。
- 其他模型：实现新的 `ModelProvider`。
- 新工具：实现统一 Tool 接口并注册，不改 Controller。

## 11. 迭代二已实现架构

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

实际实施顺序为领域契约、流式 Provider、持久会话、权限与 Plan、ApplicationRunner、Textual TUI、离线集成收口。该顺序先稳定跨层协议再接界面，TUI 没有持有 SDK chunk、Controller 内部状态或界面专用权限规则。

实时事件与可靠事实属于不同通道：LiveEventBus 可容忍消费者故障并允许合并文本 delta；SessionJournal 的关键写入不能静默失败。模型流只有完整结束并通过 assembler 校验后才生成持久 assistant Message。修改性工具执行前必须持久化调用意图和权限决定；工具已经执行但结果记录失败时终止为 `persistence_ambiguous`，恢复后不得自动重跑。

一个项目可以包含多个 session，一个 session 的 project_id 创建后不可变。迭代二只实现共享工作区绑定，未来再增加每会话 Git worktree。Textual 运行在主线程，Agent 在单 worker 中同步运行；两者只通过严格事件、等待式 Broker 和 CancellationToken 协作。

## 12. 验证与维护

验证本文时，应检查代码目录与组件职责、状态枚举、工具清单、内部类型、`docs/ITERATION_2.md` 和测试名称是否一致。新增跨组件依赖、状态或安全边界时必须更新本文；重大选择同时记录 ADR。本文描述已实现接口，实际命令结果、外部验证和暂存风险以 `docs/PROJECT_STATE.md` 为准。
