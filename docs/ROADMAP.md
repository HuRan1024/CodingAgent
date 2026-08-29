# CodingAgent Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Use subagent-driven development only when the user explicitly requests subagents. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 2026 年 9 月 2 日截止前实现并交付一个 Linux-first、Python CLI、DeepSeek 默认的编程智能体，完整覆盖题目要求的上下文、工具、解析、终止和错误处理逻辑。

**Architecture:** 采用分层单 Agent 状态机。AgentController 编排 ModelProvider、ConversationManager、PlanManager、ToolRuntime 和 TerminationPolicy，通过项目自有的可序列化类型通信；用户可见流程为规划、执行、验证，底层以工作区护栏和验证证据保证可靠性。

**Tech Stack:** Python 3.11+、WSL2/Ubuntu 或原生 Linux、OpenAI Python API 客户端、pytest、pytest-cov、Ruff。

**Spec:** `docs/ARCHITECTURE.md`

**执行状态（2026-08-29）：** Task 1 至 Task 7 已完成实现与对应验证，Task 8 的离线质量门禁已通过；尚未完成干净环境安装复核、功能冻结、最终 `README.txt`、演示视频、最终提交推送和 ZIP 检查。实际验证结果、工作区状态与下一步仍以 `docs/PROJECT_STATE.md` 为准。

## Global Constraints

- 不得使用任何 Agent 框架或服务端托管的代码执行、文件工具。
- DeepSeek 是默认 Provider，但模型名、Base URL 和 API Key 必须可配置。
- API Key 只能来自环境变量或未入库配置，不得进入仓库、日志或视频。
- 第一版正式支持 Linux/WSL 和 Bash，不承诺 Windows 原生兼容。
- 文件工具必须限制在工作区；Bash 命令必须具有超时和输出上限。
- 第一版必须实现规划、执行、验证通用工作流。
- `--plan-only` 和退出后会话恢复属于增量功能，核心稳定后最多选择一项。
- 较重测试、真实 API 测试、依赖安装均需事先获得用户确认。
- 每一次 Git commit 和每一次 Git push 均需分别获得用户确认。
- 不得重写已推送历史；2026 年 9 月 2 日 24:00（北京时间）之后不得推送。

---

## 1. 文件结构映射

计划创建或修改的主要文件如下：

```text
pyproject.toml                         项目元数据、依赖、CLI 入口和工具配置
.env.example                          仅含假值的环境变量示例
src/coding_agent/cli.py               持续交互 CLI
src/coding_agent/config.py            环境变量与运行配置
src/coding_agent/session.py           可序列化 SessionState
src/coding_agent/agent/controller.py  Agent 主循环
src/coding_agent/agent/state.py       阶段和状态转换
src/coding_agent/agent/termination.py 终止策略
src/coding_agent/models/base.py       ModelProvider 协议
src/coding_agent/models/types.py      Message、ToolCall、ModelResponse 等内部类型
src/coding_agent/models/fake.py       测试用确定性 Provider
src/coding_agent/models/deepseek.py   DeepSeek API 适配器
src/coding_agent/context/manager.py   活动上下文构造和裁剪
src/coding_agent/planning/manager.py  结构化计划管理
src/coding_agent/tools/base.py        Tool 协议和 ToolResult
src/coding_agent/tools/registry.py    Schema、校验和分发
src/coding_agent/tools/policy.py      路径与风险策略
src/coding_agent/tools/files.py       文件工具
src/coding_agent/tools/shell.py       Bash 命令工具
src/coding_agent/tools/control.py     update_plan 和 finish_task
src/coding_agent/observability/events.py 结构化事件
tests/unit/                           组件测试
tests/integration/                    FakeModel 闭环测试
tests/contract/                       显式选择的真实 API 测试
tests/fixtures/demo_projects/happy_path/  不可变演示项目黄金基线
```

## 2. 每日里程碑

| 日期 | 主目标 | 完成门槛 |
|---|---|---|
| 8 月 27 日 | 工程骨架和内部类型 | 基础测试能够导入包并验证数据类型 |
| 8 月 28 日 | 工具运行时和安全边界 | FakeModel 可在临时工作区安全调用文件和命令工具 |
| 8 月 29 日 | DeepSeek 与持续 CLI | 经授权后跑通一次真实 tool-calling 契约测试 |
| 8 月 30 日 | 规划、执行、验证 | 无验证证据的完成请求会被拒绝 |
| 8 月 31 日 | 上下文和可靠性加固 | 题目点名的五项逻辑均有实现和测试落点 |
| 9 月 1 日 | 演示候选与冻结 | 经授权完成集成、端到端和交付演练 |
| 9 月 2 日 | 视频和提交物 | 18:00 前冻结仓库，21:00 前完成首次正式提交 |

每日按约 8 至 10 小时核心工作量安排，额外时间只用于排除阻塞和经授权的较重验证。

## 3. 需求到任务追踪

| 需求 | 实施任务 | 主要证据 |
|---|---|---|
| REQ-001、REQ-019 | Task 6 | 持续 CLI 与 `/help`、`/clear`、`/exit` 集成测试 |
| REQ-002、REQ-003 | Task 1、Task 6 | SessionState 往返测试、上下文保留与裁剪测试 |
| REQ-004、REQ-005 | Task 4 | DeepSeek Provider 单元测试和获批后的契约测试 |
| REQ-006、REQ-007 | Task 2、Task 4 | 未知工具、非法参数和响应解析测试 |
| REQ-008 | Task 3 | 文件工具正常、零匹配、多匹配和路径错误测试 |
| REQ-009 | Task 3 | 命令退出码、超时、进程组和输出截断测试 |
| REQ-010、REQ-011 | Task 3 | `..`、绝对路径、符号链接和危险命令策略测试 |
| REQ-012、REQ-013 | Task 5 | 计划创建、状态转换和非法更新测试 |
| REQ-014、REQ-015 | Task 5、Task 7 | 失败后修复集成场景和完成证据检查 |
| REQ-016 | Task 5 | 每种终止原因的独立单元测试 |
| REQ-017 | Task 2 至 Task 5 | Provider、解析、权限、工具和命令错误测试 |
| REQ-018 | Task 6 | 事件字段和凭据脱敏测试 |
| REQ-020 至 REQ-022 | 增量准入 | 核心稳定后最多选择一项，不属于第一轮完成门槛 |
| NFR-001 至 NFR-010 | Task 1 至 Task 8 | 平台、依赖、测试、安全、文档与 Git 审批检查 |
| DEL-001 至 DEL-005 | Task 8 | 公开仓库、README.txt、视频、ZIP 和截止时间核对 |

---

### Task 1: Python 工程基础与内部类型

**Files:**
- Create: `pyproject.toml`
- Create: `.env.example`
- Modify: `.gitignore`
- Create: `src/coding_agent/__init__.py`
- Create: `src/coding_agent/models/__init__.py`
- Create: `src/coding_agent/models/types.py`
- Create: `src/coding_agent/tools/__init__.py`
- Create: `src/coding_agent/tools/base.py`
- Create: `src/coding_agent/session.py`
- Create: `tests/unit/test_types.py`

**Interfaces:**
- Consumes: `docs/REQUIREMENTS.md` 和 `docs/ARCHITECTURE.md` 中的数据模型约束。
- Produces: `MessageRole`、`PlanStatus`、`AgentPhase`、`Message`、`ToolCall`、`UsageInfo`、`ModelResponse`、`ToolError`、`ToolResult`、`PlanItem`、`SessionState` 及其严格的 `to_dict()` / `from_dict()` 边界。

- [x] **Step 1: 写内部类型的失败测试**

```python
def test_session_state_round_trip_preserves_messages():
    state = SessionState.new(workspace_root="/tmp/project")
    state.messages.append(Message(role="user", content="fix the bug"))
    restored = SessionState.from_dict(state.to_dict())
    assert restored == state
```

- [x] **Step 2: 运行针对性测试并确认因模块尚不存在而失败**

Run: `pytest tests/unit/test_types.py -q`

Expected: FAIL，原因是 `coding_agent` 类型尚未定义，而不是测试收集配置错误。

- [x] **Step 3: 创建项目元数据和包入口**

```toml
[project]
name = "coding-agent"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = []
```

第一阶段不声明尚不可用的 CLI 入口，也不提前加入 OpenAI 客户端；分别在 Task 6 和 Task 4 实际实现对应功能时添加。

- [x] **Step 4: 实现可序列化领域类型**

```python
@dataclass(slots=True)
class Message:
    role: Literal["system", "user", "assistant", "tool"]
    content: str | None
    tool_call_id: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)


@dataclass(slots=True)
class SessionState:
    session_id: str
    workspace_root: str
    messages: list[Message] = field(default_factory=list)
    task_summaries: list[dict[str, object]] = field(default_factory=list)
    current_plan: list[PlanItem] = field(default_factory=list)
    phase: AgentPhase = AgentPhase.INITIALIZING
    iteration_count: int = 0
    consecutive_error_count: int = 0
```

- [x] **Step 5: 运行轻量测试和受影响文件 Ruff 检查**

Run: `pytest tests/unit/test_types.py -q`

Run: `ruff check src/coding_agent/models/types.py src/coding_agent/tools/base.py src/coding_agent/session.py tests/unit/test_types.py`

Expected: 测试通过且 Ruff 无错误。

- [x] **Step 6: 更新状态并请求 commit 授权**

更新 `docs/PROJECT_STATE.md`，汇报差异和测试结果。只有用户明确批准后，才执行建议提交：

```bash
git add pyproject.toml .env.example src tests/unit/test_types.py docs/PROJECT_STATE.md
git commit -m "初始化 Python 工程骨架与内部类型"
```

提交后另行请求 push 授权。

---

### Task 2: FakeModel 与最小 Agent 闭环

**Files:**
- Create: `src/coding_agent/models/base.py`
- Create: `src/coding_agent/models/fake.py`
- Create: `src/coding_agent/tools/registry.py`
- Create: `src/coding_agent/agent/controller.py`
- Create: `tests/unit/test_fake_provider.py`
- Create: `tests/unit/test_tool_registry.py`
- Create: `tests/integration/test_agent_loop.py`

**Interfaces:**
- Consumes: Task 1 的 `Message`、`ModelResponse`、`ToolCall`、`ToolResult` 和 `SessionState`。
- Produces: `ModelProvider.complete(messages, tools) -> ModelResponse`、`ToolRegistry.register(tool)`、`ToolRuntime.execute(call) -> ToolResult`、`AgentController.run_task(task) -> TaskReport`。

- [x] **Step 1: 写 FakeModel 请求记录测试**

```python
def test_fake_provider_returns_responses_in_order():
    provider = FakeModelProvider([first_response, second_response])
    assert provider.complete([], []) == first_response
    assert provider.complete([], []) == second_response
    assert len(provider.requests) == 2
```

- [x] **Step 2: 写工具注册和未知工具失败测试**

```python
def test_registry_rejects_unknown_tool():
    runtime = ToolRuntime(ToolRegistry(), context)
    result = runtime.execute(ToolCall("1", "missing", {}))
    assert result.success is False
    assert result.error.type == "unknown_tool"
```

- [x] **Step 3: 写最小闭环集成测试**

```python
def test_agent_returns_tool_result_to_model():
    provider = FakeModelProvider([tool_call_response, text_response])
    report = AgentController(
        provider=provider,
        runtime=runtime,
        state=state,
    ).run_task("inspect project")
    assert report.stop_reason == "assistant_response"
    assert report.succeeded is False
    assert provider.requests[1].messages[-1].role == "tool"
```

- [x] **Step 4: 运行测试并确认预期失败**

Run: `pytest tests/unit/test_fake_provider.py tests/unit/test_tool_registry.py tests/integration/test_agent_loop.py -q`

Expected: FAIL，缺少 Provider、Registry 或 Controller 实现。

- [x] **Step 5: 实现最小接口和同步控制循环**

```python
class ModelProvider(Protocol):
    def complete(
        self,
        messages: Sequence[Message],
        tools: Sequence[dict[str, object]],
    ) -> ModelResponse: ...


class AgentController:
    def run_task(self, task: str) -> TaskReport:
        self.state.messages.append(Message(role="user", content=task))
        for iteration in range(1, self.max_iterations + 1):
            response = self.provider.complete(self.state.messages, self.registry.schemas())
            self.state.messages.append(response.message)
            if response.message.tool_calls:
                self._execute_calls(response.message.tool_calls)
                continue
            return TaskReport(
                stop_reason="assistant_response",
                iterations=iteration,
                final_text=response.message.content,
            )
        return TaskReport(stop_reason="max_iterations", iterations=self.max_iterations)
```

普通 assistant 文本只停止当前最小循环，不表示任务成功；正式成功必须等待 Task 5 的 `finish_task` 与验证证据校验。

- [x] **Step 6: 运行轻量测试和 Ruff 检查**

Run: `pytest tests/unit/test_fake_provider.py tests/unit/test_tool_registry.py tests/integration/test_agent_loop.py -q`

Run: `ruff check src/coding_agent/models src/coding_agent/tools/registry.py src/coding_agent/agent/controller.py tests/unit/test_tool_registry.py tests/integration/test_agent_loop.py`

- [x] **Step 7: 更新状态并请求 commit 授权**

建议提交信息：`实现确定性 FakeModel 与最小工具调用闭环`。提交和后续 push 必须分别获得用户确认。

---

### Task 3: 文件、路径和 Bash 工具运行时

**Files:**
- Create: `src/coding_agent/tools/policy.py`
- Create: `src/coding_agent/tools/files.py`
- Create: `src/coding_agent/tools/shell.py`
- Create: `tests/unit/test_tool_policy.py`
- Create: `tests/unit/test_file_tools.py`
- Create: `tests/unit/test_shell_tool.py`
- Modify: `src/coding_agent/tools/registry.py`
- Modify: `tests/integration/test_agent_loop.py`

**Interfaces:**
- Consumes: Task 1 的 `ToolCall` / `ToolResult`，Task 2 的 ToolRegistry。
- Produces: `WorkspacePolicy.resolve(path) -> Path`、`list_directory`、`read_file`、`search_text`、`write_file`、`replace_text`、`run_command`。

- [x] **Step 1: 写路径逃逸和符号链接测试**

```python
def test_policy_rejects_parent_escape(tmp_path):
    policy = WorkspacePolicy(tmp_path / "workspace")
    with pytest.raises(WorkspaceViolation):
        policy.resolve("../outside.txt")
```

- [x] **Step 2: 写精确替换行为测试**

```python
def test_replace_text_refuses_unexpected_match_count(tmp_path):
    target = tmp_path / "sample.py"
    target.write_text("x = 1\nx = 1\n", encoding="utf-8")
    result = replace_text(target, "x = 1", "x = 2", expected_replacements=1)
    assert result.success is False
    assert target.read_text(encoding="utf-8") == "x = 1\nx = 1\n"
```

- [x] **Step 3: 写命令退出码、超时和截断测试**

```python
def test_run_command_reports_nonzero_exit(shell_tool):
    result = shell_tool.run("python -c 'raise SystemExit(7)'")
    assert result.success is True
    assert result.data["exit_code"] == 7
```

- [x] **Step 4: 运行三个单元测试文件并确认预期失败**

Run: `pytest tests/unit/test_tool_policy.py tests/unit/test_file_tools.py tests/unit/test_shell_tool.py -q`

- [x] **Step 5: 实现路径和风险策略**

```python
class WorkspacePolicy:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve(strict=True)

    def resolve(self, relative_path: str) -> Path:
        candidate = (self.root / relative_path).resolve(strict=False)
        if not candidate.is_relative_to(self.root):
            raise WorkspaceViolation(relative_path)
        return candidate
```

- [x] **Step 6: 实现文件工具及统一结果**

每个文件工具使用 `WorkspacePolicy`，显式指定 UTF-8，限制读取大小；`replace_text` 在替换次数不等于预期时不写文件。

- [x] **Step 7: 实现 Linux 进程组超时**

```python
completed = subprocess.Popen(
    ["bash", "-lc", command],
    cwd=workspace_root,
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
    text=True,
    start_new_session=True,
)
```

超时时使用 `os.killpg` 终止进程组，并在 `ToolResult.metadata` 标记 `timed_out` 和 `truncated`。

- [x] **Step 8: 运行针对性轻量测试**

Run: `pytest tests/unit/test_tool_policy.py tests/unit/test_file_tools.py tests/unit/test_shell_tool.py -q`

如完整集成测试预计超过轻量边界，先向用户请求确认再执行。

- [x] **Step 9: 更新状态并请求 commit 授权**

建议提交信息：`实现受保护的文件与 Bash 工具运行时`。提交与 push 分别审批。

---

### Task 4: DeepSeek Provider 和配置

**Files:**
- Create: `src/coding_agent/config.py`
- Create: `src/coding_agent/models/deepseek.py`
- Create: `tests/unit/test_config.py`
- Create: `tests/unit/test_deepseek_provider.py`
- Create: `tests/contract/test_deepseek_api.py`
- Modify: `.env.example`

**Interfaces:**
- Consumes: `ModelProvider`、内部 Message / ModelResponse 和 Tool Schema。
- Produces: `AgentConfig.from_env()`、`DeepSeekProvider.complete()` 及 DeepSeek 错误到内部错误的映射。

- [x] **Step 1: 写配置缺失和默认值测试**

```python
def test_config_requires_api_key(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    with pytest.raises(ConfigurationError, match="DEEPSEEK_API_KEY"):
        AgentConfig.from_env()
```

- [x] **Step 2: 写 SDK 响应解析测试**

使用本地构造的响应替身，覆盖普通文本、tool calls、多个工具调用、非法参数、finish reason 和 usage；测试不得联网。

- [x] **Step 3: 运行本地 Provider 测试并确认预期失败**

Run: `pytest tests/unit/test_config.py tests/unit/test_deepseek_provider.py -q`

- [x] **Step 4: 实现配置和 Provider**

```python
class DeepSeekProvider:
    def __init__(self, client: OpenAI, model: str) -> None:
        self._client = client
        self._model = model

    def complete(self, messages, tools) -> ModelResponse:
        raw = self._client.chat.completions.create(
            model=self._model,
            messages=to_api_messages(messages),
            tools=list(tools),
            stream=False,
        )
        return parse_chat_completion(raw)
```

- [x] **Step 5: 实现有限重试边界**

只对明确可恢复的网络、限流和服务端错误重试，最多三次；认证、配置和响应协议错误不盲目重试。日志只记录错误类型和请求 ID，不记录认证内容。

- [x] **Step 6: 运行本地轻量测试和 Ruff**

Run: `pytest tests/unit/test_config.py tests/unit/test_deepseek_provider.py -q`

Run: `ruff check src/coding_agent/config.py src/coding_agent/models/deepseek.py tests/unit/test_config.py tests/unit/test_deepseek_provider.py`

- [x] **Step 7: 请求真实 API 契约测试授权**

在请求中说明准确命令、模型名、预计少量 API 费用、联网行为和不修改项目文件。只有用户批准后运行：

```bash
pytest tests/contract/test_deepseek_api.py -q -m contract
```

- [x] **Step 8: 更新状态并请求 commit 授权**

建议提交信息：`接入 DeepSeek 模型提供商`。提交与 push 分别审批。

---

### Task 5: 规划状态机与可靠终止

**Files:**
- Create: `src/coding_agent/agent/state.py`
- Create: `src/coding_agent/agent/termination.py`
- Create: `src/coding_agent/planning/manager.py`
- Create: `src/coding_agent/tools/control.py`
- Create: `tests/unit/test_plan_manager.py`
- Create: `tests/unit/test_termination.py`
- Modify: `src/coding_agent/agent/controller.py`
- Modify: `tests/integration/test_agent_loop.py`

**Interfaces:**
- Consumes: SessionState、ToolRegistry 和 ToolResult。
- Produces: `AgentPhase`、`PlanManager.update(items)`、`TerminationPolicy.evaluate(state) -> TerminationDecision`、`update_plan` 和 `finish_task`。

- [x] **Step 1: 写非法状态转换测试**

```python
def test_state_machine_rejects_planning_to_completed():
    machine = AgentStateMachine(AgentPhase.PLANNING)
    with pytest.raises(InvalidTransition):
        machine.transition_to(AgentPhase.COMPLETED)
```

- [x] **Step 2: 写无验证证据拒绝完成测试**

```python
def test_finish_task_requires_completed_plan_and_evidence():
    state = state_with_pending_plan()
    decision = TerminationPolicy().evaluate_finish(state, finish_call)
    assert decision.should_stop is False
    assert decision.error_type == "completion_requirements_not_met"
```

- [x] **Step 3: 写最大轮数、连续错误和重复动作测试**

每个测试只设置一个触发条件，并断言唯一终止原因。

- [x] **Step 4: 运行相关测试并确认预期失败**

Run: `pytest tests/unit/test_plan_manager.py tests/unit/test_termination.py tests/integration/test_agent_loop.py -q`

- [x] **Step 5: 实现计划与阶段类型**

```python
class AgentPhase(StrEnum):
    PLANNING = "planning"
    EXECUTING = "executing"
    VERIFYING = "verifying"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
```

- [x] **Step 6: 实现控制工具和完成校验**

`update_plan` 校验 ID 唯一、状态合法且同时最多一个 `in_progress`；`finish_task` 接收 summary、verification 和 limitations，但只由 TerminationPolicy 决定是否成功。

- [x] **Step 7: 将状态机接入 Controller**

每个任务先进入 PLANNING，必须获得有效计划后进入 EXECUTING；完成请求进入 VERIFYING，校验通过后进入 COMPLETED，失败证据回到 EXECUTING。

- [x] **Step 8: 运行针对性轻量测试**

Run: `pytest tests/unit/test_plan_manager.py tests/unit/test_termination.py tests/integration/test_agent_loop.py -q`

如果集成文件整体超过轻量边界，改为运行单个测试节点，完整集成测试另行请求批准。

- [x] **Step 9: 更新状态并请求 commit 授权**

建议提交信息：`实现规划执行验证状态机`。提交与 push 分别审批。

---

### Task 6: 上下文管理、持续 CLI 与事件日志

**Files:**
- Create: `src/coding_agent/context/manager.py`
- Create: `src/coding_agent/observability/events.py`
- Create: `src/coding_agent/cli.py`
- Create: `tests/unit/test_context_manager.py`
- Create: `tests/unit/test_events.py`
- Create: `tests/integration/test_cli_session.py`
- Modify: `src/coding_agent/session.py`
- Modify: `src/coding_agent/agent/controller.py`

**Interfaces:**
- Consumes: SessionState、AgentController 和内部消息类型。
- Produces: `ConversationManager.build_context(state) -> list[Message]`、`TaskSummary`、`EventSink.emit(event)` 和 `main()` CLI 入口。

- [x] **Step 1: 写上下文保留优先级测试**

```python
def test_context_keeps_task_plan_and_recent_error_under_budget():
    messages = manager.build_context(over_budget_state)
    text = "\n".join(message.content or "" for message in messages)
    assert "current task" in text
    assert "current plan" in text
    assert "latest error" in text
    assert "old verbose output" not in text
```

- [x] **Step 2: 写单次工具输出截断测试**

断言输出保留开头、结尾、原始长度和 `truncated=true`，完整事件记录仍可单独保留。

- [x] **Step 3: 写连续会话与 `/clear` 集成测试**

```python
def test_clear_removes_active_history_but_keeps_workspace(cli_session):
    cli_session.run_task("first")
    cli_session.handle_command("/clear")
    assert cli_session.state.messages == []
    assert cli_session.state.workspace_root == cli_session.workspace_root
```

- [x] **Step 4: 运行测试并确认预期失败**

Run: `pytest tests/unit/test_context_manager.py tests/unit/test_events.py tests/integration/test_cli_session.py -q`

- [x] **Step 5: 实现确定性上下文构造**

第一版使用保守字符或字节估算；达到预算的 70% 至 80% 时，依次裁剪旧工具细节、已完成任务交互和旧普通对话。系统约束、当前任务、当前计划和近期错误不得被自动删除。

- [x] **Step 6: 实现任务摘要和事件脱敏**

```python
@dataclass(slots=True)
class TaskSummary:
    user_request: str
    result: str
    files_changed: list[str]
    verification_commands: list[str]
    verification_results: list[str]
    limitations: list[str]
```

事件输出在序列化前移除认证头、API Key 配置字段和用户明确标记的敏感值。

- [x] **Step 7: 实现持续 CLI 命令**

CLI 至少支持 `/help`、`/clear` 和 `/exit`；EOF 和 Ctrl+C 应安全退出当前输入或任务，不损坏会话状态。

- [x] **Step 8: 运行针对性轻量测试**

Run: `pytest tests/unit/test_context_manager.py tests/unit/test_events.py tests/integration/test_cli_session.py -q`

- [x] **Step 9: 更新状态并请求 commit 授权**

建议提交信息：`实现受限上下文与交互会话`。提交与 push 分别审批。

---

### Task 7: 需求追踪、完整集成和演示项目

**Files:**
- Create: `tests/integration/test_failure_recovery.py`
- Create: `tests/integration/test_requirement_matrix.py`
- Create: `tests/fixtures/demo_projects/happy_path/`
- Create: `tests/support/demo_projects.py`
- Create: `tests/contract/test_live_agent_e2e.py`
- Modify: `docs/REQUIREMENTS.md`
- Modify: `docs/TESTING.md`
- Modify: `docs/PROJECT_STATE.md`

**Interfaces:**
- Consumes: Tasks 1 至 6 的完整本地 Agent。
- Produces: 可重复的 FakeModel 集成场景、真实演示目标和需求到测试的证据映射。

- [x] **Step 1: 写失败后恢复的完整 FakeModel 场景**

响应序列必须明确包含计划、读取、修改、失败测试、再次修改、成功测试和 `finish_task`，并断言计划及验证证据。

2026 年 8 月 28 日已使用真实临时工作区和默认工具运行时完成八轮确定性序列，并增加自动需求矩阵，校验全部必须需求的组件、正常路径及失败或边界路径测试引用。

- [x] **Step 2: 创建最小演示项目**

演示任务应能在几分钟内完成，初始测试稳定失败，目标容易在两分钟视频中解释。演示项目不包含真实凭据或网络依赖。2026 年 8 月 28 日按用户决定只保留一个 `happy_path` 黄金基线，并置于 `tests/fixtures/demo_projects/`；成功与恢复使用隔离副本和不同任务提示覆盖，避免维护内容重复的第二个项目。

- [x] **Step 3: 运行演示项目自身的针对性测试**

Run: `pytest tests/unit/test_demo_projects.py -q`

Expected: 辅助函数测试通过，并确认隔离副本的 `scenario_tests.py` 初始稳定为 `3 failed`。该嵌套失败是演示输入的一部分，不代表主项目测试失败。

- [x] **Step 4: 请求完整集成测试授权**

说明命令、预计耗时、不联网及临时文件影响，获批后运行：

```bash
pytest tests/integration -q
```

- [x] **Step 5: 请求真实 DeepSeek 端到端授权**

说明模型、预计 API 费用、工作区副本和文件影响，获批后在演示项目副本运行 CLI。不得让 Agent 直接修改唯一演示基线。

- [x] **Step 6: 更新需求证据而不夸大状态**

只有实际通过的需求才从“计划中”改为“已实现”；未运行的真实 API 或端到端验证必须保留为未验证。

- [x] **Step 7: 更新状态并请求 commit 授权**

建议提交信息：`补充错误恢复与演示场景测试`。提交与 push 分别审批。

---

### Task 8: 发布候选、说明和最终交付

**Files:**
- Modify: `README.md`
- Modify: `docs/REQUIREMENTS.md`
- Modify: `docs/ARCHITECTURE.md`
- Modify: `docs/DEVELOPMENT.md`
- Modify: `docs/TESTING.md`
- Modify: `docs/PROJECT_STATE.md`
- Create outside repository for submission: `README.txt`
- Create outside repository for submission: `<姓名>.mp4`
- Create outside repository for submission: `<姓名>.zip`

**Interfaces:**
- Consumes: 经过验证的 CLI、演示项目、需求证据和公开仓库地址。
- Produces: 可复现 README、两分钟视频、1000 汉字以内说明和符合题目格式的 ZIP。

- [ ] **Step 1: 在干净环境验证 README 安装路径**

依赖安装和完整验证属于较重操作，先请求用户确认。记录 Python、操作系统、命令、耗时和结果。

- [x] **Step 2: 请求完整质量门禁授权**

获批后运行计划命令：

```bash
ruff format --check .
ruff check .
pytest
pytest --cov=src/coding_agent --cov-report=term-missing
```

如果用户只批准其中部分命令，准确记录未运行部分，不推断整体通过。

2026 年 8 月 28 日经用户授权完成：全仓格式和 Ruff 通过；默认离线 pytest 为 `200 passed, 9 deselected`；全量离线覆盖率为 91%；compileall、差异检查和凭据/产物审计均通过。真实 contract 未在本轮重跑。

- [ ] **Step 3: 冻结功能并更新文档事实**

README 只列出已实现功能和已验证命令。记录 Linux-first、安全护栏限制、默认 DeepSeek 配置和演示步骤。

- [ ] **Step 4: 编写 1000 汉字以内的 `README.txt`**

内容必须包含公开仓库地址、如何运行、特色功能和必要限制。该文件用于最终 ZIP，不代替仓库 `README.md`。

- [ ] **Step 5: 录制并检查视频**

目标时长为约 90 至 110 秒，为片头片尾留余量。检查画面没有 API Key、`.env`、个人敏感信息或无法辨认的终端文字；导出 MP4 后确认时长和文件大小不超过限制。

- [ ] **Step 6: 请求最终 commit 授权**

先汇报完整差异、验证结果和未运行项。用户批准后执行最终建议提交；提交后再单独请求 push 授权。

- [ ] **Step 7: 验证公开仓库**

在最终 push 获批并完成后，从公开地址只读检查仓库可访问、README 正确、无凭据、最新提交时间在截止前。

- [ ] **Step 8: 创建和检查最终 ZIP**

ZIP 只能包含 `README.txt` 和 MP4，并以本人姓名命名。检查文件列表、大小和可解压性后，由用户完成或明确授权表单提交。

- [ ] **Step 9: 截止前冻结**

目标为 9 月 2 日 18:00 冻结仓库，20:00 完成视频和 ZIP，21:00 前完成首次正式提交。北京时间 24:00 后不再推送。

---

## 4. 增量功能准入

只有以下条件同时满足时，才能增加一个增量功能：核心测试已获批并通过、真实演示稳定、README 路径已验证、没有高优先级缺陷、视频脚本可用且仍有至少半天缓冲。

优先级：`--plan-only`、会话保存恢复、`/context` 与 `/plan`、终端美化、Windows 原生适配。最多选择一项；出现核心问题时立即停止增量开发。

## 5. 延期回退顺序

依次删除 Windows 原生支持、终端美化、会话恢复、`--plan-only`、精确 token 计算、高级摘要、额外工具和额外演示场景。

不得删除对话历史与基础上下文、工具定义与本地执行、响应解析、明确终止、错误处理、规划执行验证、工作区限制、命令超时、DeepSeek 可运行性以及三项正式交付物。

## 6. 计划维护

本文记录目标安排，不作为实际进度的权威来源。实际完成、测试结果、分支和下一步只更新到 `docs/PROJECT_STATE.md`。日期、范围、接口或审批规则变化时更新本文；不得把未执行任务的复选框提前勾选。
