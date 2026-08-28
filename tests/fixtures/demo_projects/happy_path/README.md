# 用户名规范化演示项目

## 项目内容

这是一个不访问网络、没有运行时依赖的微型 Python 项目。核心文件 `src/demo_app.py` 提供 `normalize_username(value)`，用于把用户输入转换为适合作为账号标识的规范字符串。

## 目标功能

- 去掉输入首尾的空白；
- 把字母转换为小写；
- 把连续的空白、下划线或连字符合并为一个 `-`；
- 如果规范化后没有字母或数字，则抛出 `ValueError`；
- 不修改 `scenario_tests.py`。

黄金基线中的实现故意只完成了小写转换，因此项目测试初始稳定失败。CodingAgent 应先创建计划，读取项目和测试，修改实现，运行测试，并在计划完成且观察到成功验证后调用 `finish_task`。

## 项目文件

- `src/demo_app.py`：待修复实现；
- `scenario_tests.py`：三个目标行为测试；
- `SCENARIO.md`：固定任务提示和演示步骤；
- `scenario.json`：供自动化测试读取的场景元数据；
- `pyproject.toml`：隔离的 pytest 收集配置。

## 本地验证

在场景副本中、已激活主项目 Python 3.11 虚拟环境后运行：

```bash
python -m pytest scenario_tests.py -q
```

黄金基线预期结果是 `3 failed`；正确修复后预期是 `3 passed`。不要在本目录原地修复，应始终使用隔离副本。
