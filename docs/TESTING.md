# CodingAgent 测试策略

## 文档上下文

- 项目：CodingAgent
- 用途：定义测试层级、关键场景、证据要求和测试执行审批
- 适用范围：核心控制逻辑、模型适配器、本地工具、CLI、迭代二 TUI/恢复和最终演示
- 当前状态：迭代一基线和迭代二 Task 9 至 Task 15 离线场景已实现；本轮全面与真实 API 结果以项目状态为准
- 最后核对日期：2026-08-30
- 权威内容：测试分类、核心场景和轻重测试判定

## 1. 测试目标

测试重点不是单纯提高覆盖率，而是证明题目要求的关键逻辑由项目控制且在错误情况下可预测。测试默认使用 FakeModelProvider 和临时工作区，不访问网络，不依赖真实 API Key。

## 2. 测试层级

### 2.1 单元测试

验证独立组件和边界行为：

- 内部消息与响应类型转换；
- DeepSeek 响应解析；
- 工具参数校验；
- 路径规范化和工作区越界；
- 精确文本替换次数；
- 命令超时、退出码和输出截断；
- 复合命令的未处理失败、管道失败和显式条件恢复；
- 计划状态转换；
- 上下文选择和裁剪；
- 最大轮数、连续错误和重复调用；
- `finish_task` 完成条件。
- 流式文本、reasoning、多工具参数和 usage 聚合；
- 项目/会话类型、journal 序号、原子快照与损坏恢复；
- 权限模式、计划结构版本、InteractionRequest 和 CancellationToken；
- TUI view model reducer。

单个模块的少量单元测试通常属于轻量检查。

### 2.2 集成测试

使用预设的 FakeModelProvider 响应序列，验证 Controller、上下文、计划和工具运行时协作。例如：

```text
user request
  -> update_plan
  -> read_file
  -> replace_text
  -> run_command returns failing test
  -> replace_text
  -> run_command returns success
  -> finish_task
```

完整集成测试属于较重测试，执行前必须获得用户确认。

迭代二开发中可以逐个运行明确的 FakeProvider 集成节点；运行整个 `tests/integration` 目录仍属于较重测试。新的核心闭环必须覆盖流式计划、用户批准、修改、失败验证、修复、完成、退出和恢复，以及流中断和持久化歧义两个失败场景。

### 2.3 API 契约测试

使用真实 DeepSeek API 验证：

- 普通消息请求；
- 工具调用响应；
- 工具结果回传后的下一轮请求；
- `update_plan` 嵌套计划参数；
- `finish_task` 的 summary、verification 和 limitations 参数；
- finish reason、usage 和错误格式；
- 日志不包含 API Key。

此类测试必须显式选择、需要真实环境变量、会联网并可能产生费用。pytest 默认选项包含 `-m "not contract"`；只有用户事先授权后，才使用 `pytest tests/contract/test_deepseek_api.py -q -m contract` 显式覆盖默认选择。

### 2.4 端到端测试

在隔离的演示项目副本中运行真实 CLI 和模型，验证 Agent 完成真实编程任务。当前按用户决定只维护 `tests/fixtures/demo_projects/happy_path` 一个不可变基线，并用不同任务提示覆盖正常成功、首次验证失败后修正、连续双任务和真实 CLI。每次运行由 `prepare_demo_project()` 创建新的 `tests/.demo_runs/` 副本并保留现场；完整端到端测试属于较重测试。

### 2.5 TUI 无头测试

Textual Pilot 测试覆盖会话选择、流式文本、工具展开、权限允许/拒绝、计划审批、ask_user、Ctrl+C、窄终端布局和安全关闭。优先断言 view model、控件状态和 ApplicationRunner 结果，只对少量稳定界面使用整屏快照，避免样式微调造成大面积脆弱失败。安装 Textual 或运行预计超过轻量边界的完整 TUI 组合前必须获得用户授权。

### 2.6 持久化故障注入

使用临时状态根模拟 JSONL 尾部半行、中间损坏、序号缺失、快照原子替换失败、工具执行后结果写入失败和 journal 不可写。测试必须证明：修改前关键事实无法落盘则不执行；工具已经产生副作用但结果无法落盘时停止为 `persistence_ambiguous`；恢复后不自动重跑不明确工具。

## 3. 核心测试矩阵

| 场景 ID | 对应需求 | 初始条件 | 预期结果 | 状态 |
|---|---|---|---|---|
| UT-001 | REQ-005 | 普通 assistant 文本 | 转换为内部 Message，保留 finish reason | 已通过 |
| UT-002 | REQ-005/006 | tool arguments 为非法 JSON 或非对象 JSON | 不执行工具，返回不可重试的 `invalid_response` | 已通过 |
| UT-003 | REQ-006/007 | 模型请求未知工具 | Registry 拒绝并列出合法工具 | 已通过 |
| UT-004 | REQ-010 | 路径包含 `../` | 文件操作被拒绝 | 已通过 |
| UT-005 | REQ-010 | 工作区内符号链接指向外部 | 文件操作被拒绝 | 已通过 |
| UT-006 | REQ-008 | `replace_text` 匹配零次 | 文件不变，返回明确错误 | 已通过 |
| UT-007 | REQ-008 | `replace_text` 匹配次数超出预期 | 文件不变，返回明确错误 | 已通过 |
| UT-008 | REQ-009 | 命令正常完成 | 返回退出码、输出和耗时 | 已通过 |
| UT-009 | REQ-009/016 | 命令超过超时 | 终止进程组并返回 timed_out | 已通过 |
| UT-010 | REQ-003 | 工具输出或活动上下文超过预算 | 上下文副本保留工具头尾、强制内容并记录 truncated/exhausted，完整历史不变 | 已通过 |
| UT-011 | REQ-012/013 | 非法计划状态转换 | Manager 拒绝转换且不破坏原状态 | 已通过 |
| UT-012 | REQ-015 | 无验证证据调用 finish_task | Controller 拒绝成功终止 | 已通过 |
| UT-013 | REQ-016 | 达到最大轮数 | 以 MAX_ITERATIONS 终止 | 已通过 |
| UT-014 | REQ-016 | 相同无进展工具调用重复达到阈值 | 以 REPEATED_ACTION 终止 | 已通过 |
| UT-015 | REQ-017/018 | 连接、限流或服务端错误后成功 | Provider 最多调用三次、递增等待且每次实际重试产生脱敏事件 | 已通过 |
| UT-016 | REQ-003 | assistant 工具调用及对应 tool 结果接近预算 | 两者作为原子交互组同时保留或省略 | 已通过 |
| UT-017 | REQ-018 | 嵌套事件含认证字段和显式敏感值 | 递归脱敏且保留 usage，sink 异常不影响主流程 | 已通过 |
| UT-018 | REQ-009 | 顺序命令或管道前段失败，或调用方用 `||` 显式恢复 | 未处理失败停止后续动作并返回非零；显式恢复仍可返回成功 | 已通过 |
| IT-001 | REQ-002/007 | FakeModel 多轮工具序列 | 工具结果进入下一轮模型上下文 | 已通过 |
| IT-002 | REQ-012/014/015/017 | 首次测试失败 | Agent 修正、再次验证并有证据完成 | FakeModel 当前通过；真实 DeepSeek 历史通过，Task 15 stream-first 复跑受远端不完整流阻断 |
| IT-003 | REQ-001/002/003/019 | 同一 CLI 依次处理两个任务 | 第二个任务可引用第一个任务摘要但不重放原始工具输出 | 已通过 |
| IT-004 | REQ-019 | `/help`、`/clear`、`/exit`、空输入、EOF 与 Ctrl+C | 命令可预测，清理保留会话 ID/工作区，输入中断不创建任务 | 已通过 |
| IT-005 | REQ-018 | Controller 执行计划工具后由普通文本停止 | 生命周期事件顺序、模型耗时、工具 metadata 和终止原因可观察 | 已通过 |
| IT-006 | REQ-001 至 REQ-019 | `REQUIREMENTS.md` 中存在必须需求 | 每项都有现存组件、正常路径和失败或边界路径测试引用 | 已通过 |
| CT-001 | REQ-004/005 | 有效 DeepSeek API Key | 接口返回可解析普通消息 | 已通过 |
| CT-002 | REQ-004/005 | 模型获得一个简单工具 Schema | 返回可校验 tool call | 已通过 |
| CT-003 | REQ-005/007 | 回传 assistant tool call 和对应 tool result | 下一轮返回最终文本且不重复调用工具 | 已通过 |
| CT-004 | REQ-012/013 | 模型获得 `update_plan` 嵌套 Schema | 返回完整且可解析的计划项参数 | 已通过 |
| CT-005 | REQ-015 | 模型获得 `finish_task` Schema | 返回三个完整报告字段 | 已通过 |
| E2E-001 | REQ-012/014/015 | 演示项目含明确缺陷和失败测试 | Agent 规划、修改、验证并以 `finish_task` 完成 | 迭代一历史通过；Task 15 实际工作台复跑在无 finish 的远端工具流停止 |
| E2E-002 | REQ-014/017 | 要求修改前运行固定失败测试 | Agent 观察真实非零退出码、修正并成功复测 | 迭代一历史通过；Task 15 联合复跑未取得当前通过证据 |
| E2E-003 | REQ-001/002/003 | 同一 Controller 连续执行两个只读任务 | 第二个请求使用首个任务摘要且不重放旧 tool 消息 | 迭代一历史通过；Task 15 联合复跑未取得当前通过证据 |
| E2E-004 | REQ-001/018 | 从真实 `coding_agent.cli` 入口执行演示任务 | CLI 正式成功且 stdout/stderr 不含真实 API Key | 迭代一历史通过；Task 15 plain CLI 复跑安全停止且无 Key 泄漏，但未正式成功 |

Task 4 的 Provider 单元测试全部使用本地响应和异常替身，不实例化真实网络客户端。`tests/contract/test_deepseek_api.py` 只在显式选择 `contract` 标记且环境中存在 API Key 时调用真实接口。2026 年 8 月 28 日经用户授权，扩展后的五个场景在 WSL Python 3.11.16 下得到 `5 passed in 32.60s`，并在 Windows Python 3.11.9 下交叉验证为 `5 passed in 22.60s`；后续重复运行仍需单独授权。

## 4. FakeModelProvider 设计要求

FakeModelProvider 必须按测试提供的响应队列逐次返回结果，并保存收到的请求，以便断言上下文。它不能调用网络，也不能通过字符串猜测任务后临时生成答案。测试应显式定义每轮 `ModelResponse`，使失败可以重复。

当前测试还验证请求为深拷贝快照、响应队列耗尽产生明确模型错误，以及单个响应中的多个工具调用严格按顺序执行。普通 assistant 文本只产生非成功的 `assistant_response`，不作为正式完成证据。

`tests/integration/test_failure_recovery.py` 使用真实临时工作区和默认本地工具运行时，预设“计划、读取、首次修改、退出码 1、再次修改、退出码 0、计划完成、`finish_task`”八轮响应，并断言最终文件、计划状态和任务摘要证据。`tests/integration/test_requirement_matrix.py` 从需求文档提取所有必须项，校验组件路径和测试函数引用，防止需求或测试重命名后追踪关系静默失效。

Task 5 单元测试覆盖阶段非法转换、计划快照原子性、ID 唯一、状态迁移、单一 `in_progress`、控制工具 Schema、完成证据、修改或失败验证后的旧证据失效，以及成功、用户取消、总超时、连续错误、重复动作、上下文耗尽、最大轮数、模型失败和内部错误。Controller 定向节点覆盖无计划执行拒绝、无证据完成拒绝、实际验证后正式成功、普通文本非成功、取消和脱敏内部异常。

Task 6 单元测试覆盖 TaskSummary 严格序列化、当前任务边界、上下文优先级、确定性选择、工具协议分组、头尾截断、强制内容耗尽、事件递归脱敏、sink 失败隔离和 Provider 重试事件。Controller 与 CLI 集成节点覆盖历史摘要替代旧原始任务、成功/模型失败摘要、生命周期事件、KeyboardInterrupt 后复用会话、连续两个任务、基础命令、空输入、EOF 和输入阶段 Ctrl+C。

项目根 `.env` 加载测试覆盖认可字段过滤、进程环境优先、不修改调用方映射、成对引号规范化，以及从其他当前目录且不传 workspace 启动时仍使用 CodingAgent 根配置并把当前目录作为工作区。

2026 年 8 月 28 日经用户授权，`tests/contract/test_live_agent_e2e.py` 使用 WSL Python 3.11.16、`deepseek-v4-flash` 和真实 API 依次通过成功闭环、失败恢复、连续双任务及 CLI/日志泄漏四个节点，耗时分别为 86.80 秒、59.18 秒、38.68 秒和 121.14 秒。失败恢复首次尝试揭示复合 Shell 命令的尾部 `echo` 会掩盖 pytest 退出码；该现场被保留用于诊断，随后增加的严格 Bash 行为测试覆盖顺序命令与管道失败，通用实现不再依赖任务提示规避。完整 `tests/integration` 和全量覆盖率的最新结果记录在 `docs/PROJECT_STATE.md`。

Task 8 离线质量门禁使用 WSL Python 3.11.16：`ruff format --check .` 和 `ruff check .` 通过；默认 pytest 为 `200 passed, 9 deselected in 27.12s`；覆盖率复跑为 `200 passed, 9 deselected in 21.71s`，总覆盖率 91%。九个 deselected 节点是需另行授权、联网并可能产生费用的 contract，不计作离线失败。

2026 年 8 月 30 日经用户授权完成 Task 15 全面验证。默认全量 pytest 使用 WSL Python 3.11.16，结果为 `398 passed, 12 deselected in 45.19s`；覆盖率复跑为 `398 passed, 12 deselected in 48.25s`，总覆盖率 88%。全仓 formatter 为 `115 files already formatted`，Ruff 为 `All checks passed!`，compileall 与差异检查退出码为 0。

同日真实 `deepseek-v4-flash` 联合运行 12 个 contract/E2E：首轮为 `3 passed, 9 failed`，据真实 SDK chunk 补充续块 `type=None` 回归并最小修复后为 `8 passed, 4 failed in 112.21s`。通过项覆盖文本流、thinking/reasoning 回放、简单与嵌套工具参数、`finish_task` 和工具结果回传；4 个失败项当时仍使用迭代一 legacy Controller，不能都归因为远端流。后续把 E2E 迁移到实际 PermissionGate/ApplicationRunner/InteractionBroker/SessionStore，并为生产上下文加入固定工作流约束；当时成功闭环和 plain CLI 的迁移后代表复跑仍观察到工具参数流失败，核心安全停止且没有执行半成品。

不完整流恢复采用快速、小范围回归：6 个新增或调整节点先得到 `6 failed`，最小实现后为 `6 passed in 0.42s`；WSL Python 3.11 最终运行 assembler、Controller、TUI reducer、plain CLI 和需求矩阵为 `49 passed in 4.54s`，受影响 9 文件 Ruff 与格式检查通过，compileall 退出码为 0。该离线复核本身只能证明重试边界的确定性行为，随后真实代表节点的结果另记如下。

随后经用户单独授权复跑迁移后的真实成功闭环，结果为 `1 failed in 52.84s`。原始 SSE 诊断最终确认失败帧是工具 JSON 参数中的单个空格，而事件构造错误地以 `strip()` 判空；它不是非法 SDK 对象或厂商字段。三类增量现只拒绝真正的空字符串，并由单元测试覆盖空格、换行和制表符往返。修复后的完整生产 Agent 探针连续 13 次真实模型调用成功，完成 16 次工具调用、4 次计划更新和正式 `finish_task`，最终隔离项目测试为 `3 passed in 0.15s`；全部响应都有 finish、usage 和 `[DONE]`，零 parser/model failure。模型可见的 `update_plan` 提示与 Schema 也已对齐现有严格状态迁移，包括 blocked 的恢复和 completed 的重开规则，避免模型因非法跳转或多个 `in_progress` 反复被拒。

2026 年 8 月 31 日正式 plain CLI 代表节点使用显式 `-m contract` 运行，结果为 `1 passed in 43.58s`。该节点真实启动 `python -m coding_agent.cli`，完成只读任务、计划审批和 `finish_task`，断言无 `Task stopped`、无内部事件泄漏、无 API Key 泄漏且受保护文件不变。失败恢复和连续双任务两个专门 E2E 尚未在 P0 修复后复跑，因此不以代表节点替代其独立证据。

## 5. 迭代二测试矩阵

下表中的“已通过”表示对应离线测试节点已实际运行；真实 DeepSeek 和人工终端验证单独记录，不由离线替身推断：

| 场景 ID | 对应需求 | 预期证据 | 状态 |
|---|---|---|---|
| I2-UT-001 | REQ-023/024 | 文本、reasoning、交错多工具和 usage 聚合为唯一 ModelResponse | 已通过：Task 10 |
| I2-UT-002 | REQ-023/028 | 流中断或取消不提交半成品 assistant 消息，不执行部分工具调用 | 已通过：Task 10、Task 15 |
| I2-UT-003 | REQ-021/025 | 同项目多会话隔离，快照+journal 可恢复，跨项目 resume 被拒绝 | 已通过：Task 11、Task 15 |
| I2-UT-004 | REQ-025 | 尾部损坏可忽略，中间损坏显式失败，持久化歧义不自动重跑 | 已通过：Task 11、Task 15 |
| I2-UT-005 | REQ-020/026 | 三种权限模式、计划版本审批和结构变化撤销批准 | 已通过：Task 12 |
| I2-UT-006 | REQ-027 | ask_user/权限/计划请求持久化并在恢复后继续等待 | 已通过：Task 12 |
| I2-UT-007 | REQ-028 | CancellationToken 终止模型流和 Shell 进程组，保留部分有界输出 | 已通过：Task 13 |
| I2-IT-001 | REQ-020 至 REQ-030 | 创建会话、流式计划、批准、修改、失败验证、修复、成功验证、完成与恢复保持一致 | 已通过：Task 15 |
| I2-IT-002 | REQ-021/025/028 | 流中断与持久化故障恢复均无不明确重复副作用 | 已通过：Task 15 |

`tests/integration/test_iteration2_workbench.py` 提供 Task 15 的五个确定性闭环；`tests/integration/test_requirement_matrix.py` 为 REQ-001 至 REQ-030 提供现存组件、正常路径和失败路径引用。自动矩阵校验引用存在，不替代实际 pytest 运行记录。

## 6. 轻量与较重测试

轻量检查同时满足：不联网、不使用真实 API、不修改业务数据、预计约 1 分钟内完成。针对单个模块或单个测试文件运行 pytest 通常属于轻量。

以下属于较重测试，必须先向用户说明并获得确认：

- 全部集成或端到端测试；
- 全量测试套件及覆盖率；
- 真实 DeepSeek API 契约测试；
- 修改演示项目副本或预计超过约 1 至 2 分钟的命令；
- 安装依赖。

获批请求必须写明命令、预计耗时、联网和费用情况、文件影响。

## 7. 验证证据

测试报告必须记录实际命令、执行时间、退出码和通过/失败数量。不得用“应该通过”替代执行结果。真实 API 测试还应记录模型名和接口结果类型，但不得记录 Key、完整认证头或敏感请求内容。

最终视频演示应选择稳定、简短、可观察的任务。视频中的测试通过只能证明该次演示结果，不能替代完整测试记录。

## 8. 验证与维护

新增工具、状态、流式事件、持久化格式、权限类型或上下文策略时，必须为对应风险补充测试场景并更新矩阵。某项需求标记“已实现”前，应确认至少一个相关测试已实际运行。测试路径或命令变化时同步更新本文、`docs/ITERATION_2.md` 和 `docs/PROJECT_STATE.md`。
