# ADR-0001：采用 Linux-first 运行平台

## 文档上下文

- 项目：CodingAgent
- 状态：已接受
- 日期：2026-08-27
- 决策范围：开发、测试和演示的主要操作系统

## 背景

编程智能体需要频繁执行 Shell 命令、管理子进程、处理路径和解释退出码。项目开发周期短，没有跨平台硬性要求，但开发者主要使用 Windows 环境。

## 备选方案

1. Windows 原生 PowerShell：与当前桌面环境一致，但模型生成的命令经常偏向 Bash，CMD、PowerShell 和 POSIX 语义存在差异。
2. WSL2/Ubuntu 或原生 Linux：Bash、Git、Python 工具链和子进程行为更统一。
3. 同时正式支持 Windows 和 Linux：覆盖更广，但需要额外适配命令、路径、权限和测试矩阵。

## 决定

第一版采用 Linux-first，主要在 WSL2/Ubuntu 或原生 Linux 中开发和演示。文件工具尽量使用跨平台 Python 标准库，但 BashTool 只承诺 Linux 语义。仓库和代码不得写死 `/mnt/d` 等本机路径。

## 理由

- 降低命令执行和权限语义的不确定性；
- 与模型常见 Bash 输出更一致；
- Python、Git、pytest 和 Ruff 工具链成熟；
- 将有限时间集中在题目要求的 Agent 核心逻辑。

## 代价与限制

Windows 原生 PowerShell 用户不能假设第一版直接兼容。若工作副本位于 WSL 挂载的 NTFS 目录，仍可能遇到权限、性能或换行问题，建议使用 WSL Linux 文件系统。

## 重新评估条件

只有核心功能、测试、演示和交付均稳定且仍有充足缓冲时，才考虑 Windows 原生适配。

## 验证与维护

验证 README、开发命令和测试环境是否以 Linux/WSL 为准，且不存在本机绝对路径。平台支持范围变化时更新本文和架构文档。
