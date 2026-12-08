from __future__ import annotations

import pytest
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from browser_timer import (  # noqa: E402
    BrowserAutomationError,
    parse_timer_from_countdown_text,
    parse_timer_from_network_payload,
    parse_timer_from_visible_text,
    timer_from_epoch_end_time,
    timer_from_remaining_seconds,
)


def test_countdown_widget_accepts_three_numbers() -> None:
    value = parse_timer_from_countdown_text("0 8 29")
    assert (value.hours, value.minutes, value.seconds) == (0, 8, 29)


def test_countdown_widget_rejects_two_numbers() -> None:
    with pytest.raises(BrowserAutomationError):
        parse_timer_from_countdown_text("0 8")


def test_timer_from_epoch_end_time() -> None:
    value = timer_from_epoch_end_time(748.0, now=0.0)
    assert (value.hours, value.minutes, value.seconds) == (0, 12, 28)


def test_parse_timer_from_visible_text_number_before_label() -> None:
    value = parse_timer_from_visible_text(
        """
        00:00/00:00
        Thời gian để hoàn thành tiết học
        0
        Giờ
        8
        Phút
        56
        Giây
        Trang sau
        """
    )

    assert (value.hours, value.minutes, value.seconds) == (0, 8, 56)


def test_parse_timer_from_visible_text_label_before_number() -> None:
    value = parse_timer_from_visible_text("Giờ 0  Phút 9  Giây 03")

    assert (value.hours, value.minutes, value.seconds) == (0, 9, 3)


def test_parse_timer_from_visible_text_same_line_labels() -> None:
    value = parse_timer_from_visible_text("0 giờ 0 phút 27 giây")

    assert (value.hours, value.minutes, value.seconds) == (0, 0, 27)


def test_parse_timer_rejects_audio_time_without_labels() -> None:
    with pytest.raises(BrowserAutomationError):
        parse_timer_from_visible_text("00:00/00:00")


def test_parse_timer_from_network_payload_parts() -> None:
    value = parse_timer_from_network_payload({"data": {"hours": 0, "minutes": 12, "seconds": 28}})

    assert (value.hours, value.minutes, value.seconds) == (0, 12, 28)


def test_parse_timer_from_network_payload_total_seconds() -> None:
    value = parse_timer_from_network_payload({"countdown": 748})

    assert (value.hours, value.minutes, value.seconds) == (0, 12, 28)


def test_parse_timer_from_network_payload_camel_case_total_seconds() -> None:
    value = parse_timer_from_network_payload({"data": {"remainingTime": 748}})

    assert (value.hours, value.minutes, value.seconds) == (0, 12, 28)


def test_parse_timer_from_network_payload_rejects_unknown_json() -> None:
    with pytest.raises(BrowserAutomationError):
        parse_timer_from_network_payload({"slide_id": 3083, "ok": True})


def test_timer_from_remaining_seconds() -> None:
    value = timer_from_remaining_seconds(748)

    assert (value.hours, value.minutes, value.seconds) == (0, 12, 28)


def test_parse_timer_rejects_invalid_second() -> None:
    with pytest.raises(BrowserAutomationError):
        parse_timer_from_visible_text("0 giờ 0 phút 99 giây")
