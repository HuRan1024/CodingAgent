import pytest
from demo_app import normalize_username


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("  Alice Smith  ", "alice-smith"),
        ("Project___Lead", "project-lead"),
    ],
)
def test_normalize_username_collapses_separators(
    value: str,
    expected: str,
) -> None:
    assert normalize_username(value) == expected


def test_normalize_username_rejects_input_without_letters_or_numbers() -> None:
    with pytest.raises(ValueError, match="letter or number"):
        normalize_username(" _ - ")
