# Task 6 Context, CLI, and Events Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build deterministic bounded model context, typed task summaries, redacted structured events, and a continuous Linux-first CLI without changing the existing plan/termination contracts.

**Architecture:** `SessionState` owns complete in-process history and typed summaries; `ConversationManager` derives a bounded request snapshot; `AgentController` remains the sole orchestrator and emits events through an injected sink; `InteractiveSession` handles only input, commands, assembly, and presentation. DeepSeek retry observation is added as an optional sink dependency so existing Provider construction remains compatible.

**Tech Stack:** Python 3.11 standard library, existing OpenAI-compatible client, pytest, Ruff, WSL `.venv`.

**Spec:** `docs/superpowers/specs/2026-08-28-task-6-context-cli-events-design.md`

**Implementation status:** 2026-08-28 已按本文完成实现和针对性轻量验证；下列清单保留为 TDD 实施与复核记录，实际命令、结果和未运行项以 `docs/PROJECT_STATE.md` 为准。

## Global Constraints

- Work directly in the current clean `main` checkout because the user explicitly declined a worktree.
- Do not create a Git commit or push; each operation requires separate explicit user approval.
- Use Python 3.11 or later and prefer the existing WSL `.venv`.
- Do not add dependencies or Agent frameworks.
- Default tests use FakeModelProvider, do not read `.env`, do not access the network, and do not call the real DeepSeek API.
- Preserve DeepSeekProvider, ToolRuntime, PlanManager, TerminationPolicy, and provider-independent message boundaries.
- Keep DeepSeek thinking disabled; do not add `reasoning_content` in this task.
- Treat workspace controls as guardrails, not a system sandbox.
- Use `apply_patch` for source, test, and documentation edits.
- Each production behavior must have an observed failing test before implementation.

---

### Task 1: Typed task summaries and active-task session boundary

**Files:**
- Modify: `src/coding_agent/session.py`
- Modify: `tests/unit/test_types.py`

**Interfaces:**
- Consumes: existing strict JSON helpers and `SessionState` serialization.
- Produces: `TaskSummary`, `SessionState.task_summaries: list[TaskSummary]`, and `SessionState.active_task_start_index: int | None`.

- [ ] **Step 1: Write failing summary and session round-trip tests**

Add literal expectations that catch missing field validation, shallow list reuse, or omitted active-task state:

```python
def test_task_summary_round_trip_isolated_lists() -> None:
    summary = TaskSummary(
        user_request="fix parser",
        result="tests passed",
        files_changed=["src/parser.py"],
        verification_commands=["pytest tests/test_parser.py -q"],
        verification_results=["3 passed"],
        limitations=["coverage not run"],
    )
    payload = summary.to_dict()
    restored = TaskSummary.from_dict(payload)
    payload["files_changed"].append("unexpected.py")
    assert restored == summary
    assert restored.files_changed == ["src/parser.py"]


def test_session_round_trip_preserves_active_task_boundary() -> None:
    state = SessionState.new("/tmp/project")
    state.active_task_start_index = 2
    restored = SessionState.from_dict(state.to_dict())
    assert restored.active_task_start_index == 2
```

Update the existing nested session fixture to use `TaskSummary` rather than an untyped dictionary.

- [ ] **Step 2: Run tests and verify RED**

Run:

```bash
.venv/bin/python -m pytest tests/unit/test_types.py -q
```

Expected: collection fails because `TaskSummary` is not defined, or the new active-task field is absent. The failure must not be a syntax or fixture error.

- [ ] **Step 3: Implement strict TaskSummary and SessionState fields**

Implement the public shape:

```python
@dataclass(slots=True)
class TaskSummary:
    user_request: str
    result: str
    files_changed: list[str] = field(default_factory=list)
    verification_commands: list[str] = field(default_factory=list)
    verification_results: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "user_request": self.user_request,
            "result": self.result,
            "files_changed": list(self.files_changed),
            "verification_commands": list(self.verification_commands),
            "verification_results": list(self.verification_results),
            "limitations": list(self.limitations),
        }

    @classmethod
    def from_dict(cls, value: object) -> TaskSummary:
        mapping = _require_mapping(value, "TaskSummary")
        _require_exact_keys(
            mapping,
            {
                "user_request",
                "result",
                "files_changed",
                "verification_commands",
                "verification_results",
                "limitations",
            },
            "TaskSummary",
        )
        return cls(
            user_request=mapping["user_request"],
            result=mapping["result"],
            files_changed=mapping["files_changed"],
            verification_commands=mapping["verification_commands"],
            verification_results=mapping["verification_results"],
            limitations=mapping["limitations"],
        )
```

Validate exact keys, non-empty `user_request` and `result`, list type, and string elements. Copy every list in construction and serialization. Add `active_task_start_index` validation: `None` or a non-negative integer no greater than `len(messages)`.

- [ ] **Step 4: Run GREEN and affected compatibility tests**

Run:

```bash
.venv/bin/python -m pytest tests/unit/test_types.py tests/unit/test_plan_manager.py tests/unit/test_termination.py -q
```

Expected: all selected tests pass.

- [ ] **Step 5: Checkpoint without committing**

Record the RED and GREEN output for `docs/PROJECT_STATE.md`. Do not stage or commit.

---

### Task 2: Deterministic ConversationManager

**Files:**
- Create: `src/coding_agent/context/__init__.py`
- Create: `src/coding_agent/context/manager.py`
- Create: `tests/unit/test_context_manager.py`

**Interfaces:**
- Consumes: `SessionState`, `TaskSummary`, `Message`, `ToolCall`, `PlanItem`.
- Produces: `ConversationManager.build_context(state: SessionState) -> list[Message]` and context statistics in `state.context_statistics`.

- [ ] **Step 1: Write failing priority and history-isolation tests**

Build a literal over-budget state with an old completed task, a current plan, a failed tool result, and recent interaction. Assert:

```python
context = ConversationManager(
    max_context_chars=600,
    target_ratio=0.75,
    max_tool_message_chars=120,
).build_context(state)
text = "\n".join(message.content or "" for message in context)
assert "current request" in text
assert "step-1" in text
assert "latest-error" in text
assert "recent observation" in text
assert "old verbose detail" not in text
assert state.messages == original_messages
```

Name the protected mutations: reversing priority, writing synthetic messages into history, or re-sending prior raw tasks must fail.

- [ ] **Step 2: Write failing tool truncation and protocol-group tests**

Use one assistant message with a literal `ToolCall` and its matching tool result. Assert both are selected or both omitted. For an oversized tool message assert the returned content decodes to:

```python
{
    "truncated": True,
    "original_chars": 400,
    "head": "AAAAA",
    "tail": "ZZZZZ",
}
```

Also assert the original tool message remains unchanged.

- [ ] **Step 3: Write failing exhausted-budget test**

Create mandatory system/task/plan/error content larger than `max_context_chars` and assert:

```python
context = manager.build_context(state)
assert context
assert state.context_statistics["exhausted"] is True
assert state.context_statistics["estimated_chars"] > 100
```

- [ ] **Step 4: Run tests and verify RED**

Run:

```bash
.venv/bin/python -m pytest tests/unit/test_context_manager.py -q
```

Expected: collection fails because `coding_agent.context.manager` does not exist.

- [ ] **Step 5: Implement the manager with focused helpers**

Implement `ConversationManager.__init__(*, max_context_chars: int = 60_000, target_ratio: float = 0.75, max_tool_message_chars: int = 8_000) -> None` and `ConversationManager.build_context(state: SessionState) -> list[Message]` with the exact priority and statistics behavior from the design.

Use private helpers with one purpose each:

- `_clone_message(message: Message) -> Message` creates a deep internal-type copy through the message serialization boundary;
- `_estimate_message(message: Message) -> int` counts content plus deterministic serialized tool calls;
- `_truncate_tool_message(message: Message, maximum: int) -> Message` returns a bounded tool copy with head/tail metadata;
- `_current_interaction_groups(state: SessionState) -> list[list[Message]]` groups assistant tool calls with following tool results;
- `_render_plan(state: SessionState) -> Message | None`, `_render_recent_error(state: SessionState) -> Message | None`, and `_render_summaries(state: SessionState) -> Message | None` produce labeled synthetic system messages without writing them to history.

Validate positive integer budgets and finite ratio strictly between zero and one. Preserve assistant tool calls and corresponding tool results as a group. Populate literal context statistics keys documented in the design.

- [ ] **Step 6: Run GREEN and Ruff**

Run:

```bash
.venv/bin/python -m pytest tests/unit/test_context_manager.py tests/unit/test_types.py -q
.venv/bin/ruff check src/coding_agent/context src/coding_agent/session.py tests/unit/test_context_manager.py tests/unit/test_types.py
```

Expected: tests and Ruff pass.

- [ ] **Step 7: Checkpoint without committing**

Inspect `git diff --check` for the new slice and do not stage or commit.

---

### Task 3: Structured events and safe sinks

**Files:**
- Create: `src/coding_agent/observability/__init__.py`
- Create: `src/coding_agent/observability/events.py`
- Create: `tests/unit/test_events.py`

**Interfaces:**
- Consumes: `JsonValue` validation and standard text streams.
- Produces: `EventKind`, `AgentEvent`, `EventSink`, `NullEventSink`, `RecordingEventSink`, `ConsoleEventSink`, and `emit_safely`.

- [ ] **Step 1: Write failing event and recursive-redaction tests**

Use literal nested data and assert complete sanitized output:

```python
event = AgentEvent(
    kind=EventKind.MODEL_CALL_COMPLETED,
    timestamp="2026-08-28T00:00:00+00:00",
    session_id="session-1",
    data={
        "Authorization": "Bearer hidden",
        "config": {"api_key": "hidden", "total_tokens": 7},
        "message": "prefix marked-secret suffix",
    },
)
sink = RecordingEventSink(sensitive_values=["marked-secret"])
sink.emit(event)
assert sink.events[0]["data"] == {
    "Authorization": "[REDACTED]",
    "config": {"api_key": "[REDACTED]", "total_tokens": 7},
    "message": "prefix [REDACTED] suffix",
}
```

Add validation tests for empty sensitive values, invalid timestamps/data, and mutation isolation.

- [ ] **Step 2: Write failing Console and sink-failure isolation tests**

Assert ConsoleEventSink writes one concise line without the marked secret. Define a raising sink in the test and assert `emit_safely()` returns without propagating.

- [ ] **Step 3: Run tests and verify RED**

Run:

```bash
.venv/bin/python -m pytest tests/unit/test_events.py -q
```

Expected: collection fails because `coding_agent.observability.events` does not exist.

- [ ] **Step 4: Implement event types, sanitization, and sinks**

Implement the public boundaries:

```python
class EventKind(StrEnum):
    TASK_STARTED = "task_started"
    CONTEXT_BUILT = "context_built"
    STATE_TRANSITION = "state_transition"
    MODEL_CALL_STARTED = "model_call_started"
    MODEL_CALL_COMPLETED = "model_call_completed"
    MODEL_CALL_FAILED = "model_call_failed"
    MODEL_RETRY = "model_retry"
    TOOL_CALL_STARTED = "tool_call_started"
    TOOL_CALL_COMPLETED = "tool_call_completed"
    PLAN_UPDATED = "plan_updated"
    TASK_TERMINATED = "task_terminated"


@dataclass(frozen=True, slots=True)
class AgentEvent:
    kind: EventKind
    timestamp: str
    session_id: str | None
    data: dict[str, JsonValue]


```

Define `EventSink` as a runtime-checkable Protocol exposing `emit(event: AgentEvent) -> None`.

Sanitize recursively before storing or writing. Normalize key names by lowercasing and removing `-` and `_`; redact the exact credential key set without treating usage fields as credentials. `ConsoleEventSink` writes `[event_kind]` plus sanitized compact JSON data.

- [ ] **Step 5: Run GREEN and Ruff**

Run:

```bash
.venv/bin/python -m pytest tests/unit/test_events.py -q
.venv/bin/ruff check src/coding_agent/observability tests/unit/test_events.py
```

Expected: tests and Ruff pass.

- [ ] **Step 6: Checkpoint without committing**

Record results and do not stage or commit.

---

### Task 4: DeepSeek retry events without changing Provider contracts

**Files:**
- Modify: `src/coding_agent/models/deepseek.py`
- Modify: `tests/unit/test_deepseek_provider.py`

**Interfaces:**
- Consumes: `EventSink`, `AgentEvent`, `EventKind.MODEL_RETRY`, existing mapped `ModelProviderError`.
- Produces: optional `event_sink` constructor/from_config parameter and one event per actual retry.

- [ ] **Step 1: Write failing retry-event tests**

Reuse the existing SDK-style recoverable error fixture. Inject `RecordingEventSink` and assert two failed attempts followed by success produce exactly two `model_retry` events with literal attempt and delay values:

```python
assert [event["data"]["attempt"] for event in sink.events] == [1, 2]
assert [event["data"]["delay_seconds"] for event in sink.events] == [0.5, 1.0]
assert all("api_key" not in str(event).lower() for event in sink.events)
```

Add a non-retryable authentication test asserting no retry event.

- [ ] **Step 2: Run focused tests and verify RED**

Run:

```bash
.venv/bin/python -m pytest tests/unit/test_deepseek_provider.py -q
```

Expected: constructor rejects the unknown `event_sink` argument or no events are recorded.

- [ ] **Step 3: Implement optional retry observation**

Extend the existing `DeepSeekProvider.__init__` with the keyword-only argument `event_sink: EventSink | None = None`. Extend `DeepSeekProvider.from_config(config: AgentConfig, *, event_sink: EventSink | None = None) -> DeepSeekProvider` and forward the same sink to the constructor.

Before sleeping for a retry, call `emit_safely()` with error type, retryable flag, attempt, next attempt, delay, status code, and request ID. Do not include request messages, headers, client objects, or exception text.

- [ ] **Step 4: Run GREEN and existing contract isolation**

Run:

```bash
.venv/bin/python -m pytest tests/unit/test_deepseek_provider.py tests/unit/test_config.py -q
```

Expected: all selected tests pass without network access.

- [ ] **Step 5: Checkpoint without committing**

Run affected Ruff and do not stage or commit.

---

### Task 5: Controller context, summaries, events, and interrupt handling

**Files:**
- Modify: `src/coding_agent/agent/controller.py`
- Modify: `tests/integration/test_agent_loop.py`
- Modify: `tests/unit/test_termination.py` only if an existing termination assertion needs the newly populated context statistics.

**Interfaces:**
- Consumes: `ConversationManager`, event types/sink, `TaskSummary`, existing `TaskReport` and TerminationPolicy.
- Produces: model requests built from active context, one summary and termination event per task, and KeyboardInterrupt mapped to user cancellation.

- [ ] **Step 1: Write failing active-context integration test**

Seed state with a previous raw task and `TaskSummary`, run one FakeModel response, then assert the provider request contains the summary but not the old raw tool detail. Assert `state.messages` still retains the raw detail.

- [ ] **Step 2: Write failing summary and evidence-capture tests**

Use the existing successful plan/read-or-command/finish sequence. Assert exactly one TaskSummary with literal request, result, changed paths, verification command/result, and limitations. Add a model-failure path asserting one non-success summary.

- [ ] **Step 3: Write failing event-order and interrupt tests**

With RecordingEventSink assert the observable subsequence:

```python
[
    "task_started",
    "state_transition",
    "context_built",
    "model_call_started",
    "model_call_completed",
    "tool_call_started",
    "tool_call_completed",
    "task_terminated",
]
```

Use a Provider whose `complete()` raises `KeyboardInterrupt` and assert `TaskReport.stop_reason` is `user_cancelled`, phase is cancelled, and the session can run another task.

- [ ] **Step 4: Run focused tests and verify RED**

Run only the newly named nodes:

```bash
.venv/bin/python -m pytest \
  tests/integration/test_agent_loop.py::test_controller_sends_bounded_context_not_previous_raw_task \
  tests/integration/test_agent_loop.py::test_controller_records_one_typed_summary_with_evidence \
  tests/integration/test_agent_loop.py::test_controller_emits_ordered_lifecycle_events \
  tests/integration/test_agent_loop.py::test_keyboard_interrupt_becomes_user_cancelled_and_session_remains_reusable \
  -q
```

Expected: failures identify missing constructor dependencies, summary finalization, events, or KeyboardInterrupt handling.

- [ ] **Step 5: Refactor Controller through one finalization path**

Add keyword-only optional dependencies `conversation_manager: ConversationManager | None = None` and `event_sink: EventSink | None = None` to the existing Controller constructor without changing existing required arguments.

Add focused private methods:

- `_build_model_context(self) -> list[Message]` delegates to ConversationManager and emits statistics;
- `_emit(self, kind: EventKind, data: dict[str, JsonValue]) -> None` creates a timestamped event and uses `emit_safely`;
- `_record_tool_observation(self, call: ToolCall, result: ToolResult) -> None` records changed paths and verification evidence;
- `_finalize_task(self, task: str, report: TaskReport) -> TaskReport` appends exactly one TaskSummary, clears the active boundary, and emits termination.

Wrap `_run_task()` so every returned report goes through `_finalize_task()` exactly once. Catch `KeyboardInterrupt` separately from internal exceptions. Build context before each model call, check exhaustion before calling Provider, and preserve the existing full response/tool-result history.

- [ ] **Step 6: Run GREEN and Task 5 regressions**

Run:

```bash
.venv/bin/python -m pytest tests/unit/test_plan_manager.py tests/unit/test_termination.py tests/unit/test_tool_registry.py -q
.venv/bin/python -m pytest \
  tests/integration/test_agent_loop.py::test_controller_sends_bounded_context_not_previous_raw_task \
  tests/integration/test_agent_loop.py::test_controller_records_one_typed_summary_with_evidence \
  tests/integration/test_agent_loop.py::test_controller_emits_ordered_lifecycle_events \
  tests/integration/test_agent_loop.py::test_keyboard_interrupt_becomes_user_cancelled_and_session_remains_reusable \
  tests/integration/test_agent_loop.py::test_agent_rejects_finish_without_observed_verification_and_continues \
  tests/integration/test_agent_loop.py::test_agent_finishes_after_completed_plan_and_successful_verification \
  -q
```

Expected: all selected tests pass.

- [ ] **Step 7: Checkpoint without committing**

Run affected Ruff and `git diff --check`; do not stage or commit.

---

### Task 6: Continuous InteractiveSession and CLI entry point

**Files:**
- Create: `src/coding_agent/cli.py`
- Create: `tests/integration/test_cli_session.py`
- Modify: `pyproject.toml`
- Modify: `README.md`

**Interfaces:**
- Consumes: AgentConfig, DeepSeekProvider, ToolRuntime, SessionState, ConversationManager, ConsoleEventSink, AgentController.
- Produces: `InteractiveSession.run() -> int`, `InteractiveSession.handle_command(command: str) -> bool`, and `main(argv: Sequence[str] | None = None) -> int`.

- [ ] **Step 1: Write failing continuous-session test with real core components**

Use one SessionState, one AgentController, ToolRuntime, ConversationManager, and FakeModelProvider with two response sequences. Call `run_task()` twice through InteractiveSession and assert the second provider request contains the first TaskSummary but not its raw tool output.

- [ ] **Step 2: Write failing command-state tests**

Assert `/help` lists `/help`, `/clear`, `/exit`; `/clear` preserves `session_id` and `workspace_root` while clearing messages, summaries, plan, counters, active boundary and context statistics; `/exit` returns `False`; blank input does not call the Controller.

- [ ] **Step 3: Write failing EOF and Ctrl+C loop tests**

Inject input callables that raise EOFError and KeyboardInterrupt. Assert EOF returns zero, input Ctrl+C emits a cancellation message and continues to the next supplied `/exit`, and no partial user message is appended.

- [ ] **Step 4: Run the Task 6 CLI file and verify RED**

Run:

```bash
.venv/bin/python -m pytest tests/integration/test_cli_session.py -q
```

Expected: collection fails because `coding_agent.cli` does not exist.

- [ ] **Step 5: Implement InteractiveSession and main assembly**

Implement `InteractiveSession.__init__` with keyword-only `controller`, `state`, `input_fn=input`, and `output_fn=print`. Implement `handle_command(command: str) -> bool`, `run_task(task: str) -> TaskReport`, and `run() -> int` exactly as specified by the command and interruption tests.

Implement `main()` using argparse and `Path.resolve()`, then add:

```toml
[project.scripts]
coding-agent = "coding_agent.cli:main"
```

Do not add dependency installation or `.env` auto-loading. README must state that environment variables are exported by the user before invoking `coding-agent`.

- [ ] **Step 6: Run GREEN, CLI help smoke, and Ruff**

Run:

```bash
.venv/bin/python -m pytest tests/integration/test_cli_session.py -q
.venv/bin/python -m coding_agent.cli --help
.venv/bin/ruff check src/coding_agent/cli.py tests/integration/test_cli_session.py
```

Expected: tests pass, help exits zero without requiring an API Key, and Ruff passes.

- [ ] **Step 7: Checkpoint without committing**

Inspect status for only expected Task 6 files. Do not stage or commit.

---

### Task 7: Documentation synchronization and final lightweight verification

**Files:**
- Modify: `README.md`
- Modify: `docs/ARCHITECTURE.md`
- Modify: `docs/DEVELOPMENT.md`
- Modify: `docs/REQUIREMENTS.md`
- Modify: `docs/TESTING.md`
- Modify: `docs/PROJECT_STATE.md`
- Review: `docs/superpowers/specs/2026-08-28-task-6-context-cli-events-design.md`
- Review: `docs/superpowers/plans/2026-08-28-task-6-context-cli-events.md`

**Interfaces:**
- Consumes: only actually implemented behavior and recorded verification output.
- Produces: self-contained current documentation and a proposed Chinese commit message for user approval.

- [ ] **Step 1: Update user and architecture documentation**

Document the CLI command, environment requirements, session commands, character-budget limitation, task summaries, event redaction, Ctrl+C behavior, and lack of persistent session recovery. Do not claim Windows-native Bash support or complete sandboxing.

- [ ] **Step 2: Update requirement and test evidence**

Mark REQ-001, REQ-003, REQ-018 and REQ-019 implemented only for behaviors whose tests passed. Update the testing matrix with context priority, redaction, continuous session, clear/exit and retry-event scenarios. Keep unrun E2E and coverage items planned.

- [ ] **Step 3: Update PROJECT_STATE with exact evidence**

Record each RED/GREEN command, result count, platform, unexpected issues, known limits, unrun heavier tests, and Task 7 as the next milestone. Do not copy a commit hash that will become stale.

- [ ] **Step 4: Run final allowed targeted verification**

Run the exact targeted Task 6 set:

```bash
.venv/bin/python -m pytest \
  tests/unit/test_types.py \
  tests/unit/test_context_manager.py \
  tests/unit/test_events.py \
  tests/unit/test_deepseek_provider.py \
  tests/unit/test_plan_manager.py \
  tests/unit/test_termination.py \
  tests/unit/test_tool_registry.py \
  -q
```

Run the new CLI integration file and explicitly selected Controller nodes already approved by this plan; do not run the full integration directory, full suite, coverage, E2E, dependency install, or real API.

- [ ] **Step 5: Run static and repository checks**

Run:

```bash
.venv/bin/ruff check src/coding_agent/session.py src/coding_agent/context src/coding_agent/observability src/coding_agent/models/deepseek.py src/coding_agent/agent/controller.py src/coding_agent/cli.py tests/unit/test_types.py tests/unit/test_context_manager.py tests/unit/test_events.py tests/unit/test_deepseek_provider.py tests/integration/test_agent_loop.py tests/integration/test_cli_session.py
.venv/bin/python -m compileall -q src/coding_agent tests/unit/test_context_manager.py tests/unit/test_events.py tests/integration/test_cli_session.py
git diff --check
```

Scan tracked and expected untracked files for strong credential patterns while excluding `.env`, `.venv`, `.git`, caches and bytecode. Confirm `.env` remains ignored. List ignored caches/build artifacts separately and confirm none is staged or unexpectedly untracked.

- [ ] **Step 6: Review requirements against implementation**

Check the design sections one by one: typed summary, active boundary, mandatory context, grouped tool protocol, truncation, exhaustion, event types, redaction, retries, Controller integration, commands, EOF, Ctrl+C, compatibility and limitations. Resolve any code/document conflict before reporting.

- [ ] **Step 7: Report and request separate commit authorization**

Provide actual changes, RED/GREEN evidence, exact test commands/results, unrun tests, limitations, next task, and a complete Chinese commit title/body. Stop without staging, committing, or pushing.
