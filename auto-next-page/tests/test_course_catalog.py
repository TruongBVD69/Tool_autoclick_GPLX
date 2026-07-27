from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from course_catalog import (  # noqa: E402
    format_duration,
    infer_percent_after_title,
    load_today_app_seconds,
    parse_percent,
    parse_vietnamese_duration_seconds,
    strip_trailing_course_meta,
)


def test_parse_percent() -> None:
    assert parse_percent("1.1 KHÁI NIỆM CHUNG 100 %") == 100
    assert parse_percent("Đang học 29%") == 29
    assert parse_percent("không có tiến trình") is None
    assert parse_percent("999%") is None


def test_parse_vietnamese_duration_seconds() -> None:
    assert parse_vietnamese_duration_seconds("4 giờ 2 phút") == 4 * 3600 + 2 * 60
    assert parse_vietnamese_duration_seconds("10 phút") == 10 * 60
    assert parse_vietnamese_duration_seconds("1 giờ 2 phút 3 giây") == 3723


def test_format_duration() -> None:
    assert format_duration(4 * 3600 + 2 * 60) == "4 giờ 2 phút"
    assert format_duration(10 * 3600) == "10 giờ"
    assert format_duration(59) == "0 phút"


def test_strip_trailing_course_meta() -> None:
    assert strip_trailing_course_meta("Công trình 1 - Cấu tạo và sửa chữa thông thường xe oto 4 giờ 2 phút") == (
        "Công trình 1 - Cấu tạo và sửa chữa thông thường xe oto"
    )
    assert strip_trailing_course_meta("Công trình 1 - Đạo Đức Người Lái Xe Ô Tô 100 %") == (
        "Công trình 1 - Đạo Đức Người Lái Xe Ô Tô"
    )


def test_infer_percent_after_title() -> None:
    body = "1.1. KHÁI NIỆM CHUNG 100 % 1.2. PHÂN LOẠI XE Ô TÔ 100 %"
    assert infer_percent_after_title(body, "1.1. KHÁI NIỆM CHUNG") == 100
    assert infer_percent_after_title(body, "1.2. PHÂN LOẠI XE Ô TÔ") == 100
    assert infer_percent_after_title(body, "không có") is None


def test_load_today_app_seconds(tmp_path) -> None:
    history = tmp_path / "session-history.jsonl"
    history.write_text(
        "\n".join(
            [
                '{"event":"session_stop","time":"2026-07-25T08:00:00","duration_seconds":120}',
                '{"event":"timer_network","time":"2026-07-25T08:01:00"}',
                '{"event":"session_stop","time":"2026-07-24T08:00:00","duration_seconds":999}',
                '{"event":"session_stop","time":"2026-07-25T09:00:00","duration_seconds":30}',
            ]
        ),
        encoding="utf-8",
    )

    from datetime import date

    assert load_today_app_seconds(history, today=date(2026, 7, 25)) == 150
