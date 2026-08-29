# CodingAgent

CodingAgent 是一个面向软件工程推免考核项目的 Linux-first Python 命令行编程智能体。项目将自行实现模型交互循环、对话历史与上下文管理、工具定义与本地执行、模型输出解析、循环终止和错误处理，不依赖任何现成 Agent 框架。

## 当前状态

项目已完成工程骨架、内部类型、确定性 FakeModel、统一工具运行时、文件与 Bash 工具、工作区级安全护栏、DeepSeekProvider、规划执行验证状态机、受限活动上下文、结构化事件和持续交互 CLI。Provider 已能在非思考模式下转换内部消息与工具 Schema，解析普通文本、多个工具调用、finish reason 和 usage，并对网络、限流及服务端错误实施最多三次调用的有限重试；相关本地测试已在 Python 3.11 中通过。

当前 CLI 可在同一进程内连续处理多个任务，并支持 `/help`、`/clear` 和 `/exit`。每个任务保留完整进程内消息，同时生成类型化摘要；后续模型请求只携带历史摘要和当前任务的受限上下文，不重复发送此前任务的全部原始工具输出。DeepSeek 普通文本、工具调用、工具结果回传和控制工具 Schema 已通过真实 API 契约测试；每个任务必须先建立有效计划，只有 `finish_task` 同时满足计划全部完成和 Controller 实际观察到的成功验证证据时，才能正式成功。普通 assistant 文本仍只会以非成功的 `assistant_response` 停止循环。

Controller 向模型提供八个工具：`list_directory`、`read_file`、`search_text`、`write_file`、`replace_text`、`run_command`、`update_plan` 和 `finish_task`。文件工具只接受工作区内的 POSIX 相对路径；危险命令因尚无审批界面会返回 `approval_required`，不会启动子进程。`finish_task` 只是完成请求，最终结果由 TerminationPolicy 裁决。

`run_command` 在登录环境内使用启用了 `errexit` 和 `pipefail` 的严格 Bash 执行任务命令：未被 `if`、`&&` 或 `||` 等条件结构显式处理的顺序命令或管道失败会保留非零退出码并停止后续命令，避免尾部成功命令掩盖验证失败。

## 目标能力

- 通过 DeepSeek API 调用支持 tool calling 的模型；
- 在一个 CLI 进程中持续接收用户任务；
- 先生成结构化计划，再执行文件和 Bash 工具；
- 根据工具结果、测试失败和错误信息继续调整；
- 管理活动上下文，限制过长工具输出；
- 使用明确的成功、失败、超时和循环终止条件；
- 在宣布完成前检查计划状态和验证证据；
- 将所有文件操作限制在指定工作区内。

## 设计原则

用户可见的主线是“规划、执行、验证”，底层核心是工程可靠性。系统采用分层单 Agent 状态机，不开发多 Agent、GUI、向量数据库或插件市场。第一版主要适配 WSL2/Ubuntu 和原生 Linux。

本项目的路径限制、危险命令识别、超时和审批机制属于工作区级安全护栏，不是完整的系统级安全沙箱。

## 配置与运行方式

运行依赖为 OpenAI Python 客户端，开发依赖为 pytest、pytest-cov 和 Ruff。当前在 WSL/Python 3.11 中验证过的 uv 环境与可编辑安装命令为：

```bash
uv venv --python 3.11 .venv
uv pip install --python .venv/bin/python --editable=.[dev]
```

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

交互命令：`/help` 显示帮助，`/clear` 清空进程内消息、摘要、计划和计数但不回滚工作区文件，`/exit` 或 EOF 正常退出。输入阶段 Ctrl+C 取消本次输入并继续；同步模型调用期间能否立即中断仍取决于 Python 和底层 SDK。

活动上下文默认以 60,000 字符预算和 75% 目标占用构造，单个 tool 消息在上下文副本中最多保留 8,000 字符并带头尾截断元数据。字符数是确定性近似，不是厂商精确 token 计算。完整历史、摘要和事件仅在当前进程内保存；当前没有持久日志或退出后会话恢复。

真实 API Key 不得写入仓库、日志、README 或演示视频。DeepSeekProvider 当前显式关闭思考模式，因为思考模式的工具调用还要求保存并逐轮回传 `reasoning_content`，而第一版内部 `Message` 尚未包含该字段。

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
