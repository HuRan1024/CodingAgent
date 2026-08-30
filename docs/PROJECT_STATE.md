# CodingAgent 当前项目状态

## 文档上下文

- 项目：CodingAgent
- 用途：为用户和新的 AI 会话提供唯一、最新的实施状态与交接信息
- 适用范围：当前分支、已完成工作、验证记录、风险和下一步
- 当前状态：活动文档
- 最后更新时间：2026-08-30
- 权威内容：实际进度；计划安排以 `docs/ROADMAP.md` 为准

## 当前里程碑

迭代一已经结束：Task 1 至 Task 7 的可靠 Agent 闭环、需求追踪和演示场景已完成代码与对应验证，Task 8 的全仓格式、Ruff、默认离线 pytest、覆盖率、compileall、差异和凭据/产物门禁已通过。迭代二“可靠交互工作台”的需求、架构决策和 Task 9 至 Task 15 实施顺序已于 2026 年 8 月 29 日确认并写入文档；Task 9 至 Task 13 已纳入本地提交，Task 14 的 Textual TUI 垂直切片、多会话界面、交互弹层、取消与 plain 后备选择已实现并完成针对性验证但尚未提交。Task 15 尚未实施。干净环境安装路径、视频与最终 `README.txt` 按用户决定留到迭代二之后的最终交付阶段。

## 当前仓库状态

- 主要分支：`main`
- 远程跟踪：`origin/main`
- 当前交付基线：Task 6 受限上下文、持续 CLI、结构化事件，以及 Task 7 的隔离演示、真实与 FakeModel 恢复闭环、需求追踪矩阵和严格 Bash 退出码保护；
- 提交哈希、工作区清洁度和远程同步状态属于易变运行信息，交接时分别以 `git log -1` 和 `git status --short --branch` 的实时结果为准，本文不复制可能在提交或 push 后立即失效的值。

## 已确认的关键决定

- Python 3.11 及以上、CLI、Linux-first；
- 默认 DeepSeek API，通过 Provider 接口隔离厂商协议；
- DeepSeek 默认 Base URL 为 `https://api.deepseek.com`，默认模型为 `deepseek-v4-flash`，均可通过环境变量覆盖；
- 迭代二将完整支持 `reasoning_content` 的流式、序列化和工具调用回传，但 thinking 默认关闭，真实契约测试仍需单独授权；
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
- Task 10 已把 DeepSeek 改为 `stream=True` 和 usage 尾块协议，SDK chunk 立即转换为项目自有事件；支持可配置但默认关闭的 thinking、assistant reasoning 回放、多工具增量、流关闭和重试边界，有效文本/reasoning/工具参数增量出现后不再重试。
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
- Task 14 已实现单 worker Textual 工作台：统一深色中性背景、青蓝主色、绿色成功、琥珀等待和红色失败，顶部状态栏、主时间线、Plan/Context/Session 侧栏、底部多行输入和一致快捷键说明共用同一边框、间距和标题层级。工具详情与 reasoning 默认折叠，窄布局隐藏侧栏并通过 F2 构造摘要弹层。
- Task 14 已实现 SessionPicker、权限审批、Plan 审批和 `ask_user` 模态交互；默认仅显示决策摘要与安全选项，Escape 产生 cancel，权限弹层不访问不存在的响应控件。运行期禁用普通输入但保持查看能力，Ctrl+C 只取消当前 worker；退出 TUI 会非阻塞取消活动 worker 并退订实时事件。
- Task 14 已让 TUI 与 plain CLI 共用 `SessionStore`、`ApplicationRunner`、`LiveEventBus` 和 `InteractionBroker`，没有把 Textual 控件写入 Controller、Provider、工具、持久化事件或领域状态，也没有实现多会话并发运行、主题编辑器或 Task 15 能力。

## 尚未完成

- Task 15：离线集成、持久化故障、需求追踪和文档收口；
- 最终阶段的干净环境 README 安装路径复核、真实流式契约检查、演示视频和最终 `README.txt`。

## 最近验证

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

## 尚未运行的较重测试

Task 8 曾运行默认排除 contract 的全量 pytest 与覆盖率；Task 9 至 Task 14 按审批边界只运行受影响单元测试、明确的 Controller/恢复/权限/取消/CLI 集成节点、少量 Textual Pilot、少量旧路径兼容回归和受影响 Ruff，没有重新运行全量 pytest、整个集成文件或目录、覆盖率、真实 DeepSeek 协议及 Agent/CLI E2E，也没有运行人工 Linux 终端 TUI、真实终端动态 resize 或在新建干净环境中复核 README 安装路径。Task 14 仅执行了用户明确授权的 Textual extra 安装，没有安装其他开发依赖。这些较重操作仍需单独授权，其中真实 API 测试会联网并产生少量费用。

## 已知风险

- 开发周期短，必须优先完成可运行闭环；
- WSL 系统默认 Python 仍为 3.8.10，项目验证必须显式使用 uv 管理的 Python 3.11 或仓库 `.venv`；
- WSL 中原有 GitLab APT 软件源签名已过期，未来执行 `apt-get update` 会出现警告，但不影响当前 uv 环境；
- DeepSeek 普通文本和单次工具调用已通过真实契约测试；多工具调用、错误响应和重试行为仍只由本地替身覆盖；
- DeepSeek thinking 已可通过 Provider 构造或 `from_config(..., thinking_enabled=True)` 显式开启但默认关闭；Task 10 没有扩展全局配置或 CLI 开关，真实流式、thinking/reasoning 回放和工具调用协议仍待单独授权验证；
- Bash 子进程不是完整沙箱，必须准确说明安全边界；
- CommandPolicy 只识别明确危险模式，未识别 Shell 命令理论上仍可访问工作区外资源；
- 当前验证证据按工具类型和结构化结果识别，并不解析任意命令语义；退出码为 0 只能证明该命令成功执行，不能单独证明任务逻辑正确；
- 严格 Bash 会把未处理的顺序命令或管道失败视为整体失败，包括上游因 SIGPIPE 退出的管道；确需容忍时必须使用 `if`、`&&` 或 `||` 等条件结构显式表达；
- Controller 和 Provider 使用线程安全 token 在 chunk 边界协作取消，并在观察到取消时关闭 SDK 流；若底层网络迭代器长时间阻塞在下一个 chunk，立即抢占仍取决于 Python 和 SDK；
- 上下文估算使用字符数，不是厂商精确 token 计算；强制内容超限时会可靠终止而不是继续调用模型；
- plain CLI 已通过统一 ApplicationRunner 使用权限门、broker、journal 和实时事件总线；`LiveEventBus` 是进程内尽力实时通道，不替代 journal，也不保证进程退出后的事件重放。`persistence_ambiguous` 仍未升级为统一应用级停止/恢复状态，副作用结果持久化不确定时的端到端禁止自动重放属于 Task 15。
- 取消是协作式安全边界：Provider 若阻塞在底层网络迭代器仍取决于 SDK 返回控制；Shell 可以终止进程组但不能撤销取消前已发生的外部副作用；文件原子替换完成后才报告取消，因此文件可能已经完整改变。
- Textual 8.2.8 的 `Pilot.resize_terminal()` 在当前含隐藏复杂侧栏的控件树上存在 idle 等待不稳定；最终无头测试改为稳定宽终端挂载后直接验证应用响应式边界和窄面板 action。真实 `on_resize` 仍调用同一边界，但人工 Linux 终端动态 resize 尚未运行，不能据此宣称已完成人工兼容性验证。
- 迭代二范围横跨 Provider、会话、权限和 TUI，必须遵循 Task 9 至 Task 15 的依赖顺序；真实 API、完整集成和人工 TUI 仍需要用户另行授权；
- 视频演示存在模型输出波动，需要提前固定简短场景并演练。

## 未决事项

- 任何较重测试、commit 或 push 都需要届时单独授权；
- 后续重复运行或扩展真实 DeepSeek 契约测试仍需要有效 Key、联网和少量费用，执行前需再次单独授权。
- 硬性截止仍为 2026 年 9 月 2 日 24:00；如果迭代二范围与剩余交付时间冲突，必须报告并由用户决定是否缩减或回退，不得自行越过 Git 审批。

## 下一项具体任务

Task 14 获得独立 commit 授权并提交后，下一项为 `docs/superpowers/plans/2026-08-29-iteration-2-reliable-workbench.md` 中的 Task 15：补充离线集成、持久化故障、需求追踪和文档收口。Task 15 的较重测试、commit 和后续 push 仍需分别审批，不得因 Task 14 完成而自动执行。

## 更新规则

每次开发任务结束、里程碑变化、测试执行、用户决策或 Git 状态发生重要变化时更新本文。不得提前把计划项写成已完成；每项验证必须包含实际命令和结果。
