# Task 5 Reliable Termination Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement a plan-driven agent state machine whose only successful exit is an evidence-backed `finish_task` decision.

**Architecture:** Keep `AgentController` as the sole orchestrator. Isolate phase transitions in `AgentStateMachine`, atomic plan validation in `PlanManager`, model-facing control calls in ordinary tools, and all stop/success decisions in `TerminationPolicy`; preserve the existing provider-independent types and sequential ToolRuntime boundary.

**Tech Stack:** Python 3.11, standard library dataclasses and enums, pytest, Ruff, existing FakeModelProvider and ToolRuntime.

**Spec:** `docs/superpowers/specs/2026-08-28-task-5-reliable-termination-design.md`

## Global Constraints

- Linux-first; verification uses the repository WSL `.venv` and Python 3.11.
- Do not add an Agent framework or a JSON Schema dependency.
- Do not change DeepSeekProvider or expose SDK objects to the agent core.
- Production changes follow RED, verified RED, minimal GREEN, verified GREEN.
- Default tests do not access the network, call DeepSeek, install dependencies, or modify business data.
- Run only named integration nodes unless the user separately approves the complete integration file.
- Do not commit or push without separate explicit user approval; this plan uses review checkpoints instead of automatic commit steps.
- Preserve all user changes and keep errors free of credentials and internal stack details.

---

### Task 1: Agent phase state machine

**Files:**
- Create: `src/coding_agent/agent/state.py`
- Test: `tests/unit/test_plan_manager.py`

**Interfaces:**
- Consumes: `coding_agent.models.types.AgentPhase`.
- Produces: `InvalidTransition`, `AgentStateMachine.phase`, and `AgentStateMachine.transition_to(target) -> AgentPhase`.

- [ ] **Step 1: Write state-machine failure tests**

Add the first tests to `tests/unit/test_plan_manager.py`:

```python
import pytest

from coding_agent.agent.state import AgentStateMachine, InvalidTransition
from coding_agent.models.types import AgentPhase


def test_state_machine_rejects_planning_to_completed_without_mutating_phase():
    machine = AgentStateMachine(AgentPhase.PLANNING)

    with pytest.raises(InvalidTransition, match="planning.*completed"):
        machine.transition_to(AgentPhase.COMPLETED)

    assert machine.phase is AgentPhase.PLANNING


@pytest.mark.parametrize(
    ("start", "target"),
    [
        (AgentPhase.INITIALIZING, AgentPhase.PLANNING),
        (AgentPhase.PLANNING, AgentPhase.EXECUTING),
        (AgentPhase.EXECUTING, AgentPhase.VERIFYING),
        (AgentPhase.VERIFYING, AgentPhase.EXECUTING),
        (AgentPhase.VERIFYING, AgentPhase.COMPLETED),
        (AgentPhase.EXECUTING, AgentPhase.CANCELLED),
        (AgentPhase.PLANNING, AgentPhase.FAILED),
    ],
)
def test_state_machine_accepts_declared_transitions(start, target):
    machine = AgentStateMachine(start)

    assert machine.transition_to(target) is target
    assert machine.phase is target
```

These tests catch an omitted transition-table guard and mutation-before-validation.

- [ ] **Step 2: Verify RED**

Run:

```powershell
wsl bash -lc 'cd /mnt/d/workAndExperiments/CodingAgent && .venv/bin/python -m pytest tests/unit/test_plan_manager.py -q'
```

Expected: collection fails because `coding_agent.agent.state` does not exist.

- [ ] **Step 3: Implement the minimal state machine**

Create `state.py` with a private mapping from each phase to its allowed targets. Coerce constructor and transition arguments through `AgentPhase`, reject transitions not present in the mapping, and assign `_phase` only after validation:

```python
class InvalidTransition(ValueError):
    pass


class AgentStateMachine:
    def __init__(self, phase: AgentPhase | str) -> None: ...

    @property
    def phase(self) -> AgentPhase: ...

    def transition_to(self, target: AgentPhase | str) -> AgentPhase: ...
```

The terminal phases have empty allowed-target sets. Every active phase additionally allows `FAILED` and `CANCELLED`.

- [ ] **Step 4: Verify GREEN**

Run the Task 1 command again. Expected: all state-machine tests pass.

- [ ] **Step 5: Review checkpoint**

Inspect `git diff -- src/coding_agent/agent/state.py tests/unit/test_plan_manager.py`. Do not commit; record the RED and GREEN outputs for the final report.

---

### Task 2: Atomic PlanManager

**Files:**
- Create: `src/coding_agent/planning/__init__.py`
- Create: `src/coding_agent/planning/manager.py`
- Modify: `tests/unit/test_plan_manager.py`

**Interfaces:**
- Consumes: `SessionState`, `PlanItem`, and `PlanStatus`.
- Produces: `PlanValidationError`, `PlanManager.update(items) -> tuple[PlanItem, ...]`, `PlanManager.is_complete`, `PlanManager.has_plan`, `PlanManager.history`, and `PlanManager.reset()`.

- [ ] **Step 1: Add failing plan validation tests**

Define a small literal helper that constructs `PlanItem`, then add independent tests for duplicate IDs, two `in_progress` items, empty plans, invalid status transition, removal of an unfinished item, accepted reopen of a completed item, and atomicity. The atomicity test must snapshot dictionaries rather than reuse mutable PlanItem objects:

```python
def test_plan_update_is_atomic_when_one_transition_is_invalid(tmp_path):
    state = SessionState.new(tmp_path)
    manager = PlanManager(state)
    manager.update([item("one", PlanStatus.PENDING), item("two", PlanStatus.PENDING)])
    before = [entry.to_dict() for entry in state.current_plan]

    with pytest.raises(PlanValidationError):
        manager.update(
            [
                item("one", PlanStatus.COMPLETED),
                item("two", PlanStatus.IN_PROGRESS),
            ]
        )

    assert [entry.to_dict() for entry in state.current_plan] == before


def test_plan_allows_completed_item_to_reopen_for_failed_verification(tmp_path):
    state = SessionState.new(tmp_path)
    manager = PlanManager(state)
    manager.update([item("one", PlanStatus.IN_PROGRESS)])
    manager.update([item("one", PlanStatus.COMPLETED)])

    updated = manager.update([item("one", PlanStatus.IN_PROGRESS)])

    assert updated[0].status is PlanStatus.IN_PROGRESS
```

Also verify that mutating a returned item or input list cannot change a stored history snapshot.

- [ ] **Step 2: Verify RED**

Run the Task 1 command. Expected: failures identify missing `coding_agent.planning.manager` behavior.

- [ ] **Step 3: Implement PlanManager**

Implement validation in this order: materialize and clone inputs, require at least one item, detect duplicate IDs, enforce at most one `in_progress`, compare every existing ID against the explicit transition map, reject removal of existing `pending`, `in_progress`, or `blocked` items, then replace `state.current_plan` with fresh `PlanItem.from_dict()` clones. Append a separately cloned tuple to history only after the replacement is valid.

Use these transitions exactly:

```python
_PLAN_TRANSITIONS = {
    PlanStatus.PENDING: {PlanStatus.PENDING, PlanStatus.IN_PROGRESS, PlanStatus.BLOCKED},
    PlanStatus.IN_PROGRESS: set(PlanStatus),
    PlanStatus.BLOCKED: {PlanStatus.PENDING, PlanStatus.IN_PROGRESS, PlanStatus.BLOCKED},
    PlanStatus.COMPLETED: {PlanStatus.IN_PROGRESS, PlanStatus.COMPLETED},
}
```

`reset()` clears the current plan and history at the explicit start of a new task. `is_complete` is true only for a nonempty plan whose items are all completed.

- [ ] **Step 4: Verify GREEN and mutation resistance**

Run the Task 1 command again. Expected: all phase and plan tests pass. Mentally mutate each transition and the atomic replacement; each mutation must be caught by a named test.

- [ ] **Step 5: Review checkpoint**

Inspect only the planning/state diff. Do not commit.

---

### Task 3: Nested schema validation and control tools

**Files:**
- Create: `src/coding_agent/tools/control.py`
- Modify: `src/coding_agent/tools/registry.py`
- Modify: `tests/unit/test_tool_registry.py`
- Create: `tests/unit/test_termination.py`

**Interfaces:**
- Consumes: `ToolSpec`, `ToolOutcome`, `ToolExecutionError`, `PlanManager`, and JSON-compatible arguments.
- Produces: `FinishRequest`, `UpdatePlanTool`, and `FinishTaskTool`.

- [ ] **Step 1: Write failing recursive-schema tests**

Add a test-only tool whose schema contains an array of objects with enum status. Assert that valid nested arguments execute, while a non-array, non-object item, unknown nested field, invalid enum, and empty array each return `invalid_arguments` without running the tool.

```python
class NestedTool(RecordingTool):
    spec = ToolSpec(
        name="nested",
        description="Exercise nested validation",
        parameters={
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "minItems": 1,
                    "items": {
                        "type": "object",
                        "properties": {"status": {"type": "string", "enum": ["pending"]}},
                        "required": ["status"],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["items"],
            "additionalProperties": False,
        },
    )
```

- [ ] **Step 2: Verify recursive-schema RED**

Run:

```powershell
wsl bash -lc 'cd /mnt/d/workAndExperiments/CodingAgent && .venv/bin/python -m pytest tests/unit/test_tool_registry.py -q'
```

Expected: nested valid input is rejected or invalid nested input reaches the tool because `_validate_value` only handles scalar types.

- [ ] **Step 3: Implement recursive validation**

Extend `_validate_value` without changing the public Runtime API. Validate `enum` after type validation, recurse into object properties using the existing required/additional-property rules, recurse through array items, and enforce integer `minItems`. Produce paths such as `items[0].status` in issues. Keep existing scalar behavior unchanged.

- [ ] **Step 4: Verify schema GREEN**

Run the Task 3 schema command again. Expected: all registry tests pass.

- [ ] **Step 5: Write failing control-tool tests**

In `test_termination.py`, create a real `PlanManager` and execute `UpdatePlanTool` through ToolRuntime. Assert that a valid array updates `SessionState.current_plan`, an invalid transition returns `invalid_plan`, and `FinishTaskTool` returns exactly the normalized payload but has no success/termination API:

```python
def test_finish_tool_only_returns_a_completion_request(tmp_path):
    result = runtime_with(FinishTaskTool(), tmp_path).execute(
        ToolCall(
            id="finish-1",
            name="finish_task",
            arguments={
                "summary": "Implemented the fix",
                "verification": "Targeted tests passed",
                "limitations": "Full suite not run",
            },
        )
    )

    assert result.success is True
    assert result.data == {
        "summary": "Implemented the fix",
        "verification": "Targeted tests passed",
        "limitations": "Full suite not run",
    }
```

- [ ] **Step 6: Verify control-tool RED**

Run:

```powershell
wsl bash -lc 'cd /mnt/d/workAndExperiments/CodingAgent && .venv/bin/python -m pytest tests/unit/test_termination.py -q'
```

Expected: collection fails because `coding_agent.tools.control` does not exist.

- [ ] **Step 7: Implement control tools**

`UpdatePlanTool.run()` must convert each nested mapping with `PlanItem.from_dict()`, call the manager, and translate `TypeError`, `ValueError`, and `PlanValidationError` into `ToolExecutionError("invalid_plan", ...)` without exposing a traceback. `FinishTaskTool.run()` must construct an immutable `FinishRequest` and return `request.to_dict()` only.

- [ ] **Step 8: Verify control-tool GREEN**

Run the Task 3 control-tool command. Expected: all current control-tool tests pass.

- [ ] **Step 9: Review checkpoint**

Inspect registry and control-tool changes. Confirm no external dependency was added. Do not commit.

---

### Task 4: TerminationPolicy and verification evidence

**Files:**
- Create: `src/coding_agent/agent/termination.py`
- Modify: `tests/unit/test_termination.py`

**Interfaces:**
- Consumes: `SessionState`, `ToolCall`, `ToolResult`, and `FinishRequest`.
- Produces: `TerminationReason`, `TerminationDecision`, and `TerminationPolicy` with `reset()`, `observe_action(call)`, `observe_tool_result(state, call, result)`, `evaluate(state, iterations, cancel_requested)`, and `evaluate_finish(state, request)`.

- [ ] **Step 1: Write failing finish-decision tests**

Cover each missing condition separately: empty plan, pending plan, empty summary, empty verification, and no observed evidence. Then prove success only after observing a real qualifying result:

```python
def test_finish_succeeds_only_with_completed_plan_and_observed_evidence(tmp_path):
    state = completed_state(tmp_path)
    policy = TerminationPolicy(clock=lambda: 10.0)
    policy.reset()
    call = ToolCall(id="check-1", name="run_command", arguments={"command": "pytest -q"})
    result = ToolResult(
        call_id="check-1",
        tool_name="run_command",
        success=True,
        data={"exit_code": 0, "stdout": "1 passed", "stderr": ""},
        metadata={"timed_out": False},
    )
    policy.observe_tool_result(state, call, result)

    decision = policy.evaluate_finish(
        state,
        FinishRequest("Implemented", "pytest: 1 passed", "Full suite not run"),
    )

    assert decision.should_stop is True
    assert decision.reason is TerminationReason.SUCCESS
    assert decision.succeeded is True
```

Add table-driven negative evidence cases: nonzero command, timed-out command, failed read, successful write/replace/update, and text-only completion.

- [ ] **Step 2: Write failing non-success termination tests**

Each test activates exactly one condition and asserts one reason: cancellation, context exhaustion, total timeout, consecutive tool errors, repeated canonical action, maximum iterations, model failure, and internal error. Add a precedence test with all policy checks active and expect `USER_CANCELLED`.

Use a mutable fake clock instead of sleeping:

```python
now = [100.0]
policy = TerminationPolicy(total_timeout_seconds=5.0, clock=lambda: now[0])
policy.reset()
now[0] = 105.0
assert policy.evaluate(state, iterations=1).reason is TerminationReason.TOTAL_TIMEOUT
```

For repeated actions, supply dictionaries with different insertion order and assert canonical JSON treats them as identical.

- [ ] **Step 3: Verify termination RED**

Run the Task 3 control-tool command. Expected: collection fails because `coding_agent.agent.termination` does not exist.

- [ ] **Step 4: Implement TerminationPolicy**

Define `TerminationDecision` as a frozen dataclass with `should_stop`, `reason`, `succeeded`, `error_type`, and `message`. Provide constructors for continue, stop, and completion rejection so impossible combinations are not created ad hoc.

Use `time.monotonic` by default. `reset()` records the start time and clears action/evidence state. `observe_action()` hashes `{"name": call.name, "arguments": call.arguments}` using `json.dumps(..., sort_keys=True, separators=(",", ":"))`. `observe_tool_result()` updates `state.consecutive_error_count`, resets it on success, and records only the approved verification tool outcomes. `evaluate()` applies the exact precedence from the design. `evaluate_finish()` checks completion fields, `PlanManager`-equivalent plan completeness, and nonempty observed evidence.

Model and internal failures use explicit factory methods; internal error messages are fixed and sanitized.

- [ ] **Step 5: Verify termination GREEN**

Run the Task 3 control-tool command. Expected: all control and termination tests pass with no sleep or network use.

- [ ] **Step 6: Review checkpoint**

Check every `TerminationReason` has a named test and every realistic condition mutation fails at least one test. Do not commit.

---

### Task 5: Integrate planning and termination into AgentController

**Files:**
- Modify: `src/coding_agent/agent/controller.py`
- Modify: `tests/integration/test_agent_loop.py`

**Interfaces:**
- Consumes: all interfaces produced by Tasks 1-4 plus the existing `ModelProvider`, `SessionState`, and `ToolRuntime`.
- Produces: `AgentController.cancel()`, evidence-backed `run_task()`, `TaskReport`, and compatibility alias `LoopStopReason = TerminationReason`.

- [ ] **Step 1: Adapt existing loop tests and add failing Task 5 nodes**

Preserve the ordered-tool-result assertion but prepend a valid `update_plan` call before `echo`. Ensure maximum-iteration inputs use distinct action arguments or an injected repetition threshold so the tested reason remains unique.

Add named nodes for:

```text
test_agent_rejects_execution_before_plan
test_agent_rejects_finish_without_observed_verification_and_continues
test_agent_finishes_after_completed_plan_and_successful_verification
test_plain_assistant_text_never_reports_success
test_agent_cancel_stops_without_calling_model
test_agent_maps_unexpected_controller_failure_to_internal_error
```

The success response queue must explicitly perform: `update_plan(in_progress)`, a fake `run_command` returning exit code 0, `update_plan(completed)`, then `finish_task`. Assert the report fields, final phase, request count, control-tool schemas, and tool-result feedback.

- [ ] **Step 2: Verify Controller RED with named nodes**

Run only the new nodes, for example:

```powershell
wsl bash -lc 'cd /mnt/d/workAndExperiments/CodingAgent && .venv/bin/python -m pytest tests/integration/test_agent_loop.py::test_agent_rejects_execution_before_plan tests/integration/test_agent_loop.py::test_agent_rejects_finish_without_observed_verification_and_continues tests/integration/test_agent_loop.py::test_agent_finishes_after_completed_plan_and_successful_verification tests/integration/test_agent_loop.py::test_plain_assistant_text_never_reports_success -q'
```

Expected: failures show the old Controller starts in EXECUTING, lacks control tools, and can never report success.

- [ ] **Step 3: Implement task lifecycle initialization**

At construction, create one PlanManager and register manager-bound `UpdatePlanTool` plus `FinishTaskTool`, rejecting conflicting pre-registered control names. At each `run_task`, reset task plan, policy, iteration count, error count, and state machine; preserve a cancellation requested before entry so the task can stop before its first Provider call, then clear that request after producing the cancellation report. Append the user message and transition `INITIALIZING -> PLANNING` only when the task was not already cancelled.

Provide a private `_transition()` that updates both the state machine and `SessionState.phase`, and private report helpers that map successful, cancelled, and failed terminal phases consistently.

- [ ] **Step 4: Implement ordered tool processing**

Before non-control execution in PLANNING, synthesize a failed `ToolResult` with `plan_required`. Execute all other calls through Runtime. After a successful first plan update, transition to EXECUTING. On finish, normalize the request from the runtime result, apply `evaluate_finish`, and either:

- replace the result with `completion_requirements_not_met`, append it, return to EXECUTING, and continue; or
- append the successful tool result, enter COMPLETED, and return a successful TaskReport immediately.

Record action signatures before execution and observe only the final ToolResult after Controller post-processing. Check the general termination decision before each model call, after the model response, and after each tool result.

- [ ] **Step 5: Implement exception and text paths**

Provider exceptions become `MODEL_FAILURE` with the Provider's already-sanitized message. Unexpected Controller exceptions become `INTERNAL_ERROR` with a fixed public message. A no-tool assistant response becomes `ASSISTANT_RESPONSE`, `succeeded` remains false, and the task phase becomes FAILED. `cancel()` sets a task-local flag checked before any Provider call and at tool boundaries.

- [ ] **Step 6: Verify Controller GREEN with named nodes**

Run the exact named-node command from Step 2, then separately run the three pre-existing test nodes by full node ID. Both commands are targeted checks, not authorization to run the full integration file.

- [ ] **Step 7: Run affected unit regression tests**

Run:

```powershell
wsl bash -lc 'cd /mnt/d/workAndExperiments/CodingAgent && .venv/bin/python -m pytest tests/unit/test_plan_manager.py tests/unit/test_termination.py tests/unit/test_tool_registry.py -q'
```

Expected: all affected unit tests pass.

- [ ] **Step 8: Review checkpoint**

Inspect the Controller diff for direct SDK, filesystem, or subprocess access; none is allowed. Do not commit.

---

### Task 6: Synchronize self-contained project documentation

**Files:**
- Modify: `README.md`
- Modify: `docs/ARCHITECTURE.md`
- Modify: `docs/REQUIREMENTS.md`
- Modify: `docs/DEVELOPMENT.md`
- Modify: `docs/TESTING.md`
- Modify: `docs/PROJECT_STATE.md`
- Modify if implementation changes the confirmed design: `docs/superpowers/specs/2026-08-28-task-5-reliable-termination-design.md`

**Interfaces:**
- Consumes: actual code, test names, and fresh command results from Tasks 1-5.
- Produces: self-contained current-state and verification documentation without duplicated dynamic facts.

- [ ] **Step 1: Update feature status only from implemented behavior**

README must list eight Controller-visible tools and explain evidence-backed success. REQUIREMENTS must change REQ-012 through REQ-016 only to the degree proved by tests, preserving any remaining caveat. ARCHITECTURE must replace future-tense Task 5 descriptions with actual interfaces and evidence rules. DEVELOPMENT must state Task 1 through Task 5 implementation status. TESTING must mark only executed matrix rows as passed and name the exact new coverage.

- [ ] **Step 2: Update PROJECT_STATE last**

Record actual files, actual test commands and counts, known limitations, unrun heavy tests, and Task 6 as the next roadmap task. Do not copy a transient commit hash or remote claim. Explicitly retain that full integration, end-to-end, coverage, dependency installation, and real API tests were not run unless separately authorized.

- [ ] **Step 3: Documentation consistency review**

Search for stale statements that planning or `finish_task` are unimplemented:

```powershell
rg -n "计划管理.*尚未实现|finish_task.*尚未实现|正式成功终止尚未实现|Task 1 至 Task 4" README.md docs
```

Every remaining match must be intentionally historical or corrected. Do not mark Task 6 context/events/CLI behavior as implemented.

- [ ] **Step 4: Review checkpoint**

Inspect only documentation changes and confirm each dynamic fact has one authoritative home. Do not commit.

---

### Task 7: Fresh verification and handoff

**Files:**
- Verify all files changed in Tasks 1-6.
- Do not create tracked reports, caches, credentials, or build output.

**Interfaces:**
- Consumes: completed implementation and documentation.
- Produces: fresh evidence for the final user report and a proposed Chinese commit message.

- [ ] **Step 1: Run targeted unit tests**

```powershell
wsl bash -lc 'cd /mnt/d/workAndExperiments/CodingAgent && .venv/bin/python -m pytest tests/unit/test_plan_manager.py tests/unit/test_termination.py tests/unit/test_tool_registry.py -q'
```

Record exit code, elapsed time, and pass/fail count.

- [ ] **Step 2: Run only named Controller integration nodes**

Run all Task 5 node IDs individually in one pytest invocation. Do not invoke `pytest tests/integration` or the entire integration file without separate approval.

- [ ] **Step 3: Run Ruff on affected files**

```powershell
wsl bash -lc 'cd /mnt/d/workAndExperiments/CodingAgent && .venv/bin/ruff check src/coding_agent/agent src/coding_agent/planning src/coding_agent/tools/control.py src/coding_agent/tools/registry.py tests/unit/test_plan_manager.py tests/unit/test_termination.py tests/unit/test_tool_registry.py tests/integration/test_agent_loop.py'
```

- [ ] **Step 4: Run compile and diff checks**

```powershell
wsl bash -lc 'cd /mnt/d/workAndExperiments/CodingAgent && .venv/bin/python -m compileall -q src/coding_agent tests/unit/test_plan_manager.py tests/unit/test_termination.py tests/integration/test_agent_loop.py'
git diff --check
```

- [ ] **Step 5: Inspect credentials and generated files**

Use read-only `rg`/`git status` checks to find strong API-key patterns, tracked or untracked `.env` files, `__pycache__`, `.pyc`, coverage files, build directories, and egg-info. Distinguish ignored expected local artifacts from unexpected Git-visible files; never print a real secret value.

- [ ] **Step 6: Reconcile requirements and inspect final diff**

Compare the implementation against every acceptance condition in the design and Task 5. Run `git diff --stat`, `git diff --name-status`, and `git status --short --branch --untracked-files=all`. Report any unmet item instead of claiming completion.

- [ ] **Step 7: Prepare the handoff without committing**

Report actual modifications, exact commands and results, unrun heavy tests, limitations, next task, and a complete Chinese commit title/body. Ask separately whether to execute that commit. Even after an approved commit, do not push without a new explicit authorization.
