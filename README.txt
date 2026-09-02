CodingAgent

公开仓库：https://github.com/HuRan1024/CodingAgent

项目简介
CodingAgent 是自主实现的 Linux-first Python 编程智能体，不依赖 Agent 框架。它默认接入 DeepSeek API，自行实现对话与上下文管理、流式响应解析、工具执行、终止和错误处理，并完成“规划、执行、验证”闭环。

环境与安装
建议使用 WSL2/Ubuntu 或原生 Linux、Python 3.11 及以上版本和 uv：
git clone https://github.com/HuRan1024/CodingAgent.git
cd CodingAgent
uv venv --python 3.11 .venv
uv pip install --python .venv/bin/python --editable='.[tui]'
cp .env.example .env
在 .env 中填写 DEEPSEEK_API_KEY。

运行
/path/to/CodingAgent/.venv/bin/python -m coding_agent.cli /path/to/project
处于交互式终端且安装有 Textual 时默认进入 TUI；--plain 使用行式界面，--continue 恢复最近会话。

特色功能
1. 流式聚合文本、reasoning、usage 和多工具调用；工具调用在参数校验后才执行。
2. 规划—执行—验证闭环。计划须经版本化审批；完成前必须满足计划状态与实际验证证据。
3. 文件操作与 Bash 工具具有工作区限制、权限检测、超时机制、输出上限和取消能力。
4. 同项目支持多个隔离会话，以 JSONL journal 和原子 snapshot 恢复；关键记录失败时会在副作用前停止；若结果持久化不明确，则停止任务且不自动重放工具。
5. 上下文预算估计、历史摘要存储、工具输出截断及上下文压缩。

结构：src/coding_agent 为核心，tests 为测试，docs 为设计与状态文档。

必要说明
主要适配 Linux/WSL2，不保证 Windows 原生命令兼容；安全护栏不是系统沙箱，请仅在可信工作区运行。当前为单 Agent、单活动任务。