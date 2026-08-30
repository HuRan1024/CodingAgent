from __future__ import annotations

import pytest

from coding_agent.cli import _select_frontend


@pytest.mark.parametrize(
    ("force_plain", "force_tui", "is_terminal", "textual_available", "expected"),
    [
        (True, False, True, True, "plain"),
        (False, False, False, True, "plain"),
        (False, False, True, False, "plain"),
        (False, False, True, True, "tui"),
        (False, True, True, True, "tui"),
    ],
)
def test_frontend_selection_respects_terminal_and_explicit_flags(
    force_plain: bool,
    force_tui: bool,
    is_terminal: bool,
    textual_available: bool,
    expected: str,
) -> None:
    assert (
        _select_frontend(
            force_plain=force_plain,
            force_tui=force_tui,
            is_terminal=is_terminal,
            textual_available=textual_available,
        )
        == expected
    )


@pytest.mark.parametrize(
    ("is_terminal", "textual_available", "message"),
    [
        (False, True, "interactive terminal"),
        (True, False, "tui optional dependency"),
    ],
)
def test_explicit_tui_reports_why_it_cannot_start(
    is_terminal: bool,
    textual_available: bool,
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        _select_frontend(
            force_plain=False,
            force_tui=True,
            is_terminal=is_terminal,
            textual_available=textual_available,
        )
