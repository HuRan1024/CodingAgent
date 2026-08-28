# CodingAgent

CodingAgent 是一个面向软件工程推免考核项目的 Linux-first Python 命令行编程智能体。项目将自行实现模型交互循环、对话历史与上下文管理、工具定义与本地执行、模型输出解析、循环终止和错误处理，不依赖任何现成 Agent 框架。

## 当前状态

项目已完成工程骨架、内部类型、确定性 FakeModel、统一工具运行时、五个文件工具、Bash 工具、工作区级安全护栏、环境配置、DeepSeekProvider，以及规划、执行、验证状态机。Provider 已能在非思考模式下转换内部消息与工具 Schema，解析普通文本、多个工具调用、finish reason 和 usage，并对网络、限流及服务端错误实施最多三次调用的有限重试；相关本地测试已在 Python 3.11 中通过。

当前产物是可导入、可测试的 Python 核心库，还没有用户交互 CLI。DeepSeek 普通文本响应与单次工具调用已通过真实 API 契约测试；每个任务现在必须先建立有效计划，只有 `finish_task` 同时满足计划全部完成、非空验证说明和 Controller 实际观察到的成功验证工具结果时，才能正式成功。普通 assistant 文本仍只会以非成功的 `assistant_response` 停止循环。

Controller 向模型提供八个工具：`list_directory`、`read_file`、`search_text`、`write_file`、`replace_text`、`run_command`、`update_plan` 和 `finish_task`。文件工具只接受工作区内的 POSIX 相对路径；危险命令因尚无审批界面会返回 `approval_required`，不会启动子进程。`finish_task` 只是完成请求，最终结果由 TerminationPolicy 裁决。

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

## 配置与计划中的运行方式

运行依赖为 OpenAI Python 客户端，开发依赖为 pytest、pytest-cov 和 Ruff。当前在 WSL/Python 3.11 中验证过的 uv 环境与可编辑安装命令为：

```bash
uv venv --python 3.11 .venv
uv pip install --python .venv/bin/python --editable=.[dev]
```

当前配置由 `AgentConfig.from_env()` 读取：

| 环境变量 | 必需 | 默认值 | 用途 |
|---|---|---|---|
| `DEEPSEEK_API_KEY` | 是 | 无 | DeepSeek 认证，只从进程环境读取且不会进入配置对象的 `repr` |
| `DEEPSEEK_BASE_URL` | 否 | `https://api.deepseek.com` | OpenAI 兼容 Chat Completions 地址 |
| `DEEPSEEK_MODEL` | 否 | `deepseek-v4-flash` | 模型名 |
| `CODING_AGENT_MAX_ITERATIONS` | 否 | `20` | 单任务最大模型轮数 |
| `CODING_AGENT_COMMAND_TIMEOUT` | 否 | `30` | Bash 命令超时秒数 |

可复制 `.env.example` 查看变量名和非敏感默认值，但项目不会自动读取 `.env` 文件。最终 CLI 预计采用以下形式，具体入口以 CLI 实现后的文档为准：

```bash
export DEEPSEEK_API_KEY="your-api-key"
coding-agent --workspace /path/to/project
```

真实 API Key 不得写入仓库、日志、README 或演示视频。DeepSeekProvider 当前显式关闭思考模式，因为思考模式的工具调用还要求保存并逐轮回传 `reasoning_content`，而第一版内部 `Message` 尚未包含该字段。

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
