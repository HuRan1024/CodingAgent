"""Frontend-independent slash-command metadata."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SlashCommandSpec:
    name: str
    usage: str
    description_zh: str
    description_en: str
    requires_idle: bool = True

    def __post_init__(self) -> None:
        for field_name in ("name", "usage", "description_zh", "description_en"):
            value = getattr(self, field_name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"SlashCommandSpec.{field_name} must be a non-empty string")
        if not self.name.startswith("/") or any(character.isspace() for character in self.name):
            raise ValueError("SlashCommandSpec.name must be one slash command")
        if type(self.requires_idle) is not bool:
            raise TypeError("SlashCommandSpec.requires_idle must be a boolean")


SLASH_COMMANDS = (
    SlashCommandSpec("/help", "/help", "显示全部命令", "Show this help", False),
    SlashCommandSpec("/new", "/new", "创建并切换到新会话", "Create and switch to a new session"),
    SlashCommandSpec(
        "/sessions",
        "/sessions",
        "浏览项目会话",
        "List sessions for this project",
        False,
    ),
    SlashCommandSpec(
        "/resume",
        "/resume <session-id>",
        "恢复项目中的会话",
        "Resume a session from this project",
    ),
    SlashCommandSpec("/rename", "/rename <title>", "重命名当前会话", "Rename the current session"),
    SlashCommandSpec("/archive", "/archive", "归档当前会话", "Archive the current session"),
    SlashCommandSpec(
        "/clear",
        "/clear",
        "清除活动上下文并保留日志",
        "Clear active context while retaining its journal",
    ),
    SlashCommandSpec("/plan", "/plan", "查看当前计划", "Show the current plan", False),
    SlashCommandSpec(
        "/compact",
        "/compact",
        "在安全边界压缩当前任务上下文",
        "Compact the active task context at a safe boundary",
        False,
    ),
    SlashCommandSpec(
        "/context",
        "/context",
        "查看上下文与最近用量",
        "Show context estimate, trimming, and last API usage",
        False,
    ),
    SlashCommandSpec(
        "/status",
        "/status",
        "查看项目与会话状态",
        "Show current project and session",
        False,
    ),
    SlashCommandSpec("/exit", "/exit", "退出会话", "Exit the session"),
)


def filter_commands(value: str) -> tuple[SlashCommandSpec, ...]:
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    token = value.strip().split(maxsplit=1)[0].lower()
    if not token.startswith("/"):
        return ()
    return tuple(command for command in SLASH_COMMANDS if command.name.startswith(token))


def render_plain_help() -> str:
    width = max(len(command.usage) for command in SLASH_COMMANDS) + 2
    lines = ["Available commands:"]
    lines.extend(
        f"  {command.usage:<{width}}{command.description_en}" for command in SLASH_COMMANDS
    )
    return "\n".join(lines)
