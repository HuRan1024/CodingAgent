# CodingAgent 迭代二设计基线

## 文档上下文

- 项目：CodingAgent
- 用途：定义迭代二“可靠交互工作台”的需求边界、技术方案、验收标准和后续扩展方向
- 适用范围：迭代二的流式模型、多会话持久化、权限审批、Plan 模式、Textual TUI 与离线验证
- 当前状态：Task 9 至 Task 15 已实现；离线闭环已通过，外部验证结果以 `docs/PROJECT_STATE.md` 为准
- 最后核对日期：2026-08-30
- 权威内容：迭代二范围与设计；实施顺序以 `docs/superpowers/plans/2026-08-29-iteration-2-reliable-workbench.md` 为准；实际进度以 `docs/PROJECT_STATE.md` 为准

## 1. 目标与边界

迭代一已经实现一个 Linux-first、Python CLI、DeepSeek 默认的分层单 Agent：它自行管理对话与活动上下文、定义和执行本地工具、解析模型工具调用、实施规划—执行—验证闭环，并处理终止、错误和工作区护栏。迭代二不替换这些核心，而是在其外侧建立可恢复、可审批、可观察的交互工作台。

迭代二必须达到以下结果：

1. DeepSeek 响应以统一流式协议进入 Agent，文本、reasoning、多个工具调用、usage、结束原因、错误和取消均可预测。
2. 一个项目可以拥有多个相互隔离的会话；每个会话只绑定一个项目，并可在程序退出后恢复。
3. 用户可以使用 `plan`、`ask` 和 `accept_edits` 三种权限模式；危险边界由本地策略强制执行。
4. Plan 模式只读探索并显式提交计划，用户批准具体计划版本后才允许当前任务执行。
5. Textual TUI 展示对话、工具时间线、计划、上下文和会话状态，同时保留 plain CLI 后备入口。
6. 实时界面事件与可靠会话日志分离；持久化失败不能被静默忽略，也不能导致修改性工具被不明确地重复执行。

本迭代不要求完成安装复核、演示视频或最终 `README.txt`，这些属于最终交付阶段。完整 checkpoint/undo、自动上下文压缩、任意运行中 steering、Git worktree 会话隔离、MCP 和 Subagent 也不属于迭代二核心验收。

## 2. 总体架构

```text
Plain CLI ─┐
           ├─ InteractionPort ── ApplicationRunner ── AgentController
Textual TUI┘         │                  │                    │
                     │                  │                    ├─ ModelProvider.stream
                     │                  │                    ├─ PlanManager
                     │                  │                    ├─ PermissionGate
                     │                  │                    └─ ToolRuntime
                     │                  │
                     │                  ├─ LiveEventBus ─────> 界面增量状态
                     │                  ├─ InteractionBroker <─> 用户审批/回答
                     │                  └─ CancellationToken
                     │
                     └─ SessionStore / SessionJournal ───────> 用户状态目录
```

核心约束：

- Controller、Provider 和工具不能直接操作 Textual 控件。
- Textual 主线程负责渲染和输入，单独的 Agent worker 负责同步控制循环、模型流和工具执行。
- Provider SDK 对象和流式 chunk 不进入 `SessionState`；它们必须先转换为项目自有类型。
- 高频 delta 是实时事件；只有完整、校验通过的模型消息才进入持久会话历史。
- plain CLI 与 TUI 使用同一个 ApplicationRunner、权限、会话和流式协议。

## 3. 完整流式模型通道

`ModelProvider.stream(request, cancellation_token)` 是迭代二的底层标准接口。兼容方法 `complete()` 只能通过消费相同流并使用 `ModelStreamAssembler` 生成 `ModelResponse`，不得维护第二套非流式解析逻辑。

内部流式事件至少覆盖：

- 文本增量；
- reasoning 增量；
- 工具调用开始；
- 按调用 index 关联的名称与原始 JSON 参数增量；
- usage；
- 正常结束；
- 取消和协议错误。

工具参数在流完整结束前保持原始字符串，只有 assembler 确认调用完整后才解析 JSON、构造 `ToolCall` 并交给 ToolRuntime。部分参数、缺失结束事件或非法 JSON 不得执行。

`Message` 增加可选 `reasoning_content`，并参与严格序列化、会话恢复和上下文裁剪。DeepSeek thinking 默认开启但配置可关闭；一旦 thinking 与工具调用同时使用，assistant 的 `reasoning_content` 必须随相应工具调用历史回传。TUI 和 plain CLI 不展示原始 reasoning，只显示固定中文分析状态。

重试规则：尚未收到有效文本、reasoning 或工具参数前可以执行既有有限重试；产生有效增量后发生网络错误时不得静默重试。若 SDK 迭代正常结束但缺少协议要求的 finish，当前草稿和工具参数均未提交或执行，Controller 可以清除实时草稿并只重试同一模型轮次一次；第二次仍不完整则停止并提示用户。其他中断草稿标为失败，不写入模型历史，由用户明确重试。

## 4. 项目与会话模型

关系约束：

```text
一个 Project 1 ─── N 个 Session
一个 Session N ─── 1 个 Project
```

- `session_id` 全局唯一，`project_id` 在会话创建后不可变。
- 对话、计划、上下文 checkpoint、事件、快照和 checkpoint 均按 `session_id` 隔离。
- 不同会话不自动继承对话、计划或临时权限。
- 项目配置可以共享，但新会话启动时必须重新加载为外部输入。
- 迭代二的 `WorkspaceBinding.kind` 固定支持 `shared`；未来可扩展为每会话独立 `git_worktree`。

默认存储位置为 Linux 用户状态目录：

```text
${XDG_STATE_HOME:-~/.local/state}/coding-agent/projects/<project-id>/
├── project.json
└── sessions/
    └── <session-id>/
        ├── metadata.json
        ├── snapshot.json
        ├── events.jsonl
        └── checkpoints/
```

仓库默认不保存会话、日志或 checkpoint，避免 Git 污染和敏感内容误提交。后续允许通过配置覆盖状态目录。

必须支持 `/new`、`/sessions`、`/resume`、`/rename`、`/archive`、`/clear` 和 `/status`。`/clear` 只追加上下文边界，原始历史仍可审计；迭代二不提供不可恢复的硬删除。存在历史会话时，TUI 启动显示会话选择器，不自动把新任务加入最近会话；`--new`、`--resume` 和 `--continue` 提供明确入口。

## 5. 实时事件与可靠持久化

`LiveEventBus` 用于 TUI/plain CLI 的增量显示，消费者失败不得破坏 Agent 核心。`SessionJournal` 是显式可靠依赖，不能通过 `emit_safely()` 忽略写入失败。

持久事件包含用户消息、权限决策、工具调用意图、工具结果、完整 assistant 消息、计划更新、交互请求与回答、上下文边界和任务终止。每条事件具有会话内单调递增序号。

恢复顺序：读取最近有效快照，再回放其后的有效事件。快照使用临时文件和原子替换；JSONL 尾部不完整时忽略最后一条损坏记录，但不得覆盖原始文件。中断任务恢复为 `interrupted`，不自动重跑最后一个工具。

故障规则：

- 用户消息无法持久化时不调用模型。
- 权限决策或修改性工具意图无法持久化时不执行操作。
- 工具已执行但结果无法持久化时终止为 `persistence_ambiguous`，恢复后不自动重跑，并明确提示副作用可能已经发生。
- 快照失败但 journal 正常时允许降级继续，并显示警告。
- journal 不可写时停止产生新的修改性副作用。

## 6. 权限与简洁工具预览

权限模式：

- `plan`：允许读取、搜索、查看状态、更新与提交计划、向用户提问；拒绝文件修改和通用 Shell。
- `ask`：安全读取自动允许；文件修改和命令按策略审批。
- `accept_edits`：普通工作区文件修改自动允许；Shell、高风险和敏感文件仍需审批。

内部风险分类、参数规范化摘要和文件内容摘要用于决策与审计，但 TUI 默认只展示用户决策所需信息：操作摘要、目标文件或完整命令、必要的简短风险原因，以及允许/拒绝按钮。diff、工作目录、超时和技术详情按需展开；内部枚举、哈希、事件序号和 Schema 不显示。

普通操作支持允许一次、当前程序运行期间允许相同规范化规则、拒绝。临时授权不跨会话，也不在程序重启后恢复；高风险操作只能逐次批准。工作区越界、提权、系统设备、删除工作区根目录和绕过安全策略属于不可由普通审批覆盖的拒绝。

文件预览批准绑定工具参数与原文件摘要；执行前文件发生变化时批准失效，只提示用户重新确认，不展示内部校验过程。

## 7. Plan 模式和等待式交互

`AgentPhase` 描述 Agent 正在规划、执行或验证；`PermissionMode` 描述允许的操作，两者必须解耦。

Plan 模式流程：

```text
用户任务 → 只读探索 → update_plan → submit_plan → waiting_for_user
                                              ├─ 批准：当前任务以 ask 执行
                                              ├─ 修改：加入反馈并继续规划
                                              ├─ 拒绝：保持 plan 等待输入
                                              └─ 取消：终止当前任务
```

计划具有递增版本和结构摘要。状态从 pending 变为 in_progress/completed 不触发重新审批；增加、删除或改写步骤及验证标准会使现有批准失效。批准只作用于当前任务的具体计划版本；任务结束后会话基础模式仍为 `plan`。

统一 `InteractionRequest` 覆盖权限审批、计划审批、`ask_user` 和恢复后的未完成交互。同一会话同一时刻最多一个待处理请求，请求和回答可靠持久化；恢复后重新展示，不重新调用模型。迭代二不实现任意运行中 steering，紧急改向通过取消当前任务并提交新要求完成。

## 8. TUI 与取消

交互式终端且安装 TUI 依赖时，`coding-agent` 默认进入 Textual TUI；`--plain` 强制普通 CLI，非 TTY 或管道环境自动使用 plain，`--tui` 在条件不满足时给出明确错误。

TUI 采用居中单栏时间线和底部交互 Surface：

- 顶部只显示项目和会话标题；模型、权限模式、上下文占用与快捷键位于 Composer 底注。
- 主区域显示用户/assistant 消息；历史与流式草稿独立更新，普通工具按模型轮次分组并默认折叠。
- Plan、Context、Session、命令建议和 `/help` 在 Composer 下方按需展开，不维护常驻侧栏。
- 权限、计划审批和 `ask_user` 使用简洁的底部内联面板，并保留原 Composer 草稿。
- Enter 提交，Ctrl+Enter 换行；Agent 运行时仍可编辑草稿，但 Enter 不排队或 steering。
- 时间线在用户位于底部时自动跟随；用户上滚后停止跟随并显示新内容提示。

`Ctrl+C` 在任务运行时设置 `CancellationToken`，不直接退出程序。Controller 在模型、工具和循环边界检查取消；流式 Provider 尽力关闭连接，半成品消息不提交。Shell 使用独立进程组，先正常终止再在宽限期后强制结束；已经产生的外部副作用不宣称可撤销。

## 9. 上下文可视化

`/context` 和 Context 面板必须区分请求前的字符估算与 API 返回的实际 usage，显示系统约束、当前任务、历史摘要、工具 Schema、计划、裁剪数量和上下文耗尽状态。迭代二不要求精确 tokenizer。

原始事件日志不因压缩删除。迭代二验收时只预留 `ContextCheckpoint`；迭代二完成后的长任务增强已经实现 `/compact`、`ActiveTaskCheckpoint` 和自动混合压缩，长期项目记忆仍不在当前范围。

## 10. 测试与验收

常规开发只运行不联网、无费用、预计一分钟内完成的针对性单元测试和 Ruff。完整集成、全量 pytest、覆盖率、真实 DeepSeek、依赖安装和人工 Linux TUI 验证仍需单独获得用户授权。

离线必测范围：流式 assembler、reasoning 往返、多工具增量、流中断、取消、项目/会话隔离、journal/快照恢复、权限模式、计划版本审批、`ask_user` 恢复、TUI reducer 与 Textual 无头交互。

迭代二核心验收场景：创建会话，流式生成并提交计划，用户批准，文件/命令按权限审批，Agent 经失败修正和验证后完成；退出程序再恢复同一会话，并证明同项目另一会话具有独立历史、计划和权限。另一个场景覆盖模型流中断，确保半成品不进入历史且恢复后不自动重复工具。

## 11. 可选与后续方向

迭代二核心完成后可选：修改前 checkpoint、最近一次撤销、`/compact`、会话导出、多文件批次 diff、token 成本显示和少量 TUI 快捷键优化。

后续 TUI 方向：运行中 steering、后台任务、会话 fork、完整 undo/redo、命令面板、搜索与标签、每会话 Git worktree、工具执行树、主题、无障碍和通知。

后续模型方向：thinking 质量评测、精确 tokenizer、Provider fallback、模型切换、长期项目记忆、Hooks、Skills、MCP、Subagent、并行工具调度及更复杂的反思和验证策略。

## 12. 验证与维护

验证本文时，应逐项核对 `docs/REQUIREMENTS.md` 的迭代二需求、`docs/ARCHITECTURE.md` 的组件边界、实施计划任务和 `docs/TESTING.md` 的场景。范围、接口、存储格式、权限模式或验收标准发生变化时必须同步更新本文；不得把未验证能力写成已通过，实际命令、外部验证和已知限制只以 `docs/PROJECT_STATE.md` 为准。
