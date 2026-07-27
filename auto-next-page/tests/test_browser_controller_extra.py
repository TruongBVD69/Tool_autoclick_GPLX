from __future__ import annotations

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from browser_controller import (  # noqa: E402
    BrowserAutomationError,
    parse_timer_from_countdown_text,
    parse_timer_from_network_payload,
    timer_from_epoch_end_time,
)


def test_parse_timer_from_countdown_text_three_numbers() -> None:
    value = parse_timer_from_countdown_text("0 8 29")

    assert (value.hours, value.minutes, value.seconds) == (0, 8, 29)


def test_parse_timer_from_countdown_text_rejects_too_short() -> None:
    with pytest.raises(BrowserAutomationError):
        parse_timer_from_countdown_text("0 8")


def test_parse_timer_from_network_payload_end_time_epoch() -> None:
    value = timer_from_epoch_end_time(748.0, now=0.0)

    assert (value.hours, value.minutes, value.seconds) == (0, 12, 28)
