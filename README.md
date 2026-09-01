# CodingAgent

CodingAgent 是一个面向软件工程推免考核项目的 Linux-first Python 命令行编程智能体。项目将自行实现模型交互循环、对话历史与上下文管理、工具定义与本地执行、模型输出解析、循环终止和错误处理，不依赖任何现成 Agent 框架。

## 当前状态

项目已完成迭代二可靠交互工作台：DeepSeek/Fake Provider 使用同一完整流式协议，严格聚合文本、reasoning、多个工具调用、finish 和 usage；流正常结束却缺少 finish 时只丢弃当前草稿并重试该模型轮次一次，任何不完整工具参数都不会执行；一个项目可保存多个隔离会话，并通过连续 JSONL journal 和原子 snapshot 恢复；`plan`、`ask`、`accept_edits` 三种本地权限模式、版本化 Plan 审批、`ask_user`、协作式取消、plain CLI 和 Textual TUI 共用同一 Agent 核心。

每个任务必须先建立有效计划并由用户批准当前结构版本；生产 CLI/TUI 会向模型提供固定系统工作流约束，明确 Plan 只读探索、`update_plan`、`submit_plan`、审批后执行、验证和 `finish_task` 的顺序。只有 `finish_task` 同时满足计划全部完成和 Controller 实际观察到的成功验证证据时，才能正式成功。普通 assistant 文本仍只会以非成功的 `assistant_response` 停止循环。上下文保留历史摘要和当前任务的受限消息组，不重复发送此前任务的全部原始工具输出；`/context` 分开显示字符估算与最近 API 实际 usage。

Controller 向模型提供十个工具：`list_directory`、`read_file`、`search_text`、`write_file`、`replace_text`、`run_command`、`update_plan`、`submit_plan`、`ask_user` 和 `finish_task`。文件工具只接受工作区内的 POSIX 相对路径；修改和 Shell 先经过本地 PermissionGate，工作区越界、提权/系统/设备命令及删除工作区根目录属于不可审批硬拒绝。`finish_task` 只是完成请求，最终结果由 TerminationPolicy 裁决。

关键用户、assistant、计划、交互、权限和工具事实按会话写入用户状态目录；工具已经产生副作用但结果无法写入时，任务立即以 `persistence_ambiguous` 停止，明确提示工作区可能已改变，恢复后不会自动重跑该工具。实时界面事件与可靠 journal 是两条不同通道。

`run_command` 在登录环境内使用启用了 `errexit` 和 `pipefail` 的严格 Bash 执行任务命令：未被 `if`、`&&` 或 `||` 等条件结构显式处理的顺序命令或管道失败会保留非零退出码并停止后续命令，避免尾部成功命令掩盖验证失败。

## 核心能力

- 通过 DeepSeek API 调用支持 tool calling 的模型；
- 在 plain CLI 或 Textual TUI 中持续接收用户任务；
- 先生成结构化计划，再执行文件和 Bash 工具；
- 根据工具结果、测试失败和错误信息继续调整；
- 管理活动上下文，限制过长工具输出；
- 使用明确的成功、失败、超时和循环终止条件；
- 在宣布完成前检查计划状态和验证证据；
- 将所有文件操作限制在指定工作区内；
- 保存、列出、重命名、归档和恢复同项目的多个会话；
- 在副作用前进行可持久化审批，并支持取消模型流与 Shell 进程组。

## 设计原则

用户可见的主线是“规划、执行、验证”，底层核心是工程可靠性。系统采用分层单 Agent 状态机，不开发多 Agent、向量数据库或插件市场。Textual 只是可选交互前端，不进入 Controller、Provider、工具或持久化领域类型。当前主要适配 WSL2/Ubuntu 和原生 Linux。

本项目的路径限制、危险命令识别、超时和审批机制属于工作区级安全护栏，不是完整的系统级安全沙箱。

## 配置与运行方式

核心运行依赖为 OpenAI Python 客户端；Textual 是可选 `tui` extra；开发依赖为 pytest、pytest-cov 和 Ruff。当前在 WSL/Python 3.11 中使用的 uv 环境与可编辑安装命令为：

```bash
uv venv --python 3.11 .venv
uv pip install --python .venv/bin/python --editable=.[dev,tui]
```

不需要 TUI 时可安装 `--editable=.[dev]`；未安装 Textual 或在非 TTY 中运行会自动使用 plain CLI。

当前配置由 `AgentConfig.from_env()` 读取：

| 环境变量 | 必需 | 默认值 | 用途 |
|---|---|---|---|
| `DEEPSEEK_API_KEY` | 是 | 无 | DeepSeek 认证，可由进程环境或项目根目录 `.env` 提供，且不会进入配置对象的 `repr` |
| `DEEPSEEK_BASE_URL` | 否 | `https://api.deepseek.com` | OpenAI 兼容 Chat Completions 地址 |
| `DEEPSEEK_MODEL` | 否 | `deepseek-v4-flash` | 模型名 |
| `CODING_AGENT_MAX_ITERATIONS` | 否 | `20` | 单任务最大模型轮数 |
| `CODING_AGENT_COMMAND_TIMEOUT` | 否 | `30` | Bash 命令超时秒数 |

CLI 启动时会根据已安装的 `coding_agent` 源码位置定位 CodingAgent 项目根目录，并自动读取该目录中的 `.env`。只读取上表五个配置字段，已有进程环境变量优先；文件值不会写回全局 `os.environ`。因此可以从目标项目目录启动而不传工作区参数，此时当前目录就是 Agent 工作区：

```bash
cd /path/to/target-project
/path/to/CodingAgent/.venv/bin/python -m coding_agent.cli
```

也可以显式传入工作区，或在已安装脚本入口后直接运行：

```bash
.venv/bin/python -m coding_agent.cli /path/to/project
coding-agent /path/to/project
```

`.env` 支持空行、整行注释、普通 `KEY=VALUE` 以及成对单引号或双引号；不执行变量插值或 Shell 语法。若项目根目录没有 `.env`，CLI 仍可使用已经导出的环境变量。真实 `.env` 必须保持未入库。

交互 TTY 且已安装 `tui` extra 时默认启动 Textual；`--plain` 强制行式界面，`--tui` 强制 TUI，条件不满足会明确失败。plain CLI 会连续呈现同一响应的文本增量，不按 token 逐行刷屏。`--new` 新建会话，`--resume ID` 恢复指定会话，`--continue` 恢复最近活动会话。

交互命令包括 `/help`、`/plan`、`/context`、`/status`、`/new`、`/sessions`、`/resume ID`、`/rename TITLE`、`/archive`、`/clear` 和 `/exit`。`/clear` 写入历史边界并清空活动上下文，但不删除 journal 或回滚工作区。任务期间 Ctrl+C 设置取消令牌；Provider 在 chunk 边界关闭流，Shell 终止进程组，但底层网络迭代器若阻塞仍取决于 SDK 返回控制。

活动上下文默认以 60,000 字符预算和 75% 目标占用构造，单个 tool 消息在上下文副本中最多保留 8,000 字符并带头尾截断元数据。字符数是确定性近似，不是厂商精确 token 计算。会话默认保存在 `${XDG_STATE_HOME:-~/.local/state}/coding-agent`，按规范工作区摘要和 session UUID 隔离；当前 `WorkspaceBinding` 只实现共享工作区，不自动创建 Git worktree。

真实 API Key 不得写入仓库、journal、README 或演示视频。DeepSeekProvider 默认启用 thinking；可通过 `DEEPSEEK_THINKING=disabled` 关闭，也接受 `enabled/disabled`、`true/false`、`1/0` 和 `on/off`。内部 assistant `reasoning_content` 会严格序列化、恢复、裁剪并在工具调用历史中回传；plain CLI 与 TUI 只显示简短中文分析状态，不输出原始 reasoning。

## 隔离演示项目

`tests/fixtures/demo_projects/happy_path` 保存唯一的不可变演示基线：一个故意只实现小写转换的用户名规范化函数，目标是补齐去除首尾空白、分隔符归一化和无效输入检查。基线测试稳定为 `3 failed`，正确修复后为 `3 passed`。

真实 Agent 和 CLI 测试通过 `tests.support.demo_projects.prepare_demo_project()` 创建新的 `tests/.demo_runs/` 副本，拒绝覆盖已有目录并保留每次运行现场；黄金基线不会被 Agent 直接修改。该运行目录已被 Git 忽略，不能作为提交内容。

## 文档导航

- `AGENTS.md`：AI 协作和审批规则；
- `docs/REQUIREMENTS.md`：题目要求、项目需求和验收条件；
- `docs/ARCHITECTURE.md`：组件、状态机、数据流和安全模型；
- `docs/DEVELOPMENT.md`：开发、测试和 Git 工作流；
- `docs/TESTING.md`：测试分层、场景和轻重测试边界；
- `docs/PROJECT_STATE.md`：当前实际状态和下一步；
- `docs/ROADMAP.md`：每日安排和完整实施计划；
- `docs/decisions/`：重要架构决策记录。

## 考核交付约束

最终交付包括题目发布后新建的公开 Git 仓库、1000 汉字以内的 `README.txt`，以及 2 分钟以内且不超过 200 MB 的 MP4 演示视频。提交压缩包只包含 `README.txt` 和视频，并以本人姓名命名。截止时间为北京时间 2026 年 9 月 2 日 24:00。

## 文档维护

当安装命令、可用功能、环境变量、支持平台或安全边界发生变化时更新本文。所有“已实现”表述必须能够由当前代码和验证记录证明。
