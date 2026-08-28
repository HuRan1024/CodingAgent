# CodingAgent 隔离演示项目

本目录保存真实 API 和端到端测试使用的不可变黄金基线。当前只保留经用户确认的 `happy_path` 场景。

测试不得让 CodingAgent 直接修改这里的文件。每次运行应调用 `tests.support.demo_projects.prepare_demo_project()`，把场景复制到一个尚不存在的临时目录，再把该副本作为 CLI 工作区。复制工具拒绝覆盖已有目录，因此失败或中断后的现场可以保留，新一轮测试仍能从黄金基线创建独立副本。

场景目录中的 `scenario_tests.py` 特意不采用主项目默认的 `test_*.py` 名称，避免主项目 pytest 收集一个设计上应当初始失败的演示测试。进入场景副本后，其 `pyproject.toml` 会显式收集该文件。
