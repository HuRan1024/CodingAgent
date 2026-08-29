# CodingAgent 迭代二可靠交互工作台 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Do not use subagents unless the user explicitly requests them. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在保留迭代一可靠 Agent 内核的前提下，实现完整流式模型、多会话恢复、权限与 Plan 审批、等待式人机交互以及 Linux-first Textual TUI。

**Architecture:** 先建立严格领域契约，再依次接入流式 Provider、可靠 SessionJournal/SessionStore、PermissionGate/InteractionBroker、单 worker ApplicationRunner 和 Textual TUI。实时 delta 走 LiveEventBus，关键会话事实走不可静默失败的持久化接口；plain CLI 与 TUI 共享同一应用服务。

**Tech Stack:** Python 3.11+、标准库、OpenAI Python 客户端、DeepSeek Chat Completions、Textual 可选依赖、pytest、Ruff、Linux/WSL2 Bash。

**Spec:** `docs/ITERATION_2.md`

## Global Constraints

- 不使用 LangChain、LlamaIndex、OpenAI Agents SDK、Claude Agent SDK、AutoGen、CrewAI 或其他 Agent 框架。
- DeepSeek 是默认 Provider；模型、Base URL、API Key 和 thinking 必须可配置，真实 Key 不得进入仓库、日志或测试输出。
- 正式支持 Python 3.11+ 和 Linux/WSL2；不承诺 Windows 原生命令执行。
- 模型 SDK 类型、原始 chunk 和 Textual 控件不得进入 Agent 领域状态。
- 流式工具参数在完整聚合与本地校验前不得执行。
- 会话和 journal 默认位于用户状态目录，不写入项目仓库。
- 轻量测试必须离线、无费用、预计约一分钟内完成；完整集成、全量测试、真实 API、依赖安装和人工 TUI 验证必须先获用户确认。
- 每次 commit 和每次 push 都必须分别获得用户明确授权；commit 标题和正文使用中文。
- 每个任务采用测试先行，保持当前 `main` 可运行；不得提前把计划项标成已实现。
- 安装复核、最终 `README.txt`、视频和 ZIP 属于后续最终交付任务，不在本计划中执行。

---

## 文件结构映射

```text
src/coding_agent/cancellation.py             线程安全取消令牌
src/coding_agent/models/streaming.py         流式事件和严格聚合器
src/coding_agent/persistence/types.py        项目、会话、工作区绑定与持久事件类型
src/coding_agent/persistence/paths.py        XDG 状态目录与稳定 project_id
src/coding_agent/persistence/journal.py      JSONL 追加、序号与恢复
src/coding_agent/persistence/store.py        元数据、原子快照和会话生命周期
src/coding_agent/interaction/types.py        权限模式、请求与决策类型
src/coding_agent/interaction/port.py         CLI/TUI 共用的交互协议
src/coding_agent/interaction/broker.py       worker 与前端之间的等待式交互
src/coding_agent/permissions/gate.py         本地权限决策与临时授权
src/coding_agent/permissions/preview.py      简洁工具预览和文件版本绑定
src/coding_agent/application/runner.py       单任务 worker、事件、取消与恢复编排
src/coding_agent/observability/live_bus.py   实时事件发布与 UI 背压隔离
src/coding_agent/ui/tui/app.py               Textual 应用与启动生命周期
src/coding_agent/ui/tui/view_model.py        AgentEvent 到界面状态的 reducer
src/coding_agent/ui/tui/screens.py           会话、审批、计划和提问弹层
src/coding_agent/ui/tui/widgets.py           时间线、侧栏、输入与状态栏
```

现有 `models/types.py`、`models/base.py`、`models/deepseek.py`、`models/fake.py`、`agent/controller.py`、`session.py`、`planning/manager.py`、`tools/control.py`、`tools/registry.py`、`tools/shell.py`、`cli.py` 和 `observability/events.py` 按任务增量修改，不做无关重写。

---

### Task 9: 迭代二领域契约与 reasoning 消息

**Files:**
- Create: `src/coding_agent/cancellation.py`
- Create: `src/coding_agent/models/streaming.py`
- Create: `src/coding_agent/persistence/__init__.py`
- Create: `src/coding_agent/persistence/types.py`
- Create: `src/coding_agent/interaction/__init__.py`
- Create: `src/coding_agent/interaction/types.py`
- Create: `src/coding_agent/interaction/port.py`
- Modify: `src/coding_agent/models/types.py`
- Test: `tests/unit/test_streaming_types.py`
- Test: `tests/unit/test_iteration2_types.py`
- Modify: `tests/unit/test_types.py`

**Interfaces:**
- Consumes: 现有 `JsonValue`、`Message`、`ToolCall`、`UsageInfo` 和严格序列化辅助函数。
- Produces: `CancellationToken.cancel()/cancelled`、`ModelStreamEvent` 严格变体、`ProjectMetadata`、`SessionMetadata`、`WorkspaceBinding`、`ContextCheckpoint`、`PermissionMode`、`PermissionDecision`、`InteractionRequest`、`InteractionDecision`、`InteractionPort`，以及带 `reasoning_content` 的 `Message`。

- [ ] **Step 1: 为 reasoning 消息和严格迭代二类型写失败测试**

```python
def test_assistant_reasoning_round_trip():
    message = Message(
        role=MessageRole.ASSISTANT,
        content="final",
        reasoning_content="private reasoning",
    )
    assert Message.from_dict(message.to_dict()) == message


def test_session_metadata_rejects_project_rebinding():
    metadata = SessionMetadata.new(
        project_id="project-a",
        workspace=WorkspaceBinding(kind="shared", root="/tmp/project"),
    )
    payload = metadata.to_dict()
    payload["project_id"] = "project-b"
    with pytest.raises(SessionProjectMismatch, match="project"):
        require_session_project(SessionMetadata.from_dict(payload), "project-a")
```

- [ ] **Step 2: 运行类型测试并确认因类型或字段尚不存在而失败**

Run: `pytest tests/unit/test_types.py tests/unit/test_streaming_types.py tests/unit/test_iteration2_types.py -q`

Expected: FAIL，原因是 `reasoning_content`、流式类型、持久化类型和交互类型尚未定义。

- [ ] **Step 3: 实现线程安全 CancellationToken**

```python
class CancellationToken:
    def __init__(self) -> None:
        self._event = threading.Event()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def cancel(self) -> None:
        self._event.set()
```

- [ ] **Step 4: 定义封闭的流式事件集合**

使用 `StrEnum` 加严格 dataclass，事件至少包含 `text_delta`、`reasoning_delta`、`tool_call_start`、`tool_call_delta`、`usage` 和 `finish`。每个事件校验 index、字符串片段、usage 和结束原因；不得使用任意 SDK 对象字段。

- [ ] **Step 5: 定义项目、会话、工作区、上下文 checkpoint 与交互类型**

`WorkspaceBinding.kind` 当前只接受 `shared`；`require_session_project(metadata, expected_project_id)` 在恢复边界拒绝项目不匹配；`ContextCheckpoint` 保存被摘要事件范围和自包含摘要；`PermissionMode` 只接受 `plan`、`ask`、`accept_edits`；`InteractionRequest` 使用唯一 ID、会话 ID、请求种类、正文和可选选项，并保证同一对象完全 JSON 可序列化。`InteractionPort` 只声明展示实时事件和处理 InteractionRequest 的厂商无关协议，不导入 Textual。

- [ ] **Step 6: 扩展 Message reasoning_content**

只允许 assistant 消息携带 `reasoning_content`；system、user 和 tool 携带时构造即失败。更新精确 key 校验、`to_dict()`、`from_dict()` 及现有夹具。

- [ ] **Step 7: 运行针对性测试和 Ruff**

Run: `pytest tests/unit/test_types.py tests/unit/test_streaming_types.py tests/unit/test_iteration2_types.py -q`

Run: `ruff check src/coding_agent/cancellation.py src/coding_agent/models/types.py src/coding_agent/models/streaming.py src/coding_agent/persistence/types.py src/coding_agent/interaction/types.py tests/unit/test_types.py tests/unit/test_streaming_types.py tests/unit/test_iteration2_types.py`

Expected: 全部通过。

- [ ] **Step 8: 更新状态并请求提交授权**

先更新 `docs/PROJECT_STATE.md` 并汇报差异、轻量测试和未运行项。建议提交信息：`建立迭代二流式会话与交互领域契约`。只有用户批准后使用显式文件列表暂存和提交；提交后另行请求 push 授权。

---

### Task 10: 完整流式 Provider 与严格聚合

**Files:**
- Modify: `src/coding_agent/models/streaming.py`
- Modify: `src/coding_agent/models/base.py`
- Modify: `src/coding_agent/models/deepseek.py`
- Modify: `src/coding_agent/models/fake.py`
- Modify: `src/coding_agent/agent/controller.py`
- Modify: `src/coding_agent/observability/events.py`
- Modify: `src/coding_agent/context/manager.py`
- Test: `tests/unit/test_stream_assembler.py`
- Modify: `tests/unit/test_deepseek_provider.py`
- Modify: `tests/unit/test_fake_provider.py`
- Modify: `tests/unit/test_context_manager.py`
- Modify: `tests/integration/test_agent_loop.py`
- Modify: `tests/contract/test_deepseek_api.py`

**Interfaces:**
- Consumes: Task 9 的流式事件、CancellationToken、带 reasoning 的 Message 和现有 ToolSchema。
- Produces: `ModelProvider.stream(messages, tools, cancellation_token) -> Iterator[ModelStreamEvent]`、`ModelStreamAssembler.accept(event)`、`finish() -> ModelResponse`，以及只消费相同流的兼容 `complete()`。

- [ ] **Step 1: 写跨 chunk 文本、reasoning、多工具和 usage 聚合失败测试**

```python
def test_assembler_keeps_two_tool_argument_streams_separate():
    assembler = ModelStreamAssembler()
    assembler.accept(tool_start(index=0, call_id="a", name="read_file"))
    assembler.accept(tool_delta(index=0, arguments_delta='{"path":'))
    assembler.accept(tool_start(index=1, call_id="b", name="search_text"))
    assembler.accept(tool_delta(index=1, arguments_delta='{"query":"x"}'))
    assembler.accept(tool_delta(index=0, arguments_delta='"README.md"}'))
    assembler.accept(finish_event("tool_calls"))
    response = assembler.finish()
    assert [call.id for call in response.message.tool_calls] == ["a", "b"]
```

- [ ] **Step 2: 写非法流和取消测试**

覆盖重复 finish、finish 后事件、缺失工具 ID/name、非法 JSON、空流、usage-only 尾块和取消后不得生成 ModelResponse。

- [ ] **Step 3: 运行聚合器测试并确认失败**

Run: `pytest tests/unit/test_stream_assembler.py -q`

Expected: FAIL，原因是 assembler 尚不存在或不能处理交错工具增量。

- [ ] **Step 4: 实现严格 ModelStreamAssembler**

assembler 独立累计文本、reasoning 和以 index 为键的工具草稿；只在 finish 后解析参数并产生最终 Message。usage 可以在 finish 前后由专用尾块到达，但最终只接受一次；协议错误映射为不可重试 `ModelProviderError("invalid_response")`。

- [ ] **Step 5: 将 Provider 协议切换为 stream-first**

```python
class ModelProvider(Protocol):
    def stream(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSchema],
        cancellation_token: CancellationToken,
    ) -> Iterator[ModelStreamEvent]: ...
```

提供共享 `collect_response(provider, ...)`，`complete()` 和旧测试适配器只调用该函数，不再维护非流式请求。

- [ ] **Step 6: 实现 DeepSeek 与 FakeProvider 流式适配**

DeepSeek 请求使用 `stream=True` 和 `stream_options={"include_usage": True}`，把 SDK chunk 立即转成内部事件。工具 arguments 保持字符串增量；thinking 配置决定 `extra_body`，带工具调用的 reasoning 随历史回传。FakeProvider 接受预设事件序列，也能把旧 `ModelResponse` 转为确定性事件序列。

- [ ] **Step 7: 接入 Controller、事件与上下文**

Controller 消费 stream，向现有 EventSink 发增量事件，只在 assembler 成功后追加最终 Message；Task 13 再以 LiveEventBus 实现该协议。有效增量出现前可重试；出现后失败则任务以模型失败终止且不保存草稿。ConversationManager 把 reasoning 与对应 assistant 工具调用作为原子协议组保留或省略。

- [ ] **Step 8: 运行离线针对性测试**

Run: `pytest tests/unit/test_stream_assembler.py tests/unit/test_deepseek_provider.py tests/unit/test_fake_provider.py tests/unit/test_context_manager.py -q`

再选择 `tests/integration/test_agent_loop.py` 中明确的流式文本、多工具、流失败和取消节点逐个运行；不得未经授权运行整个集成目录。

Run: `ruff check src/coding_agent/models src/coding_agent/agent/controller.py src/coding_agent/context/manager.py src/coding_agent/observability/events.py tests/unit/test_stream_assembler.py tests/unit/test_deepseek_provider.py tests/unit/test_fake_provider.py tests/unit/test_context_manager.py`

- [ ] **Step 9: 记录未运行的真实契约并请求提交授权**

真实 DeepSeek 流式、thinking 与 tool call 契约测试只写入 `contract` 标记，不在本任务自动运行。建议提交信息：`实现可取消的 DeepSeek 完整流式模型通道`；提交与 push 分别审批。

---

### Task 11: 项目隔离、多会话日志与恢复

**Files:**
- Create: `src/coding_agent/persistence/paths.py`
- Create: `src/coding_agent/persistence/journal.py`
- Create: `src/coding_agent/persistence/store.py`
- Modify: `src/coding_agent/session.py`
- Modify: `src/coding_agent/cli.py`
- Test: `tests/unit/test_persistence_paths.py`
- Test: `tests/unit/test_session_journal.py`
- Test: `tests/unit/test_session_store.py`
- Test: `tests/integration/test_session_recovery.py`

**Interfaces:**
- Consumes: Task 9 的 ProjectMetadata、SessionMetadata、WorkspaceBinding 和现有 SessionState 严格序列化。
- Produces: `resolve_state_root()`、`project_id_for(workspace_root)`、`SessionJournal.append(event)`、`SessionStore.create/list/resume/rename/archive/snapshot` 和恢复结果类型。

- [ ] **Step 1: 写项目 ID、XDG 目录和多会话隔离测试**

测试相同规范化项目路径得到相同 project_id，不同路径不同；显式状态根覆盖默认 XDG；两个 session 目录不能共享 snapshot 或 journal。

- [ ] **Step 2: 写 journal 尾部损坏、序号与原子快照失败测试**

```python
def test_journal_ignores_only_incomplete_tail(tmp_path):
    journal = SessionJournal.create(tmp_path / "events.jsonl")
    journal.append(user_message_event(sequence=1))
    with (tmp_path / "events.jsonl").open("ab") as stream:
        stream.write(b'{"sequence":2')
    assert [event.sequence for event in journal.read_valid()] == [1]
```

同时覆盖中间损坏必须报错、重复/跳号拒绝、快照临时文件失败不覆盖旧快照。

- [ ] **Step 3: 运行持久化测试并确认失败**

Run: `pytest tests/unit/test_persistence_paths.py tests/unit/test_session_journal.py tests/unit/test_session_store.py -q`

- [ ] **Step 4: 实现状态路径和 SessionJournal**

路径默认 `${XDG_STATE_HOME:-~/.local/state}/coding-agent`；project_id 使用规范化绝对路径的稳定摘要并在 project.json 保存可读根路径。journal 每次追加单行 UTF-8 JSON、校验 sequence 严格递增并 flush；关键副作用边界按实现需要执行 `os.fsync`。

- [ ] **Step 5: 实现 SessionStore 与恢复**

快照写入同目录临时文件、flush/fsync 后 `os.replace`。恢复先加载最近有效 snapshot，再回放后续事件；尾部半行可忽略，中间损坏返回明确错误且不覆盖文件。中断任务标记 `interrupted`，待处理 InteractionRequest 保持可恢复。

- [ ] **Step 6: 实现会话生命周期入口**

支持 new/list/resume/rename/archive/clear-context；不提供硬删除。标题初始使用第一条用户任务的确定性截断，不额外调用模型。`--new`、`--resume`、`--continue` 在 plain CLI 使用同一 store。恢复时调用 Task 9 的 `require_session_project` 校验 session.project_id 与当前项目一致，拒绝跨项目绑定。

- [ ] **Step 7: 写并运行明确的离线恢复集成节点**

使用临时状态根和 FakeProvider，覆盖正常退出恢复、流中断不提交草稿、同项目两个会话隔离、另一个项目拒绝恢复。逐节点运行，不未经授权运行整个集成目录。

- [ ] **Step 8: 运行 Ruff 并请求提交授权**

建议提交信息：`实现按项目隔离的多会话持久化与恢复`。汇报快照/journal 故障测试以及未运行的完整集成，获得单独授权后再提交。

---

### Task 12: 权限门、Plan 审批与 ask_user

**Files:**
- Create: `src/coding_agent/permissions/__init__.py`
- Create: `src/coding_agent/permissions/gate.py`
- Create: `src/coding_agent/permissions/preview.py`
- Create: `src/coding_agent/interaction/broker.py`
- Modify: `src/coding_agent/planning/manager.py`
- Modify: `src/coding_agent/tools/control.py`
- Modify: `src/coding_agent/tools/registry.py`
- Modify: `src/coding_agent/agent/state.py`
- Modify: `src/coding_agent/agent/controller.py`
- Test: `tests/unit/test_permission_gate.py`
- Test: `tests/unit/test_tool_preview.py`
- Test: `tests/unit/test_interaction_broker.py`
- Modify: `tests/unit/test_plan_manager.py`
- Modify: `tests/unit/test_termination.py`
- Test: `tests/integration/test_plan_approval.py`

**Interfaces:**
- Consumes: Task 9 交互类型、Task 11 SessionJournal、现有 CommandPolicy、WorkspacePolicy、PlanManager 和 ToolRuntime。
- Produces: `PermissionGate.evaluate(call, context)`、`ToolPreviewer.preview(call)`、`InteractionBroker.request(request)`、`submit_plan`、`ask_user` 和计划版本批准状态。

- [ ] **Step 1: 写三种权限模式和硬拒绝失败测试**

覆盖 plan 允许只读但拒绝 write/run_command，ask 对写入请求交互，accept_edits 自动允许普通工作区写入但不允许敏感文件、高风险操作不能获得运行期规则、越界永远拒绝。

- [ ] **Step 2: 写简洁预览与文件变化失效测试**

预览默认只包含操作摘要、相对路径或完整命令和可选简短原因；内部哈希只保留在对象私有决策字段，不进入默认渲染。批准后原文件变化必须产生 `stale_preview`，不执行工具。

- [ ] **Step 3: 写计划版本审批和 ask_user 恢复测试**

状态变化不增加结构版本；步骤描述、验证标准、增加或删除步骤增加结构版本并撤销批准。无有效计划不能 submit；批准只授权当前任务；ask_user 在 journal 中恢复后使用原 request_id 返回回答。

- [ ] **Step 4: 运行测试并确认失败**

Run: `pytest tests/unit/test_permission_gate.py tests/unit/test_tool_preview.py tests/unit/test_interaction_broker.py tests/unit/test_plan_manager.py -q`

- [ ] **Step 5: 实现 PermissionGate、预览与临时规则**

决策顺序固定为硬拒绝、plan 限制、敏感/高风险、accept_edits、运行期精确规则、用户审批。运行期规则只绑定规范化工具、目标和工作目录，程序退出或切换会话即失效，不写入可恢复授权。

- [ ] **Step 6: 实现 InteractionBroker 与可靠等待**

broker 同一时刻只允许一个 pending request；请求必须先写 journal 再等待，回答也先持久化再唤醒 worker。取消审批等价于拒绝并取消当前任务；关闭弹窗不能默认为允许。

- [ ] **Step 7: 解耦 AgentPhase 与 PermissionMode**

增加 `waiting_for_user` 活动状态。`update_plan` 不再自动授予执行权限；`submit_plan` 持久化具体结构版本并等待。批准后当前任务 effective mode 为 ask，任务结束恢复会话基础 plan 模式。结构计划变化后重新提交。

- [ ] **Step 8: 接入 ask_user 和 ToolRuntime 前置权限**

ask_user 返回结构化 tool result；PermissionGate 位于本地工具执行之前，模型提示词不是安全边界。修改性调用意图与权限决定必须在执行前进入 journal。

- [ ] **Step 9: 运行针对性测试和 Ruff**

运行上述单元文件和 `tests/integration/test_plan_approval.py` 中批准、修改、拒绝、恢复四个明确节点。建议提交信息：`实现权限审批、Plan 模式与等待式人机交互`；提交与 push 分别审批。

---

### Task 13: ApplicationRunner、实时事件与可取消工具

**Files:**
- Create: `src/coding_agent/application/__init__.py`
- Create: `src/coding_agent/application/runner.py`
- Create: `src/coding_agent/observability/live_bus.py`
- Modify: `src/coding_agent/tools/base.py`
- Modify: `src/coding_agent/tools/registry.py`
- Modify: `src/coding_agent/tools/shell.py`
- Modify: `src/coding_agent/agent/controller.py`
- Modify: `src/coding_agent/cli.py`
- Test: `tests/unit/test_live_bus.py`
- Test: `tests/unit/test_application_runner.py`
- Modify: `tests/unit/test_shell_tool.py`
- Test: `tests/integration/test_cancellation.py`

**Interfaces:**
- Consumes: 流式 Controller、SessionStore、PermissionGate、InteractionBroker、CancellationToken 和现有 EventSink。
- Produces: `ApplicationRunner.start/cancel/wait`、线程安全 `LiveEventBus.publish/subscribe`、可取消 ToolContext 和 Shell 进程组终止。

- [ ] **Step 1: 写单活动任务、事件顺序和关闭测试**

第二个任务在 runner busy 时得到明确错误；UI 消费者抛异常不影响 Controller；终止和权限事件不得因 delta 合并而丢失；关闭先取消再等待 worker。

- [ ] **Step 2: 写 Shell 主动取消测试**

启动会产生子进程的长命令，设置 CancellationToken 后断言整个进程组结束、结果标记 cancelled、保留有界部分输出且不等待正常超时。

- [ ] **Step 3: 运行测试并确认失败**

Run: `pytest tests/unit/test_live_bus.py tests/unit/test_application_runner.py tests/unit/test_shell_tool.py -q`

- [ ] **Step 4: 实现 LiveEventBus 与 delta 合并边界**

总线发布不可变内部事件；文本/reasoning delta 可由前端按短时间窗口合并，状态、权限、工具、错误和 finish 不可丢弃。最终 ModelResponse 由 worker assembler 独立生成，不依赖界面消费成功。

- [ ] **Step 5: 实现单 worker ApplicationRunner**

runner 拥有当前 session、worker、CancellationToken 和 InteractionBroker。start 只允许空闲或可恢复等待状态；cancel 设置令牌；wait 返回 TaskReport；异常转换为脱敏运行错误并让 SessionStore 保存可恢复状态。

- [ ] **Step 6: 将 CancellationToken 传入 ToolContext 和 Shell**

文件原子写不在中途停止，完成后检查令牌；Shell 使用现有独立进程组，取消时先 SIGTERM、宽限后 SIGKILL，并记录 cancelled/forced/partial-output metadata。

- [ ] **Step 7: 让 plain CLI 使用 ApplicationRunner**

保持现有 `/help`、EOF 和无 TTY 行为；普通终端增量打印文本，工具和权限使用简洁行式交互。不得在 CLI 内复制 Controller 或权限规则。

- [ ] **Step 8: 运行针对性取消集成节点并请求提交授权**

建议提交信息：`接入单工作线程运行器与可取消事件通道`。不未经授权运行整个集成目录或人工终端测试。

---

### Task 14: Textual TUI 垂直切片与多会话界面

**Files:**
- Modify: `pyproject.toml`
- Create: `src/coding_agent/ui/__init__.py`
- Create: `src/coding_agent/ui/tui/__init__.py`
- Create: `src/coding_agent/ui/tui/app.py`
- Create: `src/coding_agent/ui/tui/view_model.py`
- Create: `src/coding_agent/ui/tui/screens.py`
- Create: `src/coding_agent/ui/tui/widgets.py`
- Modify: `src/coding_agent/cli.py`
- Test: `tests/unit/test_tui_view_model.py`
- Test: `tests/integration/test_tui_app.py`

**Interfaces:**
- Consumes: ApplicationRunner、LiveEventBus、InteractionBroker、SessionStore 和所有严格事件类型。
- Produces: TUI 启动入口、会话选择、时间线、Plan/Context/Session 侧栏、权限/计划/提问弹层和响应式布局。

- [ ] **Step 1: 在 pyproject 声明可选 TUI 依赖并请求安装授权**

把 Textual 放入 `[project.optional-dependencies]` 的 `tui` extra，核心依赖保持不变。实际安装或升级属于较重操作；在运行 TUI 测试前向用户提供确切安装命令、预计耗时和文件影响并获得授权。

- [ ] **Step 2: 写纯 view model reducer 测试**

覆盖流式草稿合并、最终消息替换草稿、工具折叠状态、计划更新、上下文统计、交互请求、错误和任务终止；该层不导入 Textual 控件。

- [ ] **Step 3: 实现主布局和响应式侧栏**

顶部状态栏、主时间线、Plan/Context/Session 可切换侧栏、底部多行输入和快捷键提示。窄终端隐藏侧栏并允许弹层查看；不依赖鼠标，不实现主题编辑器或多会话并发运行。

- [ ] **Step 4: 实现会话选择和启动参数**

无历史会话直接新建；有历史会话显示 New/Resume 列表。`coding-agent` 在交互 TTY 且安装 extra 时默认 TUI，`--plain` 强制 plain，非 TTY 自动 plain，`--tui` 条件不满足时明确失败。

- [ ] **Step 5: 实现简洁审批、计划与 ask_user 弹层**

默认只显示摘要、目标文件或命令、必要风险原因和按钮；diff 与技术详情按需展开。高风险只提供运行一次/拒绝；关闭弹层返回拒绝或取消，绝不默认允许。

- [ ] **Step 6: 实现输入与取消行为**

任务运行时普通输入不可提交，但可滚动和查看侧栏；Ctrl+C 只取消当前任务。等待审批或 ask_user 时输入用于当前 InteractionRequest；空闲时 slash command 和普通任务进入共享 ApplicationRunner。

- [ ] **Step 7: 使用 Textual Pilot 运行无头测试**

覆盖启动、会话选择、流式文本、工具展开、权限允许/拒绝、计划审批、ask_user、Ctrl+C、窄布局和安全关闭。只对少量稳定界面使用快照，其余断言控件与 runner 状态。

- [ ] **Step 8: 运行受影响 Ruff 并请求提交授权**

建议提交信息：`实现支持多会话与审批的 Textual 交互工作台`。人工 Linux 终端兼容性检查属于较重验证，未获授权时明确记录未运行。

---

### Task 15: 迭代二离线集成、需求追踪与文档收口

**Files:**
- Create: `tests/integration/test_iteration2_workbench.py`
- Modify: `tests/integration/test_requirement_matrix.py`
- Modify: `docs/REQUIREMENTS.md`
- Modify: `docs/ARCHITECTURE.md`
- Modify: `docs/DEVELOPMENT.md`
- Modify: `docs/TESTING.md`
- Modify: `docs/ROADMAP.md`
- Modify: `docs/PROJECT_STATE.md`
- Modify: `README.md` only if implemented CLI/TUI usage changed

**Interfaces:**
- Consumes: Tasks 9 至 14 的可运行垂直切片和迭代二设计基线。
- Produces: 确定性离线验收证据、REQ-020 以后需求映射、准确实施状态和最终交付前的已知风险清单。

- [ ] **Step 1: 写完整 FakeProvider 成功闭环**

场景固定为：创建会话、流式计划、提交并批准、文件修改审批、验证失败、修复、验证成功、finish_task、退出、恢复，并断言计划、消息、journal、snapshot 和 TUI reducer 一致。

- [ ] **Step 2: 写流中断和持久化歧义闭环**

流中断不得提交 assistant 草稿；恢复标记 interrupted。模拟工具成功后 journal 结果写失败，任务必须停止为 persistence_ambiguous，恢复后不得自动重跑，用户可看到可能的副作用说明。

- [ ] **Step 3: 写同项目多会话隔离闭环**

两个会话共享 project_id 和 workspace binding，但拥有不同 session_id、消息、计划、事件、快照和临时权限；跨项目 resume 必须拒绝。

- [ ] **Step 4: 先逐节点运行离线集成测试**

逐个运行 Task 15 新增场景。完整 `tests/integration`、默认全量 pytest、覆盖率和完整 TUI 测试组合属于较重测试，必须先向用户报告命令和预计耗时并获得授权。

- [ ] **Step 5: 更新需求追踪矩阵**

只有实现和对应正常/失败路径测试都存在时，才把 REQ-020 以后状态改为“已实现”并加入自动矩阵。路径或测试函数必须真实存在，不以文档声明代替证据。

- [ ] **Step 6: 同步自回归文档**

ARCHITECTURE 只描述真实接口；TESTING 记录实际命令、耗时和结果；PROJECT_STATE 列出未运行的真实 DeepSeek、安装和人工 TUI 验证；ROADMAP 勾选实际完成步骤。删除或改写已经失效的“仅第一轮增量”描述，但保留第一轮历史事实。

- [ ] **Step 7: 请求真实 DeepSeek 流式契约测试授权**

提供只选择 streaming/thinking/tool-call 节点的确切 pytest 命令、模型、联网和少量费用说明。未获授权不运行，也不把离线替身结果表述为真实协议已验证。

- [ ] **Step 8: 执行获批质量门禁并审计凭据/产物**

按用户批准范围运行 Ruff、针对性或完整 pytest、compileall 和 `git diff --check`。显式检查 `.env`、真实 Key 匹配、会话状态目录、TUI 缓存和未跟踪文件均未进入仓库。

- [ ] **Step 9: 请求迭代二收口提交授权**

建议提交信息：`完成可靠交互工作台离线闭环与需求追踪`。先提交完整中文信息、文件清单、验证证据和未运行项供用户检查；获批后提交，之后再单独请求 push。

---

## 计划自检

- 需求覆盖：流式模型、reasoning、项目/会话隔离、journal/snapshot、三种权限模式、Plan 审批、ask_user、取消、上下文面板、plain CLI、Textual TUI 和离线恢复均有明确任务。
- 依赖顺序：Task 9 类型是后续公共依赖；Task 10 流式、Task 11 持久化和 Task 12 权限在 Task 13 runner 汇合；Task 14 只消费应用服务；Task 15 最后整体验收。
- 延后范围：checkpoint/undo、`/compact`、steering、worktree、MCP、Subagent、自动记忆、安装复核和视频没有混入核心任务。
- Git 与测试：每个任务只在单独授权后 commit/push；较重测试与依赖安装均保留独立审批点。

## 执行方式

实施时使用 `superpowers:executing-plans`，按 Task 9 至 Task 15 顺序执行，并在每个任务的提交审批点停下汇报。未经用户明确要求不派发 subagent。最终安装、视频、`README.txt`、ZIP 和截止前冻结在迭代二完成后作为独立最终交付任务规划与执行。
