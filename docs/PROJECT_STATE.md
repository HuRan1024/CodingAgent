# CodingAgent 当前项目状态

## 文档上下文

- 项目：CodingAgent
- 用途：为用户和新的 AI 会话提供唯一、最新的实施状态与交接信息
- 适用范围：当前分支、已完成工作、验证记录、风险和下一步
- 当前状态：活动文档
- 最后更新时间：2026-09-02
- 权威内容：实际进度；计划安排以 `docs/ROADMAP.md` 为准

## 当前里程碑

迭代一 Task 1 至 Task 8 和迭代二 Task 9 至 Task 15 已完成实现并纳入本地提交。Task 15 的全面离线门禁已通过。提交后针对真实 DeepSeek `Model error` 的 P0 诊断确认：SDK 会合法产生只包含空白字符的文本、reasoning 或工具参数增量，核心事件类型错误地用 `strip()` 将其判为空；同时模型可见的 `update_plan` 契约没有完整说明严格状态迁移。两项最小修复已通过单元回归、13 轮真实生产 Agent 闭环和正式 plain CLI E2E。此后 Textual TUI 居中单栏重构和长任务上下文增强已纳入本地提交；本轮空闲压缩、恢复按钮、命令详情与 `ask_user` 历史正文修复尚未提交。其余两个迁移后 Agent E2E 尚未复跑，干净环境安装复核、真实 Linux 终端 TUI、视频、最终 `README.txt` 和 ZIP 仍属于后续最终交付阶段。

## 当前仓库状态

- 主要分支：`main`
- 远程跟踪：`origin/main`
- 当前交付基线：Task 6 受限上下文、持续 CLI、结构化事件，以及 Task 7 的隔离演示、真实与 FakeModel 恢复闭环、需求追踪矩阵和严格 Bash 退出码保护；
- 提交哈希、工作区清洁度和远程同步状态属于易变运行信息，交接时分别以 `git log -1` 和 `git status --short --branch` 的实时结果为准，本文不复制可能在提交或 push 后立即失效的值。

## 已确认的关键决定

- Python 3.11 及以上、CLI、Linux-first；
- 默认 DeepSeek API，通过 Provider 接口隔离厂商协议；
- DeepSeek 默认 Base URL 为 `https://api.deepseek.com`，默认模型为 `deepseek-v4-flash`，均可通过环境变量覆盖；
- 已完整支持 `reasoning_content` 的流式、序列化、上下文管理和工具调用回传；thinking 自 2026-09-02 起默认开启，可通过环境变量显式关闭，真实契约复跑仍需单独授权；
- 分层单 Agent 状态机；
- 通用“规划、执行、验证”工作流；
- 工程可靠性是核心能力；
- 工作区限制、命令超时、输出限制和危险操作控制；
- 迭代一支持进程内持续会话；迭代二实现用户状态目录中的项目级多会话恢复，一个项目可有多个会话，一个会话只绑定一个项目；
- 迭代二以完整流式 Provider、可靠 SessionJournal、`plan`/`ask`/`accept_edits`、Plan 版本审批、ask_user、取消和 Textual TUI 为核心范围；
- 同项目不同会话当前计划共享工作区但隔离状态，底层预留未来 `git_worktree` binding；
- 实时 LiveEventBus 与可靠 SessionJournal 分离，关键持久化失败不能通过 `emit_safely` 静默忽略；
- Textual 通过 `tui` extra 声明为可选依赖；交互 TTY 且依赖可用时默认进入 TUI，`--plain` 强制 plain，非 TTY 自动使用 plain，显式 `--tui` 条件不满足时明确失败；plain CLI 不在模块导入期依赖 Textual；
- checkpoint/undo、`/compact`、任意运行中 steering、MCP、Subagent 和自动记忆不属于迭代二核心；
- 较重测试、每次 commit、每次 push 均需用户分别确认。

## 已完成

- 读取并提炼考核题目要求；
- 确认技术、平台、功能范围和安全边界；
- 确认组件架构、上下文策略、错误恢复和终止规则；
- 确认开发、测试和 Git 工作流；
- 确认 AI 自回归文档体系；
- 确认 2026 年 8 月 27 日至 9 月 2 日的开发安排；
- 已将确认方案写入入口、需求、架构、开发、测试、路线图、状态和架构决策文档。
- 已创建 Python 3.11 `src/` 工程骨架、pytest 与 Ruff 配置、空白环境变量示例和 Python 忽略规则；
- 已实现 `MessageRole`、`PlanStatus`、`AgentPhase`、`ToolCall`、`Message`、`UsageInfo`、`ModelResponse` 和 `PlanItem`；
- 已实现 `ToolError`、`ToolResult` 及成功/失败字段一致性检查；
- 已实现 `SessionState.new()`、嵌套 `to_dict()` / `from_dict()`、JSON 兼容性和构造期严格校验；
- 已用单元测试覆盖嵌套往返、默认值隔离、枚举和计数校验、消息约束、工具结果约束、非法反序列化和凭据字段排除。
- 已实现 `ModelProvider` 协议和按预设响应队列工作的 `FakeModelProvider`，请求以深拷贝快照记录，队列耗尽产生明确错误；
- 已实现 `ToolSpec`、`ToolLimits`、`ToolContext`、`ToolOutcome`、`ToolExecutionError`、`ToolRegistry` 和 `ToolRuntime`；
- 已实现项目所需 JSON Schema 子集，对未知工具、缺失或额外字段、字符串、布尔、整数、最小值和最短长度进行结构化校验；
- 已实现 `list_directory`、`read_file`、`search_text`、`write_file` 和 `replace_text`，包含确定性排序、输出预算、UTF-8、显式覆盖及原子写入；
- 已实现 `WorkspacePolicy`，拒绝绝对路径、Windows 路径、反斜杠、`..` 和越界符号链接；
- 已实现 `run_command`，在登录环境内用启用 `errexit`/`pipefail` 的严格 Bash 执行命令，固定工作目录、保留未处理失败的退出码、创建独立进程组、持续排空有界输出，并在超时后终止整个进程组；
- 已实现危险命令识别；当前无审批界面，递归删除、提权、系统控制、磁盘设备、破坏性 Git 和依赖变更返回 `approval_required` 且不执行；
- 已实现最小 `AgentController`，顺序执行多工具调用，把完整 `ToolResult.to_dict()` 作为 tool 消息回传，并支持 `assistant_response`、`max_iterations` 和 `model_error` 三种非成功停止原因。
- 已实现 `AgentConfig.from_env()`，读取 API Key、Base URL、模型、最大轮数和命令超时；空白可选值回落到默认值，非法数值在启动期失败，配置对象的 `repr` 不暴露 Key；
- 已实现 `DeepSeekProvider`，把内部 system、user、assistant、tool 消息及工具 Schema 转换为 Chat Completions 请求，并把文本、多个工具调用、finish reason 和 usage 转换回内部类型；
- 已实现 Provider 协议错误和 API 错误分类；非法或非对象 JSON 参数不执行，认证及客户端错误不重试，连接、超时、限流和服务端错误最多调用三次并递增等待；
- 已声明 OpenAI Python 客户端运行依赖，默认 pytest 排除 `contract` 标记，并提供五个需显式授权和真实 Key 的 DeepSeek 契约测试，覆盖普通文本、结构化工具调用、工具结果回传及两个控制工具 Schema。
- 已实现显式 `AgentStateMachine` 转换表，非法阶段转换不修改当前状态，活动状态可进入 FAILED 或 CANCELLED，终态不能直接恢复为活动状态；
- 已实现 `PlanManager` 完整快照原子更新，校验非空计划、唯一 ID、合法状态迁移、最多一个 `in_progress`、未完成项删除和新项伪造 completed 等情况，并保留隔离的内存历史快照；
- 已扩展项目使用的 JSON Schema 子集，支持嵌套 object、array、enum 和 minItems，以校验结构化计划；
- 已实现 `update_plan` 和 `finish_task` 控制工具；前者绑定当前 PlanManager，后者只产生包含 summary、verification 和 limitations 的完成请求；
- 已实现 `TerminationPolicy`，只有非空已完成计划、非空完成说明和 Controller 实际观察到的成功命令或只读检查同时存在时才接受成功；
- 已将规划、执行、验证状态机接入 AgentController；无计划执行和无证据完成均结构化拒绝，普通 assistant 文本保持非成功，成功报告携带摘要、验证和限制；
- 已实现用户取消、最大轮数、总超时、连续错误、重复动作、上下文耗尽、模型失败、内部错误和 assistant_response 等终止原因，其中内部错误使用固定脱敏消息。
- 已实现严格可序列化 `TaskSummary` 和 `active_task_start_index`；Controller 对成功、普通文本、取消、模型失败和内部错误统一生成一次任务摘要，并保留完整进程内消息历史；
- 已实现 `ConversationManager`，默认使用 60,000 字符预算、75% 目标占用和 8,000 字符 tool 消息上限；系统约束、当前任务、计划与近期错误为强制内容，assistant 工具调用及对应 tool 结果原子选择，截断只修改请求副本；
- 已实现 `EventKind`、`AgentEvent`、EventSink Protocol、Null/Recording/Console sink 和 `emit_safely`；事件外发前递归脱敏凭据字段及显式敏感值，同时保留 usage；
- 已为 DeepSeekProvider 增加可选 EventSink，只在实际执行可恢复重试前发送不含请求正文或凭据的 `model_retry`；
- 已将上下文构造、耗尽检查、模型/工具/计划/阶段事件、工具观察证据、任务摘要和 KeyboardInterrupt 取消接入 AgentController；同一 Controller 可在取消后继续下一任务；
- 已实现 `InteractiveSession` 和 `coding-agent` 脚本入口，支持同一进程连续任务、`/help`、`/clear`、`/exit`、空输入、EOF 和输入阶段 Ctrl+C；CLI 根据源码位置自动读取 CodingAgent 项目根目录 `.env`，进程环境优先且不污染全局环境。
- 已创建唯一的 `tests/fixtures/demo_projects/happy_path` 黄金基线，以用户名规范化缺陷稳定产生三个失败测试；`prepare_demo_project()` 只复制到不存在的新目录、过滤缓存且拒绝覆盖，真实运行现场保存在已忽略的 `tests/.demo_runs/`；
- 已添加需显式选择的真实 Agent/CLI 端到端测试，覆盖规划执行验证成功、先失败后修正、同一会话连续双任务、正式 CLI 入口和实际 API Key 不出现在 stdout/stderr。
- 已添加确定性 FakeModel 失败恢复集成测试，在真实临时工作区执行计划、读取、两次修改、失败和成功验证，并断言正式完成所需的计划与退出码证据；
- 已添加必须需求追踪矩阵，自动从 `docs/REQUIREMENTS.md` 提取 REQ-001 至 REQ-019，并校验每项映射到现存负责组件、正常路径和失败或边界路径测试；
- 已确认迭代二需求与技术方案，新增自包含 `docs/ITERATION_2.md`、ADR-0005 和 Task 9 至 Task 15 的 TDD 实施计划；现有需求、架构、开发、测试和路线图已同步为“计划中”，未把目标能力误写为已实现。
- Task 9 已为 `Message` 增加仅 assistant 可携带的非空可选 `reasoning_content`，并纳入精确字段校验和 `to_dict()` / `from_dict()` 往返；Provider 解析、流式聚合和 reasoning 回传仍留在 Task 10。
- Task 9 已实现线程安全且幂等的 `CancellationToken`，并定义文本、reasoning、工具开始、工具参数、usage 和 finish 六类严格 `ModelStreamEvent`；事件只保存项目自有类型和 JSON 可序列化字段。
- Task 9 已定义 `ProjectMetadata`、`SessionMetadata`、`WorkspaceBinding` 和 `ContextCheckpoint`；会话 ID/checkpoint ID 使用规范 UUID，checkpoint 校验事件序号范围，会话元数据保留后续 rename/archive 所需标题和归档状态，工作区绑定当前只接受 `shared`。
- Task 9 已定义 `PermissionMode`、`PermissionDecision`、`InteractionRequest`、`InteractionDecision` 和不依赖 CLI/Textual 的 `InteractionPort`；项目恢复边界可通过 `require_session_project()` 拒绝跨项目会话绑定。
- Task 10 已把 `ModelProvider` 切换为接收 `CancellationToken` 的 stream-first 协议，并提供只消费同一事件流的共享 `collect_response()`；FakeProvider 既接受确定性事件序列，也把旧 `ModelResponse` 转成相同流式路径。
- Task 10 已实现严格 `ModelStreamAssembler`：分离聚合文本、reasoning 和交错多工具参数，只在 finish 后解析 JSON 并构造完整响应；重复 finish、finish 后普通事件、工具索引断裂、缺失 start、非法或非对象参数、重复 usage、空流及取消均产生明确且不可重试的内部错误。
- Task 10 已把 DeepSeek 改为 `stream=True` 和 usage 尾块协议，SDK chunk 立即转换为项目自有事件；支持默认开启、可显式关闭的 thinking、assistant reasoning 回放、多工具增量、流关闭和重试边界，有效文本/reasoning/工具参数增量出现后不再重试。
- Task 10 已让 Controller 直接聚合 Provider 事件并向 EventSink 发送严格可序列化的 `model_stream_event`；仅在 assembler 成功后追加 assistant 消息，流失败或取消不会保存草稿，取消后 Controller 仍可复用。ConversationManager 现把 reasoning 计入字符预算，并继续把 assistant reasoning、工具调用及对应结果作为同一原子组选择或省略。
- Task 10 已新增真实 DeepSeek 文本流、thinking/reasoning 回放和流式工具调用契约节点，并把真实 Agent E2E 的记录包装器迁移到 stream-first 协议；这些真实节点仅写入，未在本任务运行。
- Task 11 已实现 Linux-first 状态路径：默认使用 `${XDG_STATE_HOME:-~/.local/state}/coding-agent`，允许显式状态根覆盖；项目 ID 由规范化绝对工作区路径生成稳定 SHA-256 摘要，并在 `project.json` 保存可读的 `shared` 工作区绑定。
- Task 11 已实现严格 `SessionEvent` 和 `SessionJournal`：持久事件使用项目自有、JSON 可序列化类型，按会话内连续序号逐行追加 UTF-8 JSONL，每次写入 flush/fsync；只忽略未换行的尾部半条记录，中间损坏、已换行的非法尾记录、重复/跳号及在半条尾记录后继续追加均显式失败且不改写原文件。
- Task 11 已实现 `SessionStore.create/list/resume/rename/archive/snapshot`、确定性首任务标题、保留历史的 clear-context 和严格 `SessionRecovery`；每个 session 拥有独立 metadata、snapshot、journal 和 checkpoints 目录，归档不硬删除。快照通过同目录短临时文件、flush/fsync 和 `os.replace` 原子更新，替换失败保留旧快照并清理临时文件。
- Task 11 恢复先校验当前项目与 `WorkspaceBinding`，再载入快照并回放 journal 尾部；跨项目恢复被 `require_session_project()` 拒绝，中断任务标记为 `interrupted`，未回答的 `InteractionRequest` 保持待处理，模型流失败产生的 assistant 草稿不会进入恢复状态。
- Task 11 已扩展 plain CLI 的 `/new`、`/sessions`、`/resume`、`/rename`、`/archive`、`/clear`、`/status` 和 `--new`、`--resume`、`--continue`；用户消息在调用模型前写 journal，任务终止后写 journal 并更新快照，journal 失败停止当前交互，快照失败则保留 journal 并明确警告。
- Task 12 已实现三种本地权限模式与固定决策顺序：硬拒绝优先于 Plan 限制、敏感/高风险判断、`accept_edits`、当前运行期精确规则和用户审批；工作区越界、提权/系统/设备命令及删除工作区根目录不能获批，高风险与敏感操作不能生成运行期规则。
- Task 12 已实现只公开操作摘要、相对目标或完整命令及简短原因的 `ToolPreviewer`；调用摘要和源文件摘要仅保留在私有决策字段，文件或参数在等待审批期间变化会返回 `stale_preview` 且不执行工具。
- Task 12 已实现线程安全、每会话单 pending 的 `InteractionBroker`：请求先写 journal 再等待，回答先持久化再唤醒；恢复请求保留原 request ID，错误 ID/选项不唤醒，取消写入拒绝性决定并使当前交互返回取消。
- Task 12 已为 Plan 结构增加版本、摘要和当前版本批准状态；状态变化不改变结构版本，描述、验证标准或步骤集合变化会增加版本并撤销批准。`submit_plan` 把具体版本写入持久审批正文并等待，批准后当前任务从基础 `plan` 临时进入 `ask`，任务结束恢复基础模式；`ask_user` 返回结构化 tool result。
- Task 12 已在 `ToolRuntime` 执行工具前接入权限门；修改性调用在副作用前持久化权限决定和调用意图，结果随后持久化，前置持久化失败不执行工具，结果持久化失败返回 `persistence_ambiguous`。`AgentController` 仅在显式传入权限门时注册新控制工具和启用等待态；当时保留的直接 Controller 兼容路径现与 Task 13 的 plain CLI runner 接线并存。
- Task 13 已实现线程安全 `LiveEventBus`：按发布顺序向每个订阅者发送独立的严格 `AgentEvent` 副本，单个消费者修改事件或抛出异常不会影响其他消费者或 Agent worker；总线实现现有 `EventSink` 协议且不承担持久化。
- Task 13 已实现单活动任务 `ApplicationRunner.start/cancel/wait/close`，统一拥有当前 `SessionState`、worker、每任务独立 `CancellationToken`、`InteractionBroker` 和实时总线；busy/closed 状态明确拒绝非法启动，worker 异常映射为固定脱敏错误，用户消息与终止边界写入 journal 后更新可恢复快照。
- Task 13 已把同一个取消令牌传入 Controller、Provider 和 `ToolContext`。Shell 在 50ms 轮询边界观察取消，先向独立进程组发送 SIGTERM，宽限期后按需 SIGKILL，并保留有界 stdout/stderr 与 `cancelled`、`forced`、`partial_output` metadata；文件修改继续完成原子替换，再在安全边界报告取消，已产生的副作用不宣称回滚。
- Task 13 已让 plain CLI 通过同一个 ApplicationRunner 创建 `PermissionGate`、broker、journal 与实时事件总线；文本/reasoning 增量和简洁工具状态按行显示，完整流式文本不重复打印，权限、Plan 审批与 `ask_user` 使用同一个严格 `InteractionRequest` 行式回答。旧的直接 Controller 构造路径保留给兼容测试，不复制权限规则。
- Task 13 已修正权限汇合边界：没有权限门时 `BashTool` 继续返回 `approval_required`；已有权限门时，高风险命令必须先由 gate 评估和持久化，明确批准后不会再被 Shell 的旧兜底策略二次拒绝。
- Task 14 已声明 `tui` 可选依赖并安装获批的 Textual 8.2.8；`cli.py` 只在实际选择 TUI 后延迟导入界面，新增 `--plain`、`--tui`、TTY 与依赖可用性选择边界。有历史且未显式指定会话时必须显示 New/Resume 选择，不自动附着最近会话；无历史时直接创建新会话。
- Task 14 已实现不导入 Textual 控件的不可变 `WorkbenchState` reducer，合并文本/reasoning 草稿、以最终 assistant 消息替换草稿、原位更新工具状态、保留工具折叠状态，并归约 Plan、Context、Interaction、错误和终止事件；用户提交消息也先进入同一时间线状态。
- Task 14 的 Textual 工作台已重构为最大 100 列的居中单栏：顶部只保留项目与会话，模型、权限、上下文和快捷键下沉到底注；恢复会话会回填消息历史，assistant 正文使用 Markdown，稳定历史与实时草稿独立更新。普通工具按模型轮次分组、默认折叠，只显示脱敏动作、状态、退出码、耗时、截断和短错误。
- Task 14 已把 Plan、Context、Session、slash 建议、`/help`、权限、Plan 审批和 `ask_user` 统一为 Composer 下方的按需 Surface；Enter 提交、Ctrl+Enter 换行，运行中 Composer 保持可编辑但不排队提交。Plan 默认压缩为完成数和当前步骤；时间线在底部自动跟随，用户上滚后显示新内容提示；SessionPicker 中 New Session 与历史行尺寸一致。
- TUI 第二轮视觉与交互修正已把用户和助手消息改为左右区分的紧凑卡片并增加 Markdown 列表行距；`ask_user` 的任意模型选项会在底部 Surface 动态生成可点击按钮，同时保留自定义回复，补充输入使用 Enter 提交、Ctrl+Enter 换行。生产系统提示与 `ask_user` 工具说明要求所有面向用户的回复、问题、计划和摘要跟随用户语言，中文任务保持中文。
- TUI 计划审批将长正文限制在可滚动区域，当前只显示“批准计划”和“拒绝该计划，输入其他要求”两个明确动作；修改输入仅在选择后展开，避免把输入的“批准”当成修改反馈。权限审批另行保留“仅允许本次”“本轮持续允许”和“拒绝”，三项使用紧凑低饱和按钮并保持同屏可见。系统提示把语言规则提升为首要约束，覆盖 assistant 文本及计划、提问、选项、摘要等自然语言工具参数；`submit_plan` 契约要求只认 `approved=true`，拒绝后不得原样重复提交。
- 中断恢复会在下一任务开始前把未完成区间压缩为“原始请求、后续请求、最后持久化计划和重新核验要求”的摘要，旧 assistant 长文本不再重新进入模型上下文；恢复后无人等待的旧审批会先持久取消，不伪造已消失的模型轮次，也不自动重放工具副作用。
- TUI 第三轮快速修正改用 Textual anchor 生命周期记录底部跟随，避免控件重组期间瞬时 `is_vertical_scroll_end=false` 误弹“有新内容”；运行中先解析标记为可用的 slash 命令，使 `/plan` 能稳定展开而不被 busy 守卫吞掉。初始空状态、标题和 Composer placeholder 提升为高对比文本，底部 Surface 最大高度改为视口比例，真实长计划审批可持续显示正文及四个中文动作。
- TUI 第四轮快速修正将 slash 建议改为保留全部匹配项的 Textual `OptionList`，方向键移动高亮时自动滚动，不再只能访问前五至六项。规划提问建议改为带编号、标题和完整说明的纵向卡片，建议区独立滚动，普通选项外只保留“输入其他要求”。时间线动态条目增加稳定根容器，应用入口同时拒绝已经脱离 DOM 的 MouseDown 命中目标，覆盖内部 `Markdown` 子控件在重组后父节点为空的 Textual 8.2.8 崩溃。
- TUI 与 plain CLI 不再展示模型原始 reasoning，只显示一次固定中文“正在分析任务与下一步操作…”状态，避免内部思考文本突然切换为英文。默认最大模型轮次从 20 提高到 60，本机 `.env` 已同步生效；达到轮次、连续错误或总时限时，TUI 会给出中文暂停原因和“继续”提示，不再静默表现为中断。
- TUI 不再把“助手正文以冒号结尾、随后调用 `ask_user`”显示成疑似截断消息：Controller 工具开始事件携带完整且明确面向用户的问题文本，实时 reducer 会把问题接回同一助手卡片；恢复历史时从持久化 assistant 工具参数重建相同正文。`finish_task` 仅在实际成功的 ToolResult 返回后，把 summary、verification 和非空 limitations 接回同一助手卡片；被拒绝的完成声明不会展示。控制工具 JSON 和内部调用详情仍保持隐藏，底部选项 Surface 行为不变。
- 恢复上下文现优先预留最多 8,000 字符给压缩任务摘要，始终优先保留原始任务与最近两次摘要，不再因 read/search 完整结果使约 23KB 的摘要整体被预算丢弃。明确输入“继续/接着/continue/resume”时，Controller 会从持久工具结果核验当前计划确已批准且结构未变化；满足条件后恢复执行态和询问权限模式，否则仍安全回到规划审批。
- Task 14 已让 TUI 与 plain CLI 共用 `SessionStore`、`ApplicationRunner`、`LiveEventBus` 和 `InteractionBroker`，没有把 Textual 控件写入 Controller、Provider、工具、持久化事件或领域状态，也没有实现多会话并发运行、主题编辑器或 Task 15 能力。
- Task 15 已新增五个确定性离线集成场景：完整 Plan 批准—修改—失败验证—修复—成功验证—完成—恢复闭环、流中断恢复、工具结果持久化歧义、同项目多会话/临时权限隔离，以及简洁 `/plan`、`/context` 输出。
- Task 15 已增加 `JournalSessionRecorder` 持久化端口，使完整 assistant、plan 和所有 tool result 与用户、交互、权限、工具意图及终止边界一起按连续序号写 journal；实时 LiveEventBus 仍是可容错界面通道，不承担可靠事实。
- Task 15 已把 `persistence_error` 与 `persistence_ambiguous` 提升为独立终止原因；后者在副作用完成但结果落盘失败时立即停止、明确提示可能改变工作区且不会自动重试，恢复后不消费下一次模型响应。
- Task 15 已让工具完成事件携带严格 ToolResult；TUI 对 `run_command` 非零退出显示失败而非误报成功，并在 context 视图区分字符估算与最近 API usage。plain CLI 和 TUI 均提供 `/plan`、`/context`。
- Task 15 已把 REQ-020 至 REQ-030 提升为当前必须需求，并扩展自动矩阵至 REQ-001 至 REQ-030；每项均引用现存组件、正常路径和失败或边界测试。
- Task 15 真实协议复核发现 DeepSeek SDK 的工具参数续块会保留 `index`，但把已在首块给出的 `id`、`name` 和 `type` 置为 `None`；Provider 现只对已开始的同一调用接受该合法续块，首块和其他工具类型仍严格拒绝。
- Task 15 为生产 CLI/TUI 的 `ConversationManager` 注入固定、非持久化的系统工作流约束，明确 Plan 只读探索、`update_plan`、`submit_plan`、审批、执行、验证和 `finish_task` 顺序；系统约束计入上下文预算但不污染 `SessionState`。plain CLI 默认终端把同一响应的文本 delta 连续写在一行，避免逐 token 换行；注入式测试输出保持原接口。
- P0 真实 API 诊断已用原始 SSE 证明 DeepSeek 会在合法流中把单个空格、换行或制表符作为独立增量；`ModelStreamEvent` 现只拒绝真正的空字符串，完整保留空白文本、reasoning 和工具 JSON 参数片段，其他标识符仍使用去空白后的严格非空校验。
- P0 同时把 `PlanManager` 的既有严格约束完整暴露给模型：常规路径按 `pending -> in_progress -> completed` 推进、最多一个 `in_progress`、新项可从 pending/in_progress/blocked 开始但不得直接 completed、blocked 必须先恢复为 pending 或 in_progress 才能完成、completed 只能保持或重开为 in_progress，且不得为建立或提交计划创建元计划项；没有放宽核心状态机。
- 长任务增强已新增严格 `ModelCapabilities` 和 `TokenBudget`：DeepSeek V4 目录默认按 1,048,576 token 上下文、32,768 token 最大输出计算，未知模型保守回退 65,536 token；生产 CLI 把 Provider 能力传给 `ConversationManager`，并允许环境变量覆盖窗口、输出、有效占比和压缩阈值。API `prompt_tokens` 会校准后续估算，兼容测试路径仍保留原字符预算。
- 默认任务总超时已取消；`CODING_AGENT_TASK_TIMEOUT` 只有显式正数才启用，0 或留空表示不限时。60 个模型轮次现在是滚动执行周期而非任务硬上限：周期边界保存检查点、压缩旧交互并自动续跑，报告和界面使用累计轮次。连续错误或重复动作在动态上下文路径第一次达到阈值会执行一次安全恢复，再次达到才停止；连续两个周期无可靠进展会停止，避免无限空转。
- `ActiveTaskCheckpoint` 与 `context_checkpoint` journal 事件已保存原始需求、Plan/批准签名、周期计数、修改文件、验证证据、最近错误、已完成调用和受限语义摘要。异常或取消结束不再清除活动任务；journal 回放保留 `resumable=true` 的检查点。用户重新打开会话不会触发 API，TUI 通过“继续中断任务”或“结束该任务”明确决定；继续时排除中断前旧 assistant 正文并恢复证据，输入新任务则结束旧检查点而不重复生成摘要。
- `/context` 现展示模型窗口、最大输出、有效输入、估算/实际 Token、压缩阈值、压缩次数、执行周期和累计轮次；运行中 `/compact` 会在下一安全边界请求混合压缩。`.env.example` 已记录所有长任务预算参数，系统语言约束继续要求中文任务的回复、计划、问题、选项和摘要保持中文。
- `/compact` 现同时支持三种状态：运行中仍延迟到下一安全边界；错误中断后空闲时立即生成不调用模型的确定性检查点；正常任务完成后空闲时删除详细消息但保留 `TaskSummary`，并把压缩边界写入 journal 与 snapshot。恢复确认按钮使用三行有效内容区，中文标签可见且真实点击会提交“继续”；工具活动折叠标题仍保持简洁，展开 `run_command` 时显示实际执行命令与退出码。

## 尚未完成

- 最终阶段的干净环境 README 安装路径复核、人工 Linux 终端/TUI 检查、演示视频、1000 汉字以内 `README.txt`、公开仓库检查和 ZIP；
- 迁移后的失败恢复和连续双任务两个真实 Agent E2E 尚未在本次 P0 修复后复跑；现有 13 轮真实 Agent 成功闭环和正式 CLI E2E 已覆盖生产 Provider、计划审批、工具执行与完成路径，但不能替代这两个专门场景。

## 最近验证

- `finish_task` 总结回填的两个 TDD 节点首先得到 `2 failed, 9 passed in 2.51s`，证明实时事件和恢复历史都会只留下“任务总结：”；最小 reducer 修复后为 `11 passed in 1.09s`。Textual Pilot 直接断言恢复 Markdown 卡片显示 summary、验证和限制，结果为 `1 passed in 5.91s`；最终 TUI reducer 与完整 Pilot 两个文件为 `29 passed in 22.80s`，Ruff 与格式检查通过，`compileall` 退出码为 0。本轮未联网、未调用真实 API。
- `ask_user` 冒号后正文恢复的两个 TDD 节点首先得到 `2 failed, 6 passed in 2.76s`，真实证明实时 reducer 和会话回填都只保留冒号前 assistant 文本；最小修复后同一文件为 `8 passed in 1.04s`。Textual Pilot 进一步验证恢复后的 Markdown 卡片含完整问题且现有选项/Enter 交互不回退，结果为 `2 passed in 9.18s`。格式化后的最终受影响集合为 `30 passed in 23.21s`，6 个文件 Ruff 为 `All checks passed!`、格式检查为 `6 files already formatted`，`compileall` 退出码为 0；本轮仅只读检查用户本地会话状态，没有联网或调用真实 API。
- 空闲压缩、恢复按钮和命令详情 TDD RED：首批五个节点得到 `5 failed in 22.11s`，分别证明 runner 空闲时拒绝压缩、恢复按钮 `content_region.height=0`、实时与恢复工具组均丢失命令，以及 Controller 工具开始事件未携带 invocation；最小修复后为 `5 passed in 10.64s`。随后正常完成态空闲压缩节点先得到 `1 failed in 5.76s`，增加保留 `TaskSummary` 的持久压缩边界后，运行中/中断空闲/完成空闲与两项 TUI 修复共 `6 passed in 10.33s`。
- 本轮最终离线回归运行 application runner、session store/journal/types、命令与 TUI 状态、Agent loop 和完整 TUI Pilot 八个受影响文件，结果为 `115 passed in 27.74s`；12 个受影响文件 Ruff 为 `All checks passed!`，格式检查为 `12 files already formatted`，compileall 和 `git diff --check` 退出码为 0。本轮未联网、未调用真实 API，也未运行全量 pytest 或覆盖率。
- 长任务增强按定向 TDD 观察到以下 RED：默认 `TerminationPolicy` 仍在 300 秒停止；动态上下文达到周期轮数仍返回 `max_iterations`；模型失败会清空活动任务；输入“继续”会丢弃检查点语义；`TASK_TERMINATED` 不接受 resumable 字段。最小实现后，默认/显式超时、旧硬上限兼容、滚动周期、检查点恢复和 journal 回放关键节点为 `5 passed`、`2 passed`、`1 passed`；TUI 恢复按钮节点为 `1 passed in 5.84s`。
- `compileall -q src/coding_agent` 已通过。context、store、termination、Agent loop 和 TUI 五个受影响文件首次联合为 `101 passed, 2 failed`，两项失败分别是旧英文 Plan 文案断言和失败任务摘要兼容；修正后第二次为 `102 passed, 1 failed`，剩余问题是取消后直接启动新任务重复摘要，最小修复的三个中断/恢复节点为 `3 passed in 1.22s`。最终模型能力、Provider、上下文、journal/store、终止、runner、Agent loop 和 TUI 共 10 个受影响测试文件为 `158 passed in 23.94s`；受影响 Python 文件 Ruff 为 `All checks passed!`，`compileall` 和 `git diff --check` 退出码为 0。该离线联合回归未调用真实 API；后续真实代表节点见下文，完整全量 pytest 与覆盖率仍未重跑。
- 安全恢复和无进展保护新增两个定向节点，结果为 `2 passed in 1.34s`；格式化后滚动周期、一次恢复、无进展停止和两类检查点恢复共 5 个关键节点为 `5 passed in 1.41s`。Ruff 最终仍为 `All checks passed!`，4 个核心文件 `ruff format --check` 为 `4 files already formatted`。
- 已批准计划恢复的真实 DeepSeek 契约首次执行为 `1 failed in 56.99s`：检查点、累计轮次和执行态均已正确恢复，但模型在状态更新时把计划项 `verification` 从验收标准改写为观察结果，严格结构摘要因此撤销批准，随后 `finish_task` 被计划模式拒绝。新增模型可见契约明确状态更新必须原样复制 `id`、`description` 和 `verification`，观察证据只写入 `finish_task.verification`；两个定向契约断言先得到 `2 failed`，最小实现后为 `2 passed in 1.21s`，Ruff 与格式检查通过。同一生产路径真实 API 复跑最终为 `1 passed in 34.97s`，确认压缩检查点恢复、沿用批准、只读核验、状态推进和正式完成完整贯通；该测试联网并产生少量 API 费用，但未修改正式会话或业务工作区。
- 权限按钮与底栏上下文显示修复的两个 TUI Pilot 首先稳定得到 `2 failed in 17.01s`：三项权限按钮虽然携带中文 label，但固定两行高度被上下边框完全占用，实际 `content_region.height=0`；Token 上下文事件携带 `estimated_tokens=321`，底栏仍只读取旧 `estimated_chars` 并显示 0。权限按钮调整为三行、底栏优先显示 Token 并兼容旧字符统计后，同一节点为 `2 passed in 6.24s`；完整 `tests/integration/test_tui_app.py` 为 `16 passed in 19.42s`，受影响文件 Ruff 和 `compileall` 通过。隔离 Pilot SVG 截图保存在 Codex 可视化临时目录，不进入仓库；本轮未联网、未调用真实 API。

- TUI 单栏重构的纯状态 TDD RED 首先因 `ToolActivityGroup` 与安全摘要接口不存在而在收集阶段失败；实现命令元数据、历史回填、工具分组和 Controller 脱敏摘要后，定向集合为 `10 passed in 1.77s`。
- Textual Pilot TDD RED 首先因 `BottomSurfaceMode` 不存在而在收集阶段失败；完成单栏、Composer、底部 Surface、内联审批和智能滚动后，`tests/integration/test_tui_app.py` 当前为 10 个离线节点，覆盖 Enter/Ctrl+Enter、slash/Help、运行中草稿、工具组、Plan、审批、滚动和 Session 行尺寸。
- 使用隔离 SessionStore 和 Fake Controller 生成宽屏时间线、Help、审批及窄屏四种 SVG 截图并完成视觉检查；截图保存在 Codex 可视化临时目录，不进入仓库。真实 Linux 交互终端 TUI 尚未运行。
- TUI 重构最终离线定向门禁复用既有 WSL Python 3.11 环境：12 个受影响文件 Ruff 为 `All checks passed!`，formatter 为 `12 files already formatted`；纯状态、命令、Controller 事件和 Textual Pilot 合计 `20 passed in 15.72s`，相关 `compileall` 退出码为 0。未运行全量 pytest、覆盖率、真实 API 或正式终端 E2E。
- TUI 第二轮快速迭代先因 Textual 不接受百分比 `margin` 而在样式解析阶段得到 `10 failed, 18 passed`；改用百分比 `offset-x` 后既有 TUI Pilot 为 `10 passed in 14.69s`。新增实现后回归节点验证 `ask_user` 三项建议可点击且含建议选项时自定义回复仍可用 Enter 提交，结果为 `1 passed in 10.84s`；隔离会话的对话排版与选项面板截图节点为 `1 passed in 9.63s`，截图不进入仓库。最终 6 个受影响 Python 文件 Ruff 为 `All checks passed!`、formatter 为 `6 files already formatted`，TUI、broker 和 context 三个定向文件为 `29 passed in 16.87s`，相关 `compileall` 与 `git diff --check` 退出码均为 0；未调用真实 API。
- 计划审批与中断恢复修正的 3 个新增定向节点为 `3 passed in 17.44s`；长计划截图节点为 `1 passed in 9.90s`，确认四个中文审批动作均在同屏可见。随后 TUI、计划审批、会话恢复、Agent 上下文、ApplicationRunner、broker 和 context 七个受影响测试文件联合为 `67 passed in 22.04s`；最终 11 个受影响 Python 文件 Ruff 为 `All checks passed!`、formatter 为 `11 files already formatted`，相关 `compileall` 与 `git diff --check` 退出码均为 0。未运行全量 pytest、真实 API 或正式终端 E2E。
- 本轮两个自动跟随与运行中 `/plan` 定向 Pilot 为 `2 passed in 8.06s`，完整 `tests/integration/test_tui_app.py` 使用既有 WSL Python 3.11 环境为 `13 passed in 17.99s`。三个受影响文件 Ruff 为 `All checks passed!`、formatter 为 `3 files already formatted`，相关 `compileall` 退出码为 0；宿主系统 Python 因未安装可选 Textual 依赖在收集阶段退出，未用于最终结论。
- 经用户授权，本轮直接使用生产 `AgentConfig`、`DeepSeekProvider`、`AgentController`、`ApplicationRunner` 和 `CodingAgentTui` 在隔离临时工作区调用真实 `deepseek-v4-flash`，没有使用 FakeModel。真实 TUI 调试节点为 `1 passed in 40.55s`：模型以中文生成并提交两步计划，Plan 审批 Surface 持续显示中文正文和批准、修改、拒绝、取消四个按钮，持续监测未在底部出现错误的新内容提示。初始高对比状态和真实 Plan 状态的 SVG/PNG 截图保存在 Codex 可视化临时目录，不进入仓库；该调试未执行写文件或 Shell 命令，但已联网并产生少量 API 费用。
- 本轮命令自动滚动、纵向长选项和陈旧鼠标命中三个定向 Pilot 最终为 `3 passed in 13.50s`，完整 `tests/integration/test_tui_app.py` 为 `14 passed in 23.07s`。三个受影响文件 Ruff 为 `All checks passed!`、formatter 为 `3 files already formatted`，相关 `compileall` 退出码为 0。隔离截图节点验证选中第九项时命令面板已滚动到 `/context`，长选项标题和说明分行完整显示，自由输入与拒绝栏同屏可见。
- 经用户授权，本轮再次直接使用生产 `DeepSeekProvider` 和真实 `deepseek-v4-flash`，没有使用 FakeModel；隔离 TUI 节点为 `1 passed in 40.51s`。模型实际调用 `ask_user` 并返回“纯 HTML/CSS/JavaScript”“Vue 3 + Vite”等中文标题和说明，新建议区可滚动、拒绝栏位于视口内，持续监测未出现错误的新内容提示。真实 API SVG/PNG 截图保存在 Codex 可视化临时目录；临时契约测试已删除，调用未读取、修改工作区文件或运行 Shell 工具，但已联网并产生少量 API 费用。
- 本轮从最近真实会话 journal 确认第一次停止原因为 `max_iterations`（20 轮），随后“请继续”任务因 `consecutive_errors` 停止；对应两条 snapshot 摘要分别约 23KB，合计超过 45,000 字符目标预算而被旧策略整体省略。修复后的配置、上下文、权限面板、智能滚动、失效点击和中文思考提示定向回归为 `30 passed in 17.06s`，受影响文件 Ruff 为 `All checks passed!`，当前有效配置打印确认 `max_iterations=60`。
- 经用户授权，使用最终代码和真实 `deepseek-v4-flash` 在隔离临时工作区运行“已批准计划 + 超大历史摘要 + 请继续”契约节点，没有使用 FakeModel。第一次最终版本运行结果为 `1 passed in 37.12s`：首轮事件标记 `resumed_approved_plan=true`，模型上下文包含原始中文需求与压缩恢复摘要，直接沿用已批准计划完成只读核验，没有再次弹出 Plan 审批；此前同节点英文内部标题版本也曾为 `1 passed in 61.10s`。两次均联网并产生少量 API 费用，未修改正式会话或业务工作区。

- Task 15 成功闭环 RED：单节点真实执行完成 Agent 修复，但因 TUI reducer 未保存 API usage 得到 `1 failed`；最小修复后同一节点为 `1 passed in 1.58s`。该场景同时发现非零 `run_command` 被界面误标成功，ToolResult 进入事件后可按退出码准确显示。
- Task 15 持久化歧义 RED：单节点因 `TerminationReason.PERSISTENCE_AMBIGUOUS` 不存在得到 `1 failed`；增加独立终止和立即停止后为 `1 passed in 1.42s`。引入全事实 recorder 后，故障注入一度提前命中 `submit_plan` 的普通结果并正确报告 `persistence_error`；将注入收窄到 `write-1` 后再次通过。
- Task 15 状态命令 RED：`/plan` 与 `/context` 均被识别为未知命令并得到 `1 failed`；增加共享、无控件依赖的展示函数后为 `1 passed in 1.27s`。
- Task 15 流中断恢复与多会话隔离首次运行即为 `2 passed in 1.33s`；新增测试文件当前联合结果为 `5 passed in 2.38s`，后续增加全事实 journal 断言的成功节点为 `1 passed in 1.77s`。
- Task 15 需求矩阵 RED：REQ-020 至 REQ-030 提升为必须后，单节点因 11 项缺少自动映射得到 `1 failed`；补齐现存组件、正常及失败测试引用后，完整矩阵为 `2 passed in 2.14s`。
- Task 15 DeepSeek 续块 TDD RED：真实工具调用暴露续块 `type=None` 后，新增单元节点稳定得到 `1 failed` 和 `invalid_response`；只允许已开始调用的空续块元数据后同一节点为 `1 passed in 0.64s`，Provider/assembler/流式类型联合为 `43 passed in 1.25s`，Task 15 相关联合回归为 `50 passed in 4.72s`。
- Task 15 系统约束 TDD RED：新增配置式系统提示节点先因 `CODING_AGENT_SYSTEM_PROMPT` 不存在在收集阶段失败；实现不修改会话状态的注入后，ConversationManager 文件为 `12 passed in 0.61s`，系统约束、Provider 与 CLI 联合为 `38 passed in 2.24s`。
- Task 15 plain 流输出 TDD RED：默认 `print` 把 `I`、`'ll`、` continue.` 输出为三行；同一响应连续写出并在模型事件边界补换行后，完整 CLI 集成文件为 `11 passed in 1.52s`。
- Task 15 提交前受影响回归使用 WSL Python 3.11，运行 context、DeepSeek Provider、plain CLI、迭代二工作台和需求矩阵五个文件，退出码为 0，结果为 `46 passed in 4.79s`。宿主 PowerShell 直接调用 `uv` 因命令不存在而未启动测试，随后按项目 Linux-first 环境使用既有 `.venv` 完成复核，未安装或升级依赖。
- 获批默认全量离线 pytest 使用 WSL Python 3.11.16，退出码 0，结果为 `398 passed, 12 deselected in 45.19s`；全量覆盖率退出码 0，结果为 `398 passed, 12 deselected in 48.25s`，总覆盖率 88%。12 项 deselected 均为显式 contract。
- 全仓静态门禁最终结果：Ruff formatter 机械处理两处换行后，`ruff format --check .` 为 `115 files already formatted`，`ruff check .` 为 `All checks passed!`，`compileall -q src tests` 和 `git diff --check` 退出码均为 0；差异检查仅有本机 LF 转 CRLF 提示。
- 获批真实 DeepSeek 首轮 12 节点为 `3 passed, 9 failed in 126.94s`，共同根因是合法续块 `type=None` 被误拒；TDD 修复后复跑为 `8 passed, 4 failed in 112.21s`，8 个文本、thinking/reasoning 回放、简单/嵌套工具和工具结果回传协议节点全部通过。4 个旧 E2E 当时仍使用 legacy Controller。
- E2E 迁移到实际 `PermissionGate + ApplicationRunner + InteractionBroker + SessionStore` 后，受控诊断证明首轮三个并行工具调用完整返回 `finish_reason=tool_calls` 和有效 usage；旧 E2E 的规划态拒绝读取与迭代二 Plan 模式矛盾，已改用实际产品路径。后续成功闭环在第 4 轮、plain CLI 两次分别在生成 `update_plan` 参数时收到无 finish/usage 的不完整流，当时均以 `model_failure/invalid_response` 停止且未执行半成品；其余两个迁移后 E2E 没有在最终接线后单独复跑。plain CLI 日志未出现真实 Key。
- 不完整流恢复快速迭代 RED：assembler、Controller、TUI 和 plain 的 6 个最小节点得到 `6 failed`，分别证明缺 finish 仍归为不可重试、Controller 只请求一次、TUI 未清除草稿且 plain 暴露内部事件名。最小实现把缺 finish 分类为 `incomplete_stream`，同一模型轮次最多请求两次，首个草稿不持久化且部分工具零执行，第二次仍不完整即停止；同一 6 节点为 `6 passed in 0.42s`，四个受影响文件联合为 `47 passed in 0.93s`。该恢复尚未复跑真实 API。
- 不完整流恢复最终离线复核：Windows Python 运行四个受影响文件和需求矩阵为 `49 passed in 1.41s`，该解释器没有 Ruff 模块且未安装依赖；复用 WSL Python 3.11 `.venv` 后 formatter 机械处理 3 个文件，受影响 9 文件格式检查和 Ruff 均通过，同一测试集合为 `49 passed in 4.54s`，`compileall -q src tests` 退出码为 0。
- 本地 commit 前再次使用既有 WSL Python 3.11 环境复核：`ruff format --check .` 为 `115 files already formatted`，`ruff check .` 为 `All checks passed!`，assembler、Controller、plain CLI、TUI reducer 和需求矩阵五个测试文件为 `49 passed in 4.35s`，`compileall -q src tests` 退出码为 0；该复核不联网、未调用真实 API，也未安装或升级依赖。
- 不完整流恢复真实代表复跑经用户单独授权，只执行成功闭环节点，结果为 `1 failed in 52.84s`。前两轮共 3 个 `read_file` 调用完整返回 finish/usage 并成功执行；第三轮先产生普通文本，再开始 `update_plan` 参数并在描述字段中途停止，随后直接得到 `invalid_response`，没有 `MODEL_RETRY`。这证明本次错误发生在 DeepSeek SDK chunk 转项目事件的解析边界，早于 assembler 的“流结束但缺 finish”分类；当前单次重试没有覆盖该形态。现场保存在已忽略的 `tests/.demo_runs/20260830T143710Z-success-49eba467`，没有再次调用其他真实节点。
- P0 原始协议探针连续执行 3 次真实 `update_plan` 流，均为 HTTP 200、完整 `finish_reason=tool_calls`、usage 和 `[DONE]`，合计 312 个原始帧且生产解析器零错误；它确认续块省略已在首块给出的工具元数据属于正常协议形态。
- P0 完整生产路径原始探针首次在第 3 次模型请求的第 23 帧复现 `invalid_response`；该帧是工具 JSON 参数中语义有效的单个空格，之后连接结束且没有 finish/usage/`[DONE]`。离线回放证明旧 `ModelStreamEvent` 因 `value.strip()` 拒绝该帧；修复后同一 23 帧全部可解析，并由 assembler 正确分类为 `incomplete_stream`，从而进入既有安全重试边界。
- P0 空白增量 TDD RED 为 `4 failed, 32 passed in 1.10s`；仅把三类 delta 改为“拒绝 `""`、保留空白”后，同一集合为 `36 passed in 0.17s`。首轮真实修复复跑连续完成 9 次模型调用，零 parser/model failure，但暴露模型反复违反严格计划状态迁移并以 `consecutive_errors` 结束。
- P0 计划契约 TDD RED 为 `2 failed`，分别证明系统提示和工具 Schema 缺少状态迁移说明；补充模型可见契约后为 `2 passed in 0.13s`。streaming、Provider、context、plan、Controller、plain CLI 和 TUI reducer 的定向联合回归为 `168 passed in 2.16s`。
- 提交前独立审查确认空白 delta 边界正确，但指出模型契约遗漏公开的 blocked 恢复和 completed 重开分支，并建议让 reasoning 空白经过 Provider 适配层。新增三项断言先得到 `2 failed, 1 passed in 1.36s`，补充与 `PlanManager` 一致的说明并扩展 Provider 回归后为 `3 passed in 0.21s`；没有修改状态机、重试或工具执行边界。
- 两项修复后的真实生产 Agent 探针成功完成 13 次连续模型调用、16 次工具调用和 4 次计划更新，最终 `stop_reason=success`；13 个原始响应均含 `finish_reason=tool_calls`、usage 和 `[DONE]`，零 EOF、transport error、model failure 或 retry。隔离演示项目最终使用 `python3 -m pytest scenario_tests.py -q` 得到 `3 passed in 0.15s`，只修改预期的 `src/demo_app.py`。现场保存在已忽略的 `tests/.demo_runs/20260831T031537Z-raw-agent-probe-43614100`。
- 正式 CLI 真实 E2E 使用 `python -m pytest -m contract tests/contract/test_live_agent_e2e.py::test_live_cli_entry_completes_and_does_not_leak_api_key -q -s`，退出码 0，结果为 `1 passed in 43.58s`；测试实际启动 `python -m coding_agent.cli`，完成只读计划、审批和 `finish_task`，没有 `Task stopped`、内部终止事件或 API Key 泄漏，受保护文件未改变。第一次遗漏 `-m contract` 的命令只得到 `1 deselected in 1.17s`，没有发起 API 请求。
- P0 收口复用既有 WSL Python 3.11 环境：审查修正后的 7 个受影响源码/测试文件 `ruff check` 为 `All checks passed!`，`ruff format --check` 为 `7 files already formatted`；streaming、Provider、context、plan、Controller、plain CLI 和 TUI reducer 的最新定向回归退出码为 0，结果为 `168 passed in 6.55s`。首次在受限沙箱中创建 WSL 实例因 `E_ACCESSDENIED` 未启动检查；一次中间格式检查仅要求机械格式化两条测试断言且未启动 pytest，随后用相同离线门禁完成。全程未联网、未调用 API、未安装依赖。
- 独立审查复核判定可合并，未发现 Critical 或 Important 问题；审查者独立运行四个相关单元文件为 `83 passed in 1.32s`，`git diff --check HEAD --` 退出码为 0。最终 `compileall`、差异检查和强凭据模式扫描均以退出码 0 完成；`.env`、原始探针、真实运行现场和 `.coverage` 继续被 `.gitignore` 覆盖且未跟踪，工作区只有 9 个预期修改文件。
- 提交前凭据/产物审计：`.env`、`tests/.demo_runs/`、`.coverage` 和 pytest/Ruff 缓存均被 `.gitignore` 覆盖且未跟踪；实际 `DEEPSEEK_API_KEY` 已加载但与全部已跟踪及未忽略文件的匹配数为 0。强模式扫描仅命中普通英文中的 `sk-` 假阳性，没有私钥、Bearer Token 或真实 Key；未跟踪文件只有 Task 15 预期的 recorder、presentation 和离线集成测试。

- TDD RED：`python -m pytest tests/unit/test_types.py -q` 首次退出码为 1，因 `ModuleNotFoundError: coding_agent` 在收集阶段失败，符合包尚未实现的预期；
- TDD GREEN：同一命令最终退出码为 0，结果为 `22 passed in 0.08s`；
- `python -m compileall -q src\coding_agent` 退出码为 0；
- `git diff --check` 退出码为 0，仅提示 `.gitignore` 在本机 Git 配置下未来可能从 LF 转换为 CRLF；
- 凭据模式扫描未发现真实凭据，只命中 `README.md` 中原有的 `your-api-key` 示例假值；
- 经用户授权，在 WSL 普通用户目录安装 uv 0.12.6 和 uv 管理的 Python 3.11.16，并在仓库已忽略的 `.venv` 中成功构建 editable 项目及安装开发依赖；
- WSL `.venv/bin/python -m pytest tests/unit/test_types.py -q` 多次复核退出码均为 0，最近一次结果为 `22 passed in 0.50s`；
- WSL `.venv/bin/ruff check src/coding_agent/models/types.py src/coding_agent/tools/base.py src/coding_agent/session.py tests/unit/test_types.py` 退出码为 0，结果为 `All checks passed!`；
- WSL `.venv/bin/python -m compileall -q src/coding_agent` 及 editable-install 导入冒烟检查退出码均为 0；
- Ubuntu 20.04 的 Deadsnakes PPA 当前没有 Python 3.11 候选，尝试后已撤销该 PPA；系统原有 GitLab APT 源存在过期签名警告，未修改该无关软件源。
- Task 2 TDD RED：FakeModel、Registry 和 Controller 测试首次因对应模块不存在而在收集阶段失败；实现后 `18 passed in 0.74s`；
- Task 3 文件工具 TDD RED：路径与文件工具测试首次因模块不存在而在收集阶段失败；实现后 `14 passed in 0.66s`；
- Task 3 Bash TDD RED：Shell 测试首次因模块不存在而在收集阶段失败；实现后 `11 passed in 1.23s`；
- 本阶段联合测试：`.venv/bin/python -m pytest tests/unit/test_fake_provider.py tests/unit/test_tool_registry.py tests/unit/test_tool_policy.py tests/unit/test_file_tools.py tests/unit/test_shell_tool.py tests/integration/test_agent_loop.py -q` 退出码为 0，结果为 `44 passed in 1.90s`；
- 最终针对性测试：`.venv/bin/python -m pytest tests/unit/test_types.py tests/unit/test_fake_provider.py tests/unit/test_tool_registry.py tests/unit/test_tool_policy.py tests/unit/test_file_tools.py tests/unit/test_shell_tool.py tests/integration/test_agent_loop.py -q` 退出码为 0，结果为 `67 passed in 2.08s`；
- 最终 Ruff：`.venv/bin/ruff check src/coding_agent tests/unit tests/integration/test_agent_loop.py` 退出码为 0，结果为 `All checks passed!`；
- `.venv/bin/python -m compileall -q src/coding_agent` 退出码为 0；
- `git diff --check` 退出码为 0，仅有本机 Git 的 LF 转 CRLF 提示；
- 疑似真实 Key 模式扫描无命中；排除 `.git` 和已忽略 `.venv` 后，未发现 `.env`、`.pyc`、egg-info 或构建目录等意外产物；
- Task 4 TDD RED：配置和 Provider 测试首次因 `coding_agent.config` 与 `ModelProviderError` 尚不存在而收集失败；SDK 风格连接错误和斜杠 Base URL 的单项测试也分别先观察到预期失败；
- Task 4 中间 GREEN：`.venv/bin/python -m pytest tests/unit/test_config.py tests/unit/test_deepseek_provider.py -q` 退出码为 0，首次联合结果为 `18 passed in 0.71s`，加入连接错误分支后为 `19 passed in 0.52s`，配置文件单独复核为 `10 passed in 0.37s`；
- 默认契约隔离：`.venv/bin/python -m pytest tests/unit/test_config.py tests/contract/test_deepseek_api.py -q` 退出码为 0，结果为 `10 passed, 2 deselected in 0.43s`；显式清除 Key 后用 `-m contract` 选择契约测试，退出码为 0，结果为 `2 skipped in 0.27s`，未联网；
- 经用户授权执行 `~/.local/bin/uv pip install --python .venv/bin/python --editable=.[dev] --reinstall-package openai --link-mode copy`，退出码为 0，安装 `openai==3.5.0`；假 Key 的 SDK 导入与 Provider 构造冒烟检查退出码为 0，输出为 `3.5.0 DeepSeekProvider deepseek-v4-flash`；
- OpenAI 3.5.0 的 Chat Completions 方法签名检查退出码为 0，确认 `model`、`messages`、`tools`、`stream` 和 `extra_body` 参数存在，全程未调用 API。
- Task 4 最终针对性测试：`.venv/bin/python -m pytest tests/unit/test_config.py tests/unit/test_deepseek_provider.py -q` 退出码为 0，结果为 `20 passed in 0.50s`；
- Task 4 最终 Ruff：`.venv/bin/ruff check src/coding_agent/config.py src/coding_agent/models/base.py src/coding_agent/models/deepseek.py tests/unit/test_config.py tests/unit/test_deepseek_provider.py tests/contract/test_deepseek_api.py` 退出码为 0，结果为 `All checks passed!`；
- `.venv/bin/python -m compileall -q src/coding_agent tests/unit/test_config.py tests/unit/test_deepseek_provider.py tests/contract/test_deepseek_api.py` 退出码为 0；`git diff --check` 退出码为 0，仅有本机 Git 的 LF 转 CRLF 提示；
- WSL `.venv` 依赖一致性检查退出码为 0，结果为 `Checked 23 packages` 和 `All installed packages are compatible`；
- 强凭据模式扫描无命中；用户后续创建的本地 `.env` 已由 `.gitignore:81` 忽略，Git 状态不包含该文件；缓存与构建产物扫描只发现被 `.gitignore` 覆盖的 `__pycache__`、`.pyc` 和 `src/coding_agent.egg-info`，Git 状态未包含这些生成物；
- README 安装路径自回归发现 uv 管理的 `.venv` 没有 pip，已将未验证的 `python -m pip` 示例改为本阶段实际验证的 `uv venv` 与 `uv pip install --python .venv/bin/python --editable=.[dev]`；
- `git status --short --branch --untracked-files=all` 只显示 Task 4 的预期源码、测试和文档修改，分支为 `main...origin/main [ahead 4]`。
- 经用户单独授权，使用 WSL `uv run --no-sync --env-file .env --python .venv/bin/python` 完成脱敏配置预检，确认 Key 已加载、Base URL 为 `https://api.deepseek.com`、模型为 `deepseek-v4-flash`；
- 真实 DeepSeek 契约测试：`python -m pytest tests/contract/test_deepseek_api.py -q -m contract` 退出码为 0，结果为 `2 passed in 26.95s`，验证了普通文本响应与单次结构化工具调用；提交前再次复核配置及 Provider 单元测试，退出码为 0，结果为 `20 passed in 0.50s`，受影响文件 Ruff 结果为 `All checks passed!`，compileall 和 `git diff --check` 均以退出码 0 完成。
- Task 5 状态机 TDD RED：`tests/unit/test_plan_manager.py` 首次因 `coding_agent.agent.state` 不存在而收集失败；最小状态机实现后为 `8 passed in 0.42s`。
- Task 5 PlanManager TDD RED：同一测试文件因 `coding_agent.planning` 不存在而收集失败；实现原子计划更新后为 `20 passed in 0.63s`。最终复核发现 blocked 项可被删除的完成绕过风险，新增回归先得到 `1 failed, 20 passed`，修复后为 `21 passed in 0.67s`。
- Task 5 嵌套 Schema TDD RED：Registry 测试先得到 `1 failed, 19 passed`，证明对象数组尚不受支持；递归校验实现后发现测试夹具错误并查明根因，修正夹具后为 `20 passed in 0.66s`。
- Task 5 控制工具 TDD RED：`tests/unit/test_termination.py` 首次因 `coding_agent.tools.control` 不存在而收集失败；实现 `update_plan` 和只表达意图的 `finish_task` 后为 `4 passed in 0.57s`。
- Task 5 终止策略 TDD RED：同一测试文件因 `coding_agent.agent.termination` 不存在而收集失败；首轮实现后为 `26 passed in 0.75s`。最终补充修改后旧证据失效测试先得到 `3 failed, 26 passed`，修复后为 `29 passed in 0.61s`。
- Task 5 Controller TDD RED：6 个新定向节点均因旧 Controller 不接受 TerminationPolicy 而失败；实现接入后 Windows Python 3.11 诊断为 `6 passed in 0.24s`，并修复旧 `MODEL_ERROR` 枚举名兼容问题。
- Task 5 最终 WSL 单元测试：`.venv/bin/python -m pytest tests/unit/test_plan_manager.py tests/unit/test_termination.py tests/unit/test_tool_registry.py -q` 退出码为 0，结果为 `70 passed in 1.26s`。
- Task 5 最终 WSL Controller 定向测试分三组运行，每组结果分别为 `3 passed in 0.53s`、`3 passed in 0.54s` 和 `3 passed in 0.53s`，共覆盖 9 个明确节点；未运行整个集成测试文件。
- Task 5 最终 WSL Ruff 分三组检查受影响源码、单元测试和 Controller 集成测试文件，三组退出码均为 0，结果均为 `All checks passed!`。
- Task 5 最终 WSL compileall：`.venv/bin/python -m compileall -q src/coding_agent tests/unit/test_plan_manager.py tests/unit/test_termination.py tests/integration/test_agent_loop.py` 退出码为 0，无错误输出。
- Task 5 `git diff --check` 退出码为 0，仅有本机 Git 的 LF 转 CRLF 提示；强 Key 模式对已跟踪文件无命中。本地 `.env` 存在但由 `.gitignore` 忽略且未读取，`__pycache__`、`.pyc` 和 egg-info 为已忽略生成物，Git 状态没有意外生成文件。
- 经用户授权扩展并运行 Task 5 真实 DeepSeek 契约测试：新增工具结果第二轮回传、`update_plan` 嵌套参数和 `finish_task` 完整参数三个场景；WSL Python 3.11.16 结果为 `5 passed in 32.60s`，Windows Python 3.11.9 交叉验证结果为 `5 passed in 22.60s`，两次退出码均为 0。首次 WSL 尝试因旧代理环境无法完成 TLS 握手而中断，用户切换代理后连通性探测和测试均恢复；测试及日志未输出 API Key。
- Task 6 TaskSummary TDD RED：类型测试首次因 `TaskSummary` 不存在而收集失败；实现严格类型和活动任务边界后，类型、计划和终止联合结果为 `78 passed in 1.10s`。
- Task 6 ConversationManager TDD RED：新测试首次因 `coding_agent.context` 不存在而收集失败；实现优先级、交互组、截断和耗尽统计后，Context/类型联合结果为 `39 passed in 0.74s`，Ruff 通过。
- Task 6 事件 TDD RED：新测试首次因 `coding_agent.observability` 不存在而收集失败；实现事件和 sink 后为 `10 passed in 0.52s`。Ruff 首次指出 `UP017`，确认根因为 UTC 常量写法并改用 `datetime.UTC`，随后 `10 passed in 0.46s` 且 Ruff 通过。
- Task 6 Provider 重试事件 TDD RED：新增两个节点先得到 `2 failed, 9 passed`，原因为构造函数尚不接受 `event_sink`；实现后 Provider/配置联合结果为 `21 passed in 0.61s`，Ruff 通过。
- Task 6 Controller TDD RED：四个新节点先得到三个明确失败，第四个因未捕获 KeyboardInterrupt 中断，分别证明缺少上下文依赖、摘要、事件和取消映射；实现后为 `4 passed in 0.68s`。当前受影响 Controller、上下文、事件、终止、Provider 和类型回归为 `102 passed in 1.66s`，Ruff 通过。
- Task 6 CLI TDD RED：`tests/integration/test_cli_session.py` 首次因 `coding_agent.cli` 不存在而收集失败；实现后为 `5 passed in 0.82s`，`python -m coding_agent.cli --help` 退出码为 0 且无需 API Key，CLI Ruff 通过。
- Task 6 事件字段增强 RED：Controller 事件测试先因缺少 `duration_ms` 失败；补齐模型耗时、工具 metadata 和结构化错误后，事件及模型失败摘要两个节点为 `2 passed in 0.62s`，Ruff 通过。
- Task 6 最终 WSL 针对性测试：`.venv/bin/python -m pytest -q tests/unit/test_types.py tests/unit/test_context_manager.py tests/unit/test_events.py tests/unit/test_deepseek_provider.py tests/unit/test_plan_manager.py tests/unit/test_termination.py tests/unit/test_tool_registry.py tests/integration/test_cli_session.py` 加 7 个明确 Controller 节点，最终复跑退出码为 0，结果为 `142 passed in 1.93s`。
- Task 6 最终 Ruff 对受影响源码、单元测试、Controller 和 CLI 集成测试退出码为 0，结果为 `All checks passed!`；compileall 退出码为 0且无错误输出；`git diff --check` 退出码为 0，只有本机 Git 的 LF 转 CRLF 提示。
- Task 6 提交前审计：强凭据模式扫描无命中；本地 `.env` 仍由 `.gitignore:81` 忽略且未读取；`.pytest_cache`、`.ruff_cache`、`__pycache__`、`.pyc` 和 egg-info 均为已忽略生成物；Git 状态只包含 Task 6 预期源码、测试、设计/计划和文档文件。
- Task 7 演示项目 TDD RED：`tests/unit/test_demo_projects.py` 首次在收集阶段因 `tests.support` 不存在而失败；实现黄金基线和复制辅助函数后，最终为 `4 passed in 9.88s`。测试确认项目目录只有经用户批准的 `happy_path`、黄金基线初始为 `3 failed`、副本可修改而不影响基线、已有目标不会被覆盖。
- 经用户授权使用 `deepseek-v4-flash` 和真实 API 依次运行成功闭环、失败恢复、连续双任务、CLI 入口及日志泄漏四个节点，结果均为 `1 passed`，耗时分别为 86.80 秒、59.18 秒、38.68 秒和 121.14 秒。运行副本与 Controller/CLI 证据分别保留在五个已忽略的 `tests/.demo_runs/` 目录中。
- 失败恢复首次尝试在 80.44 秒后因断言未观察到非零退出码而失败：模型运行了带尾部 `echo` 的复合命令，Shell 最终退出码被覆盖为 0，但输出明确包含三个失败。固定任务提示随后要求命令严格等于 `python -m pytest scenario_tests.py -q`，复跑真实观察到退出码 1 和 0 并正式成功；首次现场保留用于诊断。
- 完整集成目录：`.venv/bin/python -m pytest -q tests/integration` 退出码为 0，结果为 `18 passed in 0.95s`。
- 全量离线覆盖率：`.venv/bin/python -m pytest -q --cov=src/coding_agent --cov-report=term-missing` 首轮因黄金基线中的 compileall 缓存影响目录精确断言得到 `1 failed, 190 passed, 9 deselected`；清理两个可再生成缓存并让目录测试忽略缓存后，复跑退出码为 0，结果为 `191 passed, 9 deselected in 13.76s`，总覆盖率 90%。
- Task 7 最终静态验证：`.venv/bin/ruff check src/coding_agent tests` 退出码为 0，结果为 `All checks passed!`；对源码、演示辅助函数、单元和真实 E2E 测试运行 compileall，退出码为 0且无错误输出；`git diff --check` 退出码为 0，仅有本机 LF 转 CRLF 提示。
- Task 7 凭据与产物审计：边界感知的 Key/Bearer 模式扫描无命中；通过本地 `.env` 只把实际 `DEEPSEEK_API_KEY` 与全部未忽略仓库文件进行字节比较，结果为 `ACTUAL_KEY_MATCH_COUNT=0`，未输出 Key；`.env` 和 `tests/.demo_runs/` 均由 `.gitignore` 覆盖且没有被跟踪。黄金演示基线不含缓存；其他 `__pycache__`、`.pytest_cache`、`.ruff_cache`、`.pyc` 和 egg-info 均为已忽略的测试、编译或 editable-install 产物。
- `.env` 自动加载快速 TDD：核心测试先因缺少 `load_project_environment` 得到 `1 failed`，实现认可字段过滤和环境优先级后为 `1 passed`；CLI 测试随后以配置错误退出码 2 证明入口尚未接线，接入后核心与 CLI 两个节点为 `2 passed`；引号兼容测试先观察到原始引号残留，最小规范化后配置及 CLI 联合结果为 `18 passed in 0.99s`。
- `.env` 自动加载最终快速验证：从 WSL `/tmp` 目录直接运行仓库 `.venv` 中的 `python -m coding_agent.cli`，未传 workspace、未使用 `uv --env-file`，CLI 成功初始化并在 EOF 后以退出码 0 结束，全程未调用 API；配置与 CLI 联合复跑为 `18 passed in 1.10s`，受影响文件 Ruff 结果为 `All checks passed!`。
- Task 7 FakeModel 恢复测试首次因登录 Bash 中无法解析裸 `python` 得到 `model_failure`；确认是夹具未使用当前虚拟环境后改为 `sys.executable` 绝对路径，GREEN 为 `1 passed in 13.75s`，任务摘要真实记录验证退出码 1 和 0；
- 需求追踪矩阵先以空映射得到 `1 failed, 1 passed`，补齐全部 19 项必须需求的组件、正常路径和失败或边界路径引用后为 `2 passed in 1.19s`；
- 复合 Shell 保护 TDD RED 为 `2 failed, 1 passed`，证明顺序命令和管道失败均被尾部状态覆盖；外层登录环境与内层严格 Bash 实现后，显式退出码、顺序失败、管道失败和 `||` 恢复为 `4 passed in 0.67s`；
- 当前受影响联合测试 `.venv/bin/python -m pytest -q tests/unit/test_shell_tool.py tests/integration/test_failure_recovery.py tests/integration/test_requirement_matrix.py` 退出码为 0，结果为 `18 passed in 16.60s`。
- Task 8 格式门禁首次报告 26 个历史文件不符合 formatter；确认不是本轮语义缺陷后执行全仓机械格式化，复跑 `.venv/bin/ruff format --check .` 退出码为 0，结果为 `69 files already formatted`；`.venv/bin/ruff check .` 退出码为 0，结果为 `All checks passed!`；
- Task 8 默认离线全量测试 `.venv/bin/python -m pytest` 使用 Python 3.11.16，退出码为 0，结果为 `200 passed, 9 deselected in 27.12s`；9 项 deselected 均为默认排除的真实 API/端到端 contract；
- Task 8 全量离线覆盖率 `.venv/bin/python -m pytest --cov=src/coding_agent --cov-report=term-missing` 退出码为 0，结果为 `200 passed, 9 deselected in 21.71s`，总覆盖率 91%；
- `.venv/bin/python -m compileall -q src tests` 和 `git diff --check` 退出码均为 0；后者仅输出本机 Git 的 LF 转 CRLF 提示；
- Task 8 审计：强 `sk-`/Bearer 凭据模式对仓库文件无命中；本地 `.env` 存在、含非空 Key 且由 `.gitignore` 覆盖，实际 Key 与全部已跟踪及未忽略文件的匹配数为 0；`.venv`、`tests/.demo_runs/`、`.coverage`、`.pytest_cache` 和 `.ruff_cache` 均被忽略，未忽略缓存或构建产物为 0，未跟踪文件只有本阶段两个预期集成测试。
- 2026 年 8 月 29 日文档同步提交前复核：WSL 针对性运行 `tests/unit/test_shell_tool.py`、`tests/integration/test_failure_recovery.py` 和 `tests/integration/test_requirement_matrix.py`，退出码为 0，结果为 `18 passed in 17.74s`；`ruff format --check .` 结果为 `69 files already formatted`，`ruff check .` 结果为 `All checks passed!`；`git diff --check` 退出码为 0，仅有本机 LF 转 CRLF 提示。`.env` 仍被忽略且未被跟踪，实际 Key 与全部已跟踪及未忽略文件的匹配数为 0，未跟踪文件仍只有两个预期集成测试。
- Task 9 TDD RED：`python -m pytest tests/unit/test_types.py tests/unit/test_streaming_types.py tests/unit/test_iteration2_types.py -q` 首次退出码为 1，因 `coding_agent.cancellation` 和 `coding_agent.interaction` 尚不存在产生 2 个收集错误；单独运行 `tests/unit/test_types.py` 得到 `5 failed, 28 passed`，失败均为 `Message` 不接受 `reasoning_content`，符合预期。
- Task 9 会话生命周期字段补充 RED：只运行新增标题/归档节点得到 `1 failed, 2 passed`，失败原因为 `SessionMetadata.new()` 尚不接受 `title`；最小实现后同一命令为 `3 passed in 0.08s`。
- Task 9 最终针对性测试：`python -m pytest tests/unit/test_types.py tests/unit/test_streaming_types.py tests/unit/test_iteration2_types.py -q` 使用 Windows Python 3.11，退出码为 0，结果为 `65 passed in 0.24s`。
- Task 9 Ruff：Windows `python -m ruff check ...` 因该解释器未安装 Ruff 退出码为 1，未安装或升级依赖；改用仓库现有 WSL `.venv/bin/ruff check` 对同一受影响文件集合检查，退出码为 0，结果为 `All checks passed!`；同一文件集合的 `.venv/bin/ruff format --check` 退出码为 0，结果为 `8 files already formatted`。
- Task 10 assembler TDD RED：`python -m pytest tests/unit/test_stream_assembler.py -q` 首次因 `ModelStreamAssembler` 不存在在收集阶段失败；实现严格聚合后同一文件为 `11 passed in 0.08s`。
- Task 10 Provider TDD RED：Fake/DeepSeek 两个单元测试文件首次为 `12 failed, 9 passed in 1.13s`，失败分别证明 Fake 尚不接受事件序列、Provider 尚无 stream 协议、DeepSeek 仍使用非流式响应且不能配置 thinking；最小实现后为 `21 passed in 0.14s`。
- Task 10 Controller/上下文 TDD RED：reasoning 原子预算及四个流式 Controller 节点首次为 `4 failed, 1 passed in 1.08s`，明确暴露 reasoning 未计入预算、缺少 stream 事件、Controller 未消费流和取消被误判为模型失败；实现后相同边界均通过。
- Task 10 Windows 最终针对性单元测试：`python -m pytest tests/unit/test_stream_assembler.py tests/unit/test_deepseek_provider.py tests/unit/test_fake_provider.py tests/unit/test_context_manager.py -q` 退出码为 0，结果为 `43 passed in 0.20s`；7 个明确的 Controller 流式文本、多工具、失败、取消及兼容回归节点退出码为 0，结果为 `7 passed in 0.28s`。
- Task 10 WSL Python 3.11 最终复核：相同四个单元测试文件退出码为 0，结果为 `43 passed in 1.70s`；7 个明确集成节点退出码为 0，结果为 `7 passed in 1.17s`，没有运行完整集成文件或目录。
- Task 10 Ruff：Windows 解释器仍未安装 Ruff，按约束未安装或升级依赖；仓库现有 WSL `.venv/bin/ruff check` 对 16 个受影响源码与测试文件检查通过，结果为 `All checks passed!`。格式检查首次只报告 2 个本任务文件需要机械格式化，执行现有 Ruff formatter 后复核为 `16 files already formatted`。
- Task 10 contract 仅收集检查：`python -m pytest tests/contract/test_deepseek_api.py tests/contract/test_live_agent_e2e.py -m contract --collect-only -q` 退出码为 0，结果为 `12 tests collected in 0.15s`；没有执行测试、读取 Key、联网或产生费用。
- Task 10 差异检查：`git diff --check` 退出码为 0，只输出本机 Git 的 LF 转 CRLF 提示；真实 DeepSeek 流式、thinking、工具调用和真实 Agent E2E 均未运行。
- 2026 年 9 月 2 日 thinking 默认开启 TDD：配置测试首次为 `12 failed, 16 passed in 2.74s`，失败明确证明 `AgentConfig` 尚无 thinking 字段、环境变量被忽略且非法值未拒绝；最小加入默认开启、八种布尔别名和严格校验后，同一文件为 `28 passed in 0.77s`。Provider 边界测试随后首次为 `2 failed, 1 passed in 2.29s`，证明默认构造和 `from_config()` 的开启配置仍发送 `disabled`；接线后配置与 Provider 定向集合为 `32 passed in 1.06s`。
- thinking 默认开启最终本地回归：格式化后的配置、Provider、消息类型、上下文管理、流式 assembler、Agent 循环、TUI reducer，以及 CLI/TUI 隐藏原始 reasoning、只显示中文分析状态的联合集合为 `145 passed in 7.60s`；受影响文件 Ruff 规则为 `All checks passed!`，格式检查为 `4 files already formatted`，compileall 退出码为 0。本轮未调用真实 DeepSeek API，默认开启后的真实 reasoning 契约仍需单独授权复跑。
- Task 11 路径 TDD RED：`python -m pytest tests/unit/test_persistence_paths.py -q` 首次在收集阶段因 `coding_agent.persistence.paths` 不存在而失败；实现 XDG、显式根和稳定项目摘要后为 `10 passed in 0.17s`。
- Task 11 journal TDD RED：`python -m pytest tests/unit/test_session_journal.py -q` 首次在收集阶段因 `coding_agent.persistence.journal` 不存在而失败；实现严格事件、连续序号、半条尾记录与 fsync 后为 `9 passed in 0.33s`。
- Task 11 store TDD RED：持久化仓库测试先于实现编写；首轮最小实现运行时 9 项在 Windows 均因完整项目摘要、session UUID 和长临时文件名组合超过常见 MAX_PATH 而失败，实测临时路径长度为 273。保留完整项目摘要，只把临时文件名缩短为随机 12 位后为 `9 passed in 0.94s`。
- Task 11 CLI/恢复 TDD RED：`python -m pytest tests/integration/test_session_recovery.py -q` 首次结果为 `6 failed, 1 passed in 1.58s`，明确证明 `InteractiveSession` 尚未接受 SessionStore 且 parser 不识别三个会话参数；接入生命周期和恢复入口后原 7 项为 `7 passed in 0.92s`，随后补充跨项目集成节点并单独得到 `1 passed in 0.26s`。
- Task 11 Windows 最终单元测试：`python -m pytest tests/unit/test_persistence_paths.py tests/unit/test_session_journal.py tests/unit/test_session_store.py -q` 退出码为 0，最终结果为 `29 passed in 1.18s`；8 个明确恢复节点退出码为 0，最终结果为 `8 passed in 1.03s`；现有 `tests/integration/test_cli_session.py` 定向文件回归为 `6 passed in 0.28s`，5 个 SessionState/Task 9 元数据节点为 `5 passed in 0.11s`。
- Task 11 WSL Python 3.11 最终复核：三个持久化单元文件和 8 个明确恢复节点共同退出码为 0，最终结果为 `37 passed in 2.61s`；没有运行完整集成目录。
- Task 11 Ruff：Windows Python 仍未安装 Ruff，按约束未安装或升级依赖；复用仓库现有 WSL `.venv/bin/ruff check` 检查 10 个受影响源码与测试文件，首轮准确报告 2 处超长行、1 个未使用导入和 1 处导入顺序，机械修正和 formatter 后最终退出码为 0，结果为 `All checks passed!`；`ruff format --check` 最终为 `10 files already formatted`。
- Task 11 恢复边界复核 RED：新增伪造 snapshot 工作区节点后得到 `1 failed`，证明 metadata 虽已绑定当前项目但 `SessionState.workspace_root` 尚未二次校验；恢复时复用严格状态绑定校验后同一节点为 `1 passed in 0.18s`。
- Task 11 最终静态与审计：受影响源码和测试的 `python -m compileall -q` 退出码为 0；`git diff --check` 退出码为 0，仅输出本机 LF 转 CRLF 提示。新增持久化源码和测试的 Key/Bearer 模式扫描无命中；`.env` 继续由 `.gitignore:81` 忽略，Git 未跟踪 `.env`、`.pyc`、`__pycache__`、pytest/ruff 缓存，状态仅包含 Task 11 预期文件。

- Task 12 TDD RED：四个新单元文件首次收集得到 4 个错误，分别证明权限包、broker 和 `waiting_for_user` 尚不存在；Controller 首个批准集成节点随后因构造器不接受 `permission_gate` 得到 1 个预期失败。补充边界测试分别真实观察到验证态不能等待、`rm -rf .` 仅被判为可审批高风险、审批正文没有结构版本和执行态不能返回规划态，最小实现后均转绿。
- Task 12 Windows Python 3.11 最终针对性验证：`python -m pytest` 仅运行 5 个受影响单元文件、批准/修改/拒绝/恢复 4 个明确集成节点及 1 个旧 Controller 兼容节点，退出码为 0，结果为 `110 passed in 1.67s`；没有运行整个集成文件、集成目录或全量 pytest。
- Task 12 WSL Python 3.11 对同一目标集合复核，退出码为 0，结果为 `110 passed in 2.83s`。
- Task 12 Ruff：Windows Python 未安装 Ruff，按约束没有安装或升级依赖；复用仓库现有 WSL `.venv/bin/ruff check` 检查 16 个受影响源码与测试文件，修正 1 个未使用导入和导入顺序后退出码为 0，结果为 `All checks passed!`；formatter 机械处理 7 个本任务文件后，`ruff format --check` 结果为 `16 files already formatted`。
- Task 12 最终静态与审计：受影响源码和测试的 `python -m compileall -q` 退出码为 0；`git diff --check` 退出码为 0，仅输出本机 LF 转 CRLF 提示；新增/修改文件的 Key/Bearer 强模式扫描无命中，`.env`、pytest/ruff 缓存继续被忽略且没有被跟踪。未安装 Textual、未修改依赖声明，工作区状态只包含 Task 12 预期源码、测试和本文更新。
- Task 13 TDD RED：`tests/unit/test_live_bus.py` 与 `tests/unit/test_application_runner.py` 首次收集分别因 `coding_agent.observability.live_bus` 和 `coding_agent.application` 不存在而得到 2 个预期错误；最小总线、runner 与取消令牌接线后，Task 13 三个主单元文件为 `22 passed`。随后单节点分别真实观察到权限批准后 Shell 仍返回 `approval_required`、完整流式文本被打印两次，以及取消文件写入缺少安全边界检查；对应最小修复后均转绿。
- Task 13 最终 WSL Python 3.11 单元复核：`.venv/bin/python -m pytest tests/unit/test_live_bus.py tests/unit/test_application_runner.py tests/unit/test_shell_tool.py tests/unit/test_file_tools.py tests/unit/test_tool_registry.py tests/unit/test_permission_gate.py -q` 退出码为 0，结果为 `77 passed in 4.11s`。
- Task 13 最终明确集成节点：只运行模型流取消且不保存草稿、runner 行式交互、流式文本去重、main 使用 runner、旧同步恢复、流失败恢复、会话切换、三种 CLI 会话参数、批准计划写入和 Controller 异常脱敏节点，退出码为 0，结果为 `12 passed in 1.99s`；没有运行完整集成文件或目录。
- Task 13 Ruff 与静态验证：受影响 16 个源码/测试路径的 `.venv/bin/ruff check` 结果为 `All checks passed!`，`ruff format --check` 为 `16 files already formatted`，受影响源码和测试的 `compileall -q` 退出码为 0且无错误输出。
- Task 13 差异与敏感信息审计：`git diff --check` 退出码为 0，仅有本机 LF 转 CRLF 提示；强模式扫描只命中既有配置读取代码和测试假值，没有发现真实凭据。未安装或升级依赖、未声明 Textual、未生成未忽略的缓存或构建产物。
- Task 14 依赖安装：经用户明确授权，执行 `uv pip install --python .venv/bin/python -e ".[dev,tui]"`，成功解析并安装 Textual 8.2.8 及其间接依赖；未安装 pytest-asyncio，Pilot 测试使用标准库 `asyncio.run`。
- Task 14 reducer TDD RED：首次运行 `tests/unit/test_tui_view_model.py` 因 `coding_agent.ui` 不存在收集失败；新增用户时间线行为随后因 `append_user_message` 不存在得到预期 ImportError。最小纯状态实现后四个 reducer 节点通过。
- Task 14 CLI TDD RED：`tests/unit/test_cli_ui_selection.py` 首次因 `_select_frontend` 不存在收集失败；启动接线两个节点随后因 `_is_interactive_terminal` 不存在分别失败。实现纯选择函数、TTY/依赖探测、延迟 TUI 启动和历史会话选择后，相关单元及既有 plain 启动回归转绿。
- Task 14 Pilot TDD RED：首次因 `coding_agent.ui.tui.app` 不存在收集失败；实现后先发现环境没有异步 pytest 插件，改用标准库驱动而未安装额外依赖。后续行为测试真实暴露 reasoning 未折叠、关闭时 worker 未取消、初始会话选择取消留下无 runner 状态，以及权限弹层对不存在响应框调用 `.first()` 的异常；对应最小实现后均转绿。
- Task 14 最终 WSL Python 3.11 定向验证拆为四个独立小批次，退出码均为 0：reducer、CLI 选择和三个 CLI 启动节点 `14 passed in 1.62s`；布局、窄面板 action 和会话选择 `4 passed in 4.24s`；流式时间线、折叠与权限拒绝 `3 passed in 5.04s`；Plan/ask、安全关闭与 Ctrl+C `3 passed in 6.42s`，合计 24 个通过节点。
- Task 14 Ruff：对 `src/coding_agent/cli.py`、全部新增 `src/coding_agent/ui`、两个新增单元测试和两个受影响集成测试运行 WSL `.venv/bin/python -m ruff check`，退出码为 0，结果为 `All checks passed!`；`ruff format --check` 退出码为 0，结果为 `11 files already formatted`；`git diff --check` 退出码为 0，仅有本机 LF 转 CRLF 提示。
- TUI 长计划审阅修复 TDD RED：8 步长计划请求中的第 8 步仍完整存在，但 `#interaction-summary` 的实际布局高度被 `max-height: 7` 固定为 7 行，定向 Pilot 测试得到 `1 failed`，确认是展示层裁切而非计划数据截断。
- 移除计划正文自身的高度上限后，由外层审批 Surface 统一滚动；同一定向测试为 `1 passed in 6.46s`，可滚动到批准按钮并完成点击。受影响的 `tests/integration/test_tui_app.py` 回归结果为 `18 passed in 22.34s`；两份受影响 Python 文件的 Ruff 为 `All checks passed!`、格式检查为 `2 files already formatted`、compileall 和 `git diff --check` 退出码均为 0。本轮未调用真实 API。

## 尚未运行的较重测试

Task 15 已获批并运行默认全量 pytest、全量覆盖率和 12 个真实 DeepSeek contract/E2E 联合复跑。P0 修复后另行运行了原始协议探针、完整生产 Agent 探针和正式 plain CLI E2E；本轮又运行了真实已批准计划恢复节点。没有重跑完整 contract 组、失败恢复 E2E、连续双任务 E2E、全量 pytest 或覆盖率。仍未运行人工 Linux 终端动态 resize，也没有在新建干净环境中复核 README 安装路径。本轮没有安装或升级依赖。

## 已知风险

- 开发周期短，必须优先完成可运行闭环；
- WSL 系统默认 Python 仍为 3.8.10，项目验证必须显式使用 uv 管理的 Python 3.11 或仓库 `.venv`；
- WSL 中原有 GitLab APT 软件源签名已过期，未来执行 `apt-get update` 会出现警告，但不影响当前 uv 环境；
- DeepSeek 真实文本流、thinking/reasoning 回放、工具续块、嵌套计划、完成参数和工具结果第二轮回传均已取得代表证据；交错多工具的确定性边界、错误响应和重试仍主要由本地替身覆盖。thinking 现通过全局配置默认开启，但本次默认切换尚未复跑真实契约；
- `deepseek-v4-flash` 曾在复杂工具参数流中未返回 finish/usage 就结束；当前把该边界分类为 `incomplete_stream`，丢弃当前实时草稿并只重试同一模型轮次一次。任何重试都发生在新 assistant 和工具调用提交或执行之前，不重放既有工具；服务或网络连续异常仍可能在安全重试耗尽后停止。
- 原先被误报为 `invalid_response` 的单空格增量已由原始 SSE 定位并修复；修复后的 13 轮 Agent 与正式 CLI 真实验证均未再出现该错误。真实模型输出仍有随机性，专门的失败恢复和连续双任务 E2E 尚未复跑，不能据此宣称所有远端故障已消失。
- Bash 子进程不是完整沙箱，必须准确说明安全边界；
- CommandPolicy 只识别明确危险模式，未识别 Shell 命令理论上仍可访问工作区外资源；
- 当前验证证据按工具类型和结构化结果识别，并不解析任意命令语义；退出码为 0 只能证明该命令成功执行，不能单独证明任务逻辑正确；
- 严格 Bash 会把未处理的顺序命令或管道失败视为整体失败，包括上游因 SIGPIPE 退出的管道；确需容忍时必须使用 `if`、`&&` 或 `||` 等条件结构显式表达；
- Controller 和 Provider 使用线程安全 token 在 chunk 边界协作取消，并在观察到取消时关闭 SDK 流；若底层网络迭代器长时间阻塞在下一个 chunk，立即抢占仍取决于 Python 和 SDK；
- 上下文估算使用字符数，不是厂商精确 token 计算；强制内容超限时会可靠终止而不是继续调用模型；
- plain CLI 与 TUI 已通过统一 ApplicationRunner 使用权限门、broker、journal 和实时事件总线；`LiveEventBus` 是进程内尽力实时通道，不替代 journal。关键 assistant、plan 和 tool facts 通过独立 recorder 写 journal；`persistence_ambiguous` 已有立即停止和禁止自动重放的端到端测试。
- 取消是协作式安全边界：Provider 若阻塞在底层网络迭代器仍取决于 SDK 返回控制；Shell 可以终止进程组但不能撤销取消前已发生的外部副作用；文件原子替换完成后才报告取消，因此文件可能已经完整改变。
- Textual 8.2.8 的 `Pilot.resize_terminal()` 在当前含隐藏复杂侧栏的控件树上存在 idle 等待不稳定；最终无头测试改为稳定宽终端挂载后直接验证应用响应式边界和窄面板 action。真实 `on_resize` 仍调用同一边界，但人工 Linux 终端动态 resize 尚未运行，不能据此宣称已完成人工兼容性验证。
- 迭代二 Task 9 至 Task 15 已完成实现与离线门禁；P0 修复已取得真实 Agent 与 CLI 代表证据，但尚未提交。人工 TUI、干净安装和最终交付仍需要用户另行授权；
- 视频演示存在模型输出波动，需要提前固定简短场景并演练。

## 未决事项

- 任何较重测试、commit 或 push 都需要届时单独授权；
- 后续重复运行或扩展真实 DeepSeek 契约测试仍需要有效 Key、联网和少量费用，执行前需再次单独授权。
- 硬性截止仍为 2026 年 9 月 2 日 24:00；如果迭代二范围与剩余交付时间冲突，必须报告并由用户决定是否缩减或回退，不得自行越过 Git 审批。

## 下一项具体任务

完成 P0 修复的静态检查、敏感信息与工作区审计后，提交修复需要用户单独审批。随后进入最终交付准备：按需复跑失败恢复和连续双任务真实 E2E，执行人工 Linux TUI/动态 resize、干净安装复核，并制作视频、`README.txt` 和 ZIP；commit 与 push 仍分别审批。

## 更新规则

每次开发任务结束、里程碑变化、测试执行、用户决策或 Git 状态发生重要变化时更新本文。不得提前把计划项写成已完成；每项验证必须包含实际命令和结果。
