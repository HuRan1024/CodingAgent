from coding_agent.commands import filter_commands, render_plain_help
from coding_agent.presentation import format_tool_call_summary


def test_slash_commands_filter_in_stable_order_with_bilingual_descriptions() -> None:
    matches = filter_commands("/re")

    assert [command.name for command in matches] == ["/resume", "/rename"]
    assert matches[0].description_zh == "恢复项目中的会话"
    assert matches[0].description_en == "Resume a session from this project"
    assert matches[0].usage == "/resume <session-id>"


def test_plain_help_keeps_existing_english_cli_contract() -> None:
    help_text = render_plain_help()

    assert help_text.startswith("Available commands:\n")
    assert "  /help                 Show this help" in help_text
    assert "  /resume <session-id>  Resume a session from this project" in help_text
    assert help_text.endswith("  /exit                 Exit the session")


def test_tool_call_summary_exposes_safe_targets_but_not_content_or_commands() -> None:
    assert format_tool_call_summary("read_file", {"path": "src/app.py"}) == "读取 src/app.py"
    assert format_tool_call_summary("search_text", {"query": "secret", "path": "src"}) == (
        "在 src 中搜索"
    )
    assert (
        format_tool_call_summary(
            "write_file",
            {"path": "notes.txt", "content": "private contents"},
        )
        == "写入 notes.txt"
    )
    assert (
        format_tool_call_summary(
            "run_command",
            {"command": "echo token=private"},
        )
        == "运行命令"
    )
