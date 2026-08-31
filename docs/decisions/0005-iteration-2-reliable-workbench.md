# ADR-0005：迭代二采用可靠交互工作台

## 文档上下文

- 状态：已接受并由 Task 9 至 Task 15 实施
- 日期：2026-08-29
- 决策范围：迭代二的产品目标、流式协议、持久化、权限、Plan 模式与 TUI 技术路线
- 关联设计：`docs/ITERATION_2.md`

## 背景

迭代一已经自行实现 Agent 控制循环、上下文、工具、模型解析、规划执行验证、终止和错误处理。下一阶段可以优先扩展模型智能、插件生态或交互工作台。项目的主要特色仍是可见的规划执行流程，核心能力仍是工程可靠性，因此应先解决用户控制、会话恢复和运行状态可见性，再扩展 MCP、Subagent 或长期记忆。

## 决策

迭代二采用“可靠交互工作台”路线：

1. 使用 Textual 构建 Linux-first TUI，并保留 plain CLI。
2. `ModelProvider.stream()` 成为标准模型接口，统一聚合文本、reasoning、工具调用、usage、终止和取消；`complete()` 只作为兼容包装。
3. 使用用户状态目录保存按项目、按会话隔离的事件日志和快照；一个项目可有多个会话，一个会话只绑定一个项目。
4. 将实时 `LiveEventBus` 与可靠 `SessionJournal` 分离，关键持久化失败不得静默忽略。
5. 实现 `plan`、`ask`、`accept_edits` 权限模式和简洁、按需展开的审批界面。
6. Plan 模式作为通用规划执行工作流上的权限策略；具体计划版本获批后，当前任务才以 `ask` 执行。
7. Textual 主线程只负责界面，单 Agent worker 负责同步 Controller、模型流和工具；二者通过线程安全事件、InteractionBroker 和 CancellationToken 协作。

## 原因

- 当前 Provider、Controller、EventSink 和 SessionState 已形成明确边界，可以增量演进，无需替换 Agent 内核。
- 流式协议、取消、TUI 和 reasoning 共享消息与事件接口，现在统一设计可避免二次重构。
- 会话恢复和权限审批直接增强工程可靠性，并形成可见的演示价值。
- Textual 提供屏幕、模态窗口、worker 和无头测试，适合 Python 项目；prompt_toolkit 更适合增强输入而非完整多区域工作台。
- 事件日志与快照分离可以兼顾审计、故障恢复和恢复速度；实时 delta 不必逐 token 持久化。

## 代价与限制

- 迭代二跨越 Provider、消息类型、Controller、持久化、权限和界面，工作量显著高于单一增量功能。
- Textual 成为可选运行依赖，安装或升级仍需用户单独授权。
- 同项目不同会话在迭代二只隔离状态，不自动创建独立 Git worktree；并发修改冲突留到后续解决。
- thinking 协议完整支持但默认关闭；真实 DeepSeek 流式与 thinking 契约测试仍需单独授权。
- 不提供系统级沙箱、永久绕过权限、任意运行中 steering、完整 undo/redo 或自动长期记忆。

## 被否决的方案

### 只做 TUI 外观

会让界面依赖同步、不可恢复的核心，之后补流式、权限和持久化时需要重复修改交互层。

### 先做模型智能增强

thinking、自动压缩和 Provider fallback 有价值，但不能先解决退出即丢失、操作不可审批和运行状态不可见的问题。

### 先做插件、MCP 或 Subagent

会迅速扩大权限、协议和故障面，而当前尚无持久会话与审批生命周期来承载这些扩展。

### 每个会话立即使用 Git worktree

需要处理分支、脏工作区、未提交修改、清理和合并冲突，超出迭代二核心。当前只预留 `WorkspaceBinding.kind`。

## 后续影响

- 迭代二必须先稳定领域契约和流式 Provider，再实现持久会话、权限、运行器和 TUI。
- `docs/REQUIREMENTS.md` 增加的迭代二需求已在 Task 15 建立正常与失败路径自动追踪。
- `docs/PROJECT_STATE.md` 记录实际实现、验证结果与最终交付阶段的下一项工作。
- 实现过程中每个任务继续遵循测试先行、轻重测试审批以及 commit/push 分别确认的规则。

## 验证与维护

当 TUI 框架、Provider 协议、会话存储、权限模式或工作区隔离策略发生实质变化时更新本 ADR 或新增替代 ADR。不得修改本 ADR 来假装尚未实现的能力已经存在。
