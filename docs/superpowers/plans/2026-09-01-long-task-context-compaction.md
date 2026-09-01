# 长任务上下文压缩与连续执行 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让 CodingAgent 根据模型上下文窗口自动压缩活动任务，并跨滚动执行周期持续、可恢复地完成复杂开发任务。

**Architecture:** Provider 暴露严格模型能力，ConversationManager 以 Token 预算返回压力状态；Controller 在安全边界创建权威检查点并使用可降级的语义摘要压缩旧交互。任务无固定总时限，每 60 轮持久化检查点并自动续跑，重启后由用户确认恢复。

**Tech Stack:** Python 3.11、dataclass、现有 DeepSeek/OpenAI 客户端、SessionJournal/Snapshot、Textual、pytest、Ruff。

**Spec:** `docs/superpowers/specs/2026-09-01-long-task-context-compaction-design.md`

## Global Constraints

- 不引入 Agent 框架或新的运行时依赖。
- 默认输出预算为 32,768 token，任务总时限为无限制，每周期 60 轮。
- 工具事实、Plan、权限和验证证据不能由模型摘要覆盖。
- 不自动重放副作用不明确的工具。
- 旧 Snapshot 和 Journal 必须可恢复。
- 每次 commit 和真实 API 验证都需要单独授权，因此本计划不自动执行 commit。

---

### Task 1: 模型能力和动态 Token 预算

**Files:**
- Create: `src/coding_agent/models/capabilities.py`
- Modify: `src/coding_agent/models/base.py`
- Modify: `src/coding_agent/models/deepseek.py`
- Modify: `src/coding_agent/config.py`
- Modify: `src/coding_agent/cli.py`
- Test: `tests/unit/test_config.py`
- Test: `tests/unit/test_deepseek_provider.py`
- Test: `tests/unit/test_context_manager.py`

**Interfaces:**
- Produces: `ModelCapabilities`, `TokenBudget`, `ModelProvider.capabilities`。
- Produces: `AgentConfig.max_output_tokens`, `context_window_tokens`, `task_timeout_seconds`。

- [x] 写失败测试：已知 DeepSeek 模型返回 1,048,576 token 能力；未知模型回退 65,536；环境变量覆盖窗口和 32K 输出。
- [x] 运行三个定向测试文件并记录缺少类型和配置字段的失败。
- [x] 实现不可变 `ModelCapabilities` 及预算公式，校验所有数值和比例。
- [x] DeepSeek 请求增加 `max_tokens=config.max_output_tokens`，Provider 暴露能力。
- [x] 将能力注入 ConversationManager，运行定向测试至通过。

### Task 2: 活动检查点和向后兼容持久化

**Files:**
- Modify: `src/coding_agent/session.py`
- Modify: `src/coding_agent/persistence/recorder.py`
- Modify: `src/coding_agent/persistence/journal.py`
- Modify: `src/coding_agent/persistence/store.py`
- Test: `tests/unit/test_session_state.py`
- Test: `tests/unit/test_session_journal.py`
- Test: `tests/unit/test_session_store.py`

**Interfaces:**
- Produces: `ActiveTaskCheckpoint.to_dict/from_dict`。
- Produces: `SessionRecorder.record_context_checkpoint(checkpoint)`。

- [x] 写失败测试：检查点严格序列化；旧 Snapshot 缺少字段仍能加载；损坏检查点被拒绝。
- [x] 运行定向测试并确认失败来自缺少检查点契约。
- [x] 实现检查点数据类型和 SessionState 可选字段。
- [x] 增加 Journal 检查点事件和原子 Snapshot 恢复，不改变旧事件含义。
- [x] 运行三个持久化测试文件至通过。

### Task 3: 混合式压缩和两阶段硬限恢复

**Files:**
- Create: `src/coding_agent/context/compactor.py`
- Modify: `src/coding_agent/context/manager.py`
- Modify: `src/coding_agent/agent/controller.py`
- Modify: `src/coding_agent/models/base.py`
- Test: `tests/unit/test_context_manager.py`
- Test: `tests/unit/test_context_compactor.py`
- Test: `tests/integration/test_agent_loop.py`

**Interfaces:**
- Produces: `ContextPressure`, `ContextBuildResult`。
- Produces: `ContextCompactor.compact(state, boundary) -> ActiveTaskCheckpoint`。
- Consumes: `ModelCapabilities`、权威 Controller 观察和 SessionRecorder。

- [x] 写失败测试：80% 触发、50% 目标、最近交互原子保留、语义摘要非法时确定性降级、压缩后仍超限才终止。
- [x] 运行定向测试并记录旧字符预算和直接耗尽行为。
- [x] 实现 Token 估算、usage 校准和 `ContextBuildResult`。
- [x] 实现权威检查点构造、无工具语义摘要校验和确定性降级。
- [x] Controller 在 API 调用前处理 `compact_required`，持久化后重建上下文。
- [x] 运行上下文及 Agent 循环定向测试至通过。

### Task 4: 滚动执行周期和安全恢复

**Files:**
- Modify: `src/coding_agent/agent/termination.py`
- Modify: `src/coding_agent/agent/controller.py`
- Modify: `src/coding_agent/application/runner.py`
- Modify: `src/coding_agent/config.py`
- Test: `tests/unit/test_application_runner.py`
- Test: `tests/integration/test_agent_loop.py`
- Test: `tests/integration/test_cli_session.py`

**Interfaces:**
- Produces: `task_timeout_seconds: float | None`。
- Produces: 执行周期切换事件、一次性错误恢复和无进展指纹。

- [x] 写失败测试：`0` 解析为无限时限；第 60 轮写检查点并续跑；累计轮次不终止；连续两个无进展周期才停止。
- [x] 写失败测试：进程恢复不创建“请继续”新任务；批准签名匹配时恢复执行；歧义工具不重放。
- [x] 实现可选总时限和周期/累计计数。
- [x] 实现错误阈值首次恢复、第二次终止及周期无进展保护。
- [x] ApplicationRunner 增加显式恢复入口并保持打开会话无副作用。
- [x] 运行三个定向测试文件至通过。

### Task 5: TUI 状态、命令与文档收口

**Files:**
- Modify: `src/coding_agent/commands.py`
- Modify: `src/coding_agent/ui/tui/view_model.py`
- Modify: `src/coding_agent/ui/tui/widgets.py`
- Modify: `src/coding_agent/ui/tui/app.py`
- Modify: `docs/ARCHITECTURE.md`
- Modify: `docs/REQUIREMENTS.md`
- Modify: `docs/PROJECT_STATE.md`
- Test: `tests/unit/test_tui_view_model.py`
- Test: `tests/unit/test_tui_commands.py`
- Test: `tests/integration/test_tui_app.py`

**Interfaces:**
- Consumes: 上下文统计、检查点事件、执行周期事件和 ApplicationRunner 恢复入口。
- Produces: `/compact`、扩展 `/context`、恢复 Surface。

- [x] 写失败测试：上下文展示 Token 窗口/阈值；`/compact` 在工具原子区间延迟；恢复 Surface 打开时不调用模型。
- [x] 实现 reducer 字段和紧凑中文状态，不显示模型原始摘要过程。
- [x] 实现继续执行/结束任务动作和 `/compact` 命令。
- [x] 同步架构、需求和项目状态，明确兼容及未运行的真实验证。
- [x] 运行受影响测试文件、Ruff、format check、compileall 和 `git diff --check`；不运行全量测试或真实 API。

## Self-Review

- 规格中的动态预算、混合压缩、滚动周期、恢复边界、TUI 和兼容性分别由 Task 1 至 Task 5 覆盖。
- 所有跨任务接口均在首次产出任务中命名，后续只消费已定义接口。
- 提交和真实 API 操作明确排除，遵守仓库单独授权规则。
