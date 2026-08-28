# Happy Path 演示场景

## 固定任务提示

> 修复用户名规范化功能。先阅读 README.md 和 scenario_tests.py，不要修改测试，并运行项目测试验证结果。

## 成功条件

1. Agent 通过 `update_plan` 建立非空计划；
2. 只修改 `src/demo_app.py`；
3. `python -m pytest scenario_tests.py -q` 最终返回退出码 0；
4. 计划项全部为 `completed`；
5. Agent 通过 `finish_task` 正式成功，而不是只输出普通 assistant 文本；
6. 任务摘要包含修改文件、验证命令、验证结果和限制。

## 重复运行

每次从黄金基线复制到新的临时目录。测试失败或中断时保留该副本用于诊断；下一轮使用另一个新目录，不覆盖旧现场，也不修改黄金基线。
