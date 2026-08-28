# CodingAgent 当前项目状态

## 文档上下文

- 项目：CodingAgent
- 用途：为用户和新的 AI 会话提供唯一、最新的实施状态与交接信息
- 适用范围：当前分支、已完成工作、验证记录、风险和下一步
- 当前状态：活动文档
- 最后更新时间：2026-08-28
- 权威内容：实际进度；计划安排以 `docs/ROADMAP.md` 为准

## 当前里程碑

第四阶段“规划状态机与可靠终止”已经完成实现并通过最终轻量验证。项目现已具备原子计划更新、显式阶段转换、`update_plan`、`finish_task`、实际验证证据检查，以及成功、取消、轮数、总超时、连续错误、重复动作、上下文耗尽、模型失败和内部错误等终止判断。当前产物仍是 Python 核心库：活动上下文管理、持续 CLI 和事件日志尚未实现。

## 当前仓库状态

- 主要分支：`main`
- 远程跟踪：`origin/main`
- 当前交付基线：Task 5 规划执行验证状态机、可靠终止、控制工具、单元/定向集成测试及同步文档；
- 提交哈希、工作区清洁度和远程同步状态属于易变运行信息，交接时分别以 `git log -1` 和 `git status --short --branch` 的实时结果为准，本文不复制可能在提交或 push 后立即失效的值。

## 已确认的关键决定

- Python 3.11 及以上、CLI、Linux-first；
- 默认 DeepSeek API，通过 Provider 接口隔离厂商协议；
- DeepSeek 默认 Base URL 为 `https://api.deepseek.com`，默认模型为 `deepseek-v4-flash`，均可通过环境变量覆盖；
- 当前工具调用固定使用非思考模式，等内部消息类型可保存并回传 `reasoning_content` 后再评估思考模式；
- 分层单 Agent 状态机；
- 通用“规划、执行、验证”工作流；
- 工程可靠性是核心能力；
- 工作区限制、命令超时、输出限制和危险操作控制；
- 第一轮支持进程内持续会话；
- Plan 模式和退出后会话恢复作为增量功能；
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
- 已实现 `run_command`，固定 Bash 工作目录、独立进程组、持续排空有界输出，并在超时后终止整个进程组；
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

## 尚未开始

- 活动上下文管理和结构化事件日志；
- CLI 与持续交互会话；
- 上下文、CLI 等后续单元测试，以及端到端测试；
- 演示项目、视频和最终 `README.txt`。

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

## 尚未运行的较重测试

经用户授权已在早期阶段运行过当时的完整 `tests/integration/test_agent_loop.py` 并安装 OpenAI 客户端依赖；本阶段运行当前文件中的 9 个明确 Task 5/回归节点，并在 WSL 和 Windows 分别运行扩展后的五个真实 DeepSeek API 契约测试。没有重新运行完整集成文件，也没有运行全量集成目录、端到端或全量覆盖率测试；本阶段未安装依赖，两轮成功契约测试各包含六次短模型请求，另一次因旧代理环境中断的 WSL 尝试可能产生额外请求和少量 API 费用。

## 已知风险

- 开发周期短，必须优先完成可运行闭环；
- WSL 系统默认 Python 仍为 3.8.10，项目验证必须显式使用 uv 管理的 Python 3.11 或仓库 `.venv`；
- WSL 中原有 GitLab APT 软件源签名已过期，未来执行 `apt-get update` 会出现警告，但不影响当前 uv 环境；
- DeepSeek 普通文本和单次工具调用已通过真实契约测试；多工具调用、错误响应和重试行为仍只由本地替身覆盖；
- 当前 DeepSeekProvider 显式关闭思考模式，不保存 `reasoning_content`；
- Bash 子进程不是完整沙箱，必须准确说明安全边界；
- CommandPolicy 只识别明确危险模式，未识别 Shell 命令理论上仍可访问工作区外资源；
- 当前验证证据按工具类型和结构化结果识别，并不解析任意命令语义；退出码为 0 只能证明该命令成功执行，不能单独证明任务逻辑正确；
- 用户取消在模型调用和工具边界检查，当前同步 Provider 调用期间不能抢占正在进行的网络请求；
- 上下文估算不是厂商精确 token 计算；
- 视频演示存在模型输出波动，需要提前固定简短场景并演练。

## 未决事项

- 任何较重测试、commit 或 push 都需要届时单独授权；
- 后续重复运行或扩展真实 DeepSeek 契约测试仍需要有效 Key、联网和少量费用，执行前需再次单独授权。

## 下一项具体任务

按 `docs/ROADMAP.md` Task 6 实现活动上下文管理、持续 CLI 与结构化事件日志，并保持完整集成测试、commit 和 push 分别审批。

## 更新规则

每次开发任务结束、里程碑变化、测试执行、用户决策或 Git 状态发生重要变化时更新本文。不得提前把计划项写成已完成；每项验证必须包含实际命令和结果。
