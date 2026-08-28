# Task 5 规划状态机与可靠终止设计

## 文档上下文

- 项目：CodingAgent
- 用途：定义 Roadmap Task 5 的组件边界、状态转换、计划更新、完成证据和终止语义
- 适用范围：`PlanManager`、`AgentStateMachine`、控制工具、`TerminationPolicy` 和 `AgentController` 接入
- 当前状态：已由用户确认、实现并通过针对性轻量验证
- 确认日期：2026-08-28
- 权威依据：`docs/REQUIREMENTS.md`、ADR-0002、ADR-0003 和用户确认的 Task 5 目标

## 1. 目标与非目标

本阶段把现有最小模型/工具循环扩展为可解释的“规划、执行、验证”生命周期。正式成功必须同时满足有效完成请求、已完成计划和 Controller 实际观察到的验证证据。普通 assistant 文本或模型自行宣称完成不得构成成功。

本阶段不实现 CLI、活动上下文裁剪、事件日志、会话恢复、Plan-only 模式、真实 API 场景或系统级沙箱，也不改变 DeepSeekProvider、顺序工具执行和内部类型隔离边界。

## 2. 组件边界

### 2.1 AgentStateMachine

`AgentStateMachine` 只维护当前 `AgentPhase`，根据显式转换表接受或拒绝 `transition_to()`。非法转换抛出 `InvalidTransition`，且不得改变当前阶段。Controller 负责把有效阶段同步回 `SessionState.phase`。

允许的任务内转换为：

```text
INITIALIZING -> PLANNING
PLANNING -> EXECUTING
EXECUTING -> VERIFYING
VERIFYING -> COMPLETED
VERIFYING -> EXECUTING
任意活动状态 -> FAILED
任意活动状态 -> CANCELLED
```

`INITIALIZING`、`PLANNING`、`EXECUTING` 和 `VERIFYING` 是活动状态。`COMPLETED`、`FAILED` 和 `CANCELLED` 是终态，不允许通过普通状态转换重新进入活动状态。新的用户任务由 Controller 建立新的任务生命周期，而不是从旧终态直接跳转。

### 2.2 PlanManager

`PlanManager` 管理 `SessionState.current_plan`，`update(items)` 接收完整计划快照。它先构造并校验整个候选计划，全部通过后才一次性替换当前计划，并保存不可变快照到内存变更历史；任一项非法时原计划和历史均保持不变。

候选计划必须非空，ID 必须非空且唯一，状态必须属于 `pending`、`in_progress`、`completed`、`blocked`，同时最多一个项目为 `in_progress`。已存在 ID 的状态转换规则为：

| 原状态 | 允许的新状态 |
|---|---|
| `pending` | `pending`、`in_progress`、`blocked` |
| `in_progress` | `pending`、`in_progress`、`completed`、`blocked` |
| `blocked` | `pending`、`in_progress`、`blocked` |
| `completed` | `in_progress`、`completed` |

因此不能从 `pending` 或 `blocked` 直接跳到 `completed`，新 ID 也不能以 `completed` 作为初始状态；验证失败时可以把已完成项目重新置为 `in_progress`。同 ID 的描述和验证方式可以随完整计划修订，但 ID 仍代表同一计划项。新 ID 可以在后续快照中加入；删除 `pending`、`in_progress` 或 `blocked` 的既有 ID 会被拒绝，只有已完成项目可以从后续快照移除。

### 2.3 控制工具

`UpdatePlanTool` 和 `FinishTaskTool` 仍遵循现有 `ToolSpec`、Schema 校验、`ToolOutcome` 和 `ToolResult` 边界。Controller 在构造任务运行时把它们注册到现有 Runtime；文件和 Bash 工具实现无需依赖计划或终止组件。

`update_plan` 接收 `items` 数组，每项包含 `id`、`description`、`status` 和 `verification`。Schema 校验器最小扩展为递归支持 `object`、`array` 和 `enum`；不引入第三方 JSON Schema 库。

`finish_task` 必须接收：

- `summary`：非空完成摘要；
- `verification`：非空验证说明；
- `limitations`：限制说明字符串，可以为空，但字段必须存在。

`FinishTaskTool` 只规范化完成请求，不决定成功。Controller 把请求交给 `TerminationPolicy`；拒绝时用 `completion_requirements_not_met` 的结构化工具错误反馈给模型，接受时才产生成功报告。

### 2.4 TerminationPolicy

`TerminationPolicy` 集中保存当前任务的起始时间、连续错误数、重复动作计数和验证证据，并返回不可变 `TerminationDecision`。阈值和单调时钟可注入，以便确定性测试；默认总超时为 300 秒，连续错误阈值和重复动作阈值均为 3，最大模型轮数继续使用 Controller 现有的默认值 20。

它只把以下当前任务工具结果记为实际验证证据：

- 成功的 `run_command`，且未超时、`exit_code == 0`；
- 成功的 `list_directory`、`read_file` 或 `search_text`。

写入、替换、计划更新、完成请求、普通 assistant 文本、失败工具和非零或超时命令均不算证据。成功写入或替换会清空此前证据，后续失败、非零或超时的验证尝试也会使旧证据失效。`finish_task.verification` 是人类可读说明，不能替代实际证据。

正式成功要求：计划非空、全部项目为 `completed`、`summary` 和 `verification` 非空，并且当前任务至少有一项实际验证证据。不满足时继续执行，而不是终止为成功。

非成功终止原因包括 `user_cancelled`、`context_exhausted`、`total_timeout`、`consecutive_errors`、`repeated_action`、`max_iterations`、`model_failure`、`internal_error` 和 `assistant_response`。在同一检查点同时满足多个条件时，顺序为：用户取消、上下文耗尽、总超时、连续错误、重复动作、最大轮数。模型和内部异常在捕获时立即映射为对应原因。

连续错误按连续失败的 `ToolResult` 计数，任一成功工具结果清零。重复动作按工具名与规范化 JSON 参数组成的签名计数，连续出现相同签名达到阈值时终止；不同动作会重置该计数。上下文耗尽通过 `SessionState.context_statistics["exhausted"] is True` 表达，供 Task 6 的 ContextManager 设置。

### 2.5 AgentController

Controller 仍是唯一主编排器。任务流程为：

1. 初始化任务级 PlanManager、状态机和终止策略，进入 `PLANNING`；
2. 请求模型并按响应顺序处理工具调用；
3. 在有效计划建立前拒绝非控制工具并返回 `plan_required`；
4. `update_plan` 成功建立非空计划后进入 `EXECUTING`；
5. 普通工具结果写回消息历史，同时更新错误、重复动作和验证证据；
6. `EXECUTING` 阶段的 `finish_task` 令状态进入 `VERIFYING`；拒绝则回到 `EXECUTING`，接受则进入 `COMPLETED`；若规划阶段尚无有效计划，完成请求直接被拒绝并停留在 `PLANNING`；
7. 每轮和每个工具边界检查取消、超时、上下文、错误、重复和轮数限制；
8. 捕获模型异常为 `model_failure`，捕获 Controller 未预期异常为脱敏的 `internal_error`。

同一模型响应中可以先调用 `update_plan` 再调用执行工具，因为现有多工具调用严格顺序执行；反向顺序中的执行工具仍会被 `plan_required` 拒绝。成功的 `finish_task` 会立即停止，后续同响应工具不再执行。

`TaskReport.succeeded` 仅在终止原因为 `success` 时为真，并携带完成请求的 summary、verification 和 limitations。普通 assistant 文本保留为 `assistant_response` 非成功停止，不能隐式补全计划或验证。

## 3. 错误处理与一致性

- PlanManager 使用先校验后替换，避免半更新状态；
- 状态转换失败不修改阶段；
- 所有可预期的计划、参数和完成条件错误通过结构化 `ToolResult` 返回；
- ToolRuntime 继续隐藏工具实现异常细节；
- Controller 的内部错误报告不包含堆栈、环境变量或凭据；
- Provider SDK 对象仍在 Provider 边界转换，不进入状态机、计划或终止组件；
- 终止策略的任务级计数和证据暂不持久化，Task 6 再通过事件和上下文组件记录。

## 4. TDD 与验证设计

实施分为三个红绿循环：

1. `tests/unit/test_plan_manager.py` 先覆盖阶段非法转换、计划 ID、状态转换、单一 `in_progress` 和原子性；
2. `tests/unit/test_termination.py` 先覆盖完成条件、验证证据和每种终止原因；
3. `tests/integration/test_agent_loop.py` 增加 Task 5 节点，覆盖先规划后执行、无计划拒绝、完成拒绝、正式成功、普通文本非成功和关键终止原因。

默认只运行不联网、不调用真实 API、不修改业务数据且预计一分钟内完成的检查：新增单元测试文件、明确的 Task 5 集成测试节点、受影响文件 Ruff、`compileall`、`git diff --check`、凭据和意外生成物检查。完整集成目录、端到端、覆盖率、依赖安装和真实 API 测试均不在本阶段默认授权内。

## 5. 文件范围

主要新增或修改：

- `src/coding_agent/agent/state.py`
- `src/coding_agent/agent/termination.py`
- `src/coding_agent/planning/manager.py`
- `src/coding_agent/tools/control.py`
- `src/coding_agent/tools/registry.py`
- `src/coding_agent/agent/controller.py`
- `tests/unit/test_plan_manager.py`
- `tests/unit/test_termination.py`
- `tests/unit/test_tool_registry.py`
- `tests/integration/test_agent_loop.py`
- `README.md`
- `docs/ARCHITECTURE.md`
- `docs/REQUIREMENTS.md`
- `docs/DEVELOPMENT.md`
- `docs/TESTING.md`
- `docs/PROJECT_STATE.md`

只有实际接口需要时才修改内部类型或包导出文件，不进行无关重构。

## 6. 验收条件

- 所有任务先进入规划阶段，有效计划建立前不能执行普通工具；
- Agent 状态机拒绝非法转换且保持原状态；
- PlanManager 原子校验完整计划并执行已确认的状态规则；
- `update_plan` 和 `finish_task` 通过统一工具 Schema 暴露；
- `finish_task` 缺少已完成计划或实际验证证据时被结构化拒绝；
- 只有 TerminationPolicy 接受的 `finish_task` 产生正式成功；
- 所有指定终止原因具有独立、确定性的测试；
- DeepSeekProvider、ToolRuntime 和内部类型边界保持清晰；
- 文档状态与实际代码和验证证据一致；
- 未经用户明确授权不执行重型测试、commit 或 push。

## 7. 自审与维护

本文已完成完整性自审；状态规则、证据来源、终止优先级和测试边界均有唯一解释。实现时若发现现有代码与本文冲突，应先报告并修订设计，不得静默选择。状态、工具参数、完成证据、终止原因或组件依赖发生变化时，必须同步更新本文和对应权威文档。
