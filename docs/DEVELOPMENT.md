# CodingAgent 开发与协作流程

## 文档上下文

- 项目：CodingAgent
- 用途：定义环境、开发循环、质量门禁、文档同步和 Git 审批流程
- 适用范围：所有代码、测试、文档和交付准备工作
- 当前状态：迭代一与迭代二 Task 9 至 Task 15 已实现；进入最终交付准备
- 最后核对日期：2026-08-30
- 权威内容：开发方法、轻重测试边界、commit 和 push 审批规则

## 1. 开发环境

主要开发与演示环境为 WSL2/Ubuntu 或原生 Linux。Python 版本要求为 3.11 及以上。仓库不应依赖 `/mnt/d` 等本机特定路径；若使用 WSL，优先把工作副本放在 Linux 文件系统中。

核心运行依赖为 OpenAI Python 客户端，用于调用 DeepSeek 的 OpenAI 兼容 Chat Completions API。Textual 作为可选 `tui` extra 声明；Task 14 经用户授权已在当前开发环境安装 Textual 8.2.8，未安装该 extra 或非 TTY 时 plain CLI 仍可用。开发依赖包括 pytest、pytest-cov 和 Ruff；安装命令及当前验证边界记录在 README 和 `docs/PROJECT_STATE.md`。

## 2. 配置和凭据

已实现以下环境变量：

```text
DEEPSEEK_API_KEY
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-v4-flash
CODING_AGENT_MAX_ITERATIONS=20
CODING_AGENT_COMMAND_TIMEOUT=30
```

只有 `DEEPSEEK_API_KEY` 必需；空白可选值回落到上述默认值，非法数值在 Agent 循环启动前报错。CLI 根据源码位置读取 CodingAgent 项目根目录的 `.env`，只接收上述五个字段，随后以进程环境中的同名值覆盖文件值；加载结果直接传给 `AgentConfig`，不修改全局 `os.environ`。真实 API Key 只能存在于进程环境或未入库本地配置。`.env.example` 只能包含变量名、空 Key 和非敏感默认值。开发、测试、异常报告、终端截图和视频均不得泄露凭据；若凭据曾被提交，必须立即作废更换，而不是只删除文件。

## 3. 开发方法

采用需求追踪、垂直切片、测试先行和每日集成：

```text
选择一个需求
  -> 明确接口和验收行为
  -> 写失败测试
  -> 运行测试确认失败原因正确
  -> 实现最小功能
  -> 运行针对性测试
  -> 接入当前可运行闭环
  -> 同步相关文档和项目状态
  -> 汇报结果并请求后续授权
```

当前第一版闭环已使用 FakeModelProvider 跑通“CLI 输入、模型响应、工具执行、结果回传、任务摘要和终止”。新增恢复或演示场景仍应先用 FakeModelProvider 确定性复现，再在单独授权后进行真实 API 或端到端验证，避免把远程波动混入核心调试。

### 3.1 迭代二固定开发顺序（已完成）

```text
Task 9  严格领域契约
  -> Task 10 完整流式 Provider
  -> Task 11 多会话持久化
  -> Task 12 权限、Plan 与 ask_user
  -> Task 13 ApplicationRunner 与取消
  -> Task 14 Textual TUI
  -> Task 15 离线集成与文档收口
```

这个顺序是已经执行的接口依赖，不是每日任务表。跨层类型先在 Task 9 定义，Provider 和持久化分别在 Task 10、Task 11 稳定后进入 runner 和 TUI；界面没有拼接 SDK chunk、直接读写 Controller 内部状态或复制权限规则。每个任务的详细文件、接口和测试步骤见 `docs/superpowers/plans/2026-08-29-iteration-2-reliable-workbench.md`。

`tests/integration/test_requirement_matrix.py` 是必须需求的自动追踪入口：它从 `docs/REQUIREMENTS.md` 提取所有“必须”项，当前覆盖 REQ-001 至 REQ-030，要求每项声明负责组件、正常路径测试和失败或边界路径测试，并校验引用文件及测试函数真实存在。新增、删除或重编号必须需求时，应在同一改动中更新该矩阵。

## 4. 任务完成定义

一项功能只有满足以下条件才能标记完成：

- 需求和范围明确；
- 正常路径实现；
- 典型错误路径处理；
- 相关针对性测试通过；
- 已接入 Agent 主循环或明确属于独立基础组件；
- 运行日志能够解释行为；
- 文档和需求状态同步；
- 没有凭据、临时数据或意外生成物进入仓库；
- 尚未运行的较重验证被明确记录。

未执行获批的重测试不妨碍完成一个小实现步骤，但不得把“局部测试通过”表述成“整个系统已验证”。

## 5. 测试审批边界

### 5.1 默认可运行的轻量检查

轻量检查必须不联网、不调用真实 DeepSeek API、不修改业务数据，并预计约 1 分钟内完成。示例：

```bash
ruff check src/coding_agent/tools/files.py tests/unit/test_file_tools.py
pytest tests/unit/test_file_tools.py -q
```

命令仅为计划示例；实际文件创建后才能作为真实验证命令使用。

### 5.2 必须先获用户确认的较重测试

- 全部集成测试；
- 全部端到端测试；
- 全量覆盖率；
- 真实 DeepSeek API 契约或演示测试；
- 依赖安装；
- 会修改演示项目的测试；
- 预计超过约 1 至 2 分钟的命令。

请求确认时必须提供：确切命令、目的、预计耗时、是否联网、是否产生 API 费用、是否修改文件。

## 6. Git 工作流

`main` 应保持可运行。可以使用短生命周期分支，例如：

```text
feat/agent-loop
feat/tool-runtime
feat/context-management
test/e2e-scenarios
docs/final-delivery
```

提交应小而有意义，示例：

```text
初始化 Python 工程与质量工具
实现经过校验的工具分发
补充工作区路径逃逸测试
接入 DeepSeek 模型提供商
修复超时命令进程组清理
记录上下文裁剪决策
```

提交标题和正文使用中文；每次提交的具体内容仍需在执行前单独交由用户确认。

强制审批：

1. 准备提交前，先汇报变更文件、差异摘要、已运行测试和尚未运行测试。
2. 明确询问是否执行本次 `git commit`。
3. 只有用户明确批准后才能提交。
4. 提交完成不代表可以推送；必须再次汇报提交 ID 和目标远程分支。
5. 明确询问是否执行本次 `git push`。
6. 不得把一次许可延伸到后续提交、推送、标签或发布。

禁止 rebase 或 force push 已推送历史。截止时间之后不得再向参赛仓库推送。

## 7. 文档同步

单一事实来源：

| 信息 | 权威文档 |
|---|---|
| 需求和验收 | `docs/REQUIREMENTS.md` |
| 架构和数据流 | `docs/ARCHITECTURE.md` |
| 迭代二范围与验收 | `docs/ITERATION_2.md` |
| 开发和审批规则 | 本文 |
| 测试场景 | `docs/TESTING.md` |
| 当前实际状态 | `docs/PROJECT_STATE.md` |
| 总体计划 | `docs/ROADMAP.md` |
| 架构选择原因 | `docs/decisions/` |

每份文档必须包含用途、范围、状态、核对日期、验证方式和更新触发条件。不得写“按此前讨论”“沿用之前方案”等依赖外部聊天的内容。

## 8. 每日结束流程

```text
今日目标：
实际完成：
未完成及原因：
修改范围：
轻量测试及结果：
尚未运行的较重测试：
风险和已知问题：
明日第一项任务：
是否建议运行较重测试：
是否建议 commit：
是否建议 push：
```

更新 `docs/PROJECT_STATE.md` 后，再向用户提供上述报告。没有用户授权时，停在报告阶段。

## 9. 验证与维护

当 Python 版本、环境变量、开发工具、迭代顺序、测试边界、分支策略或审批规则变化时更新本文。验证时应检查示例命令对应文件是否存在、命令是否已实际运行，以及本文是否与 `AGENTS.md`、`docs/ITERATION_2.md` 一致。
