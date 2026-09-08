from __future__ import annotations

import sys
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from browser_controller import BrowserAutoNextController, BrowserRunOptions
from course_catalog import (
    DEFAULT_DAILY_LIMIT_SECONDS,
    CourseCatalog,
    CourseInfo,
    add_today_study_seconds,
    get_today_study_seconds,
    reset_today_study_seconds,
)
from timer_reader import TimerValue


def test_daily_study_tracker_basic(tmp_path: Path) -> None:
    logs_dir = tmp_path / "logs"
    d1 = date(2026, 9, 8)

    # Initial read returns 0
    assert get_today_study_seconds(logs_dir, today=d1) == 0

    # Add 100 seconds
    assert add_today_study_seconds(logs_dir, 100, today=d1) == 100
    assert get_today_study_seconds(logs_dir, today=d1) == 100

    # Add 50 more seconds
    assert add_today_study_seconds(logs_dir, 50, today=d1) == 150
    assert get_today_study_seconds(logs_dir, today=d1) == 150


def test_daily_study_reset_on_new_day(tmp_path: Path) -> None:
    logs_dir = tmp_path / "logs"
    day1 = date(2026, 9, 8)
    day2 = date(2026, 9, 9)

    # Day 1: study 3600 seconds
    add_today_study_seconds(logs_dir, 3600, today=day1)
    assert get_today_study_seconds(logs_dir, today=day1) == 3600

    # Day 2: should automatically reset to 0 and not accumulate Day 1
    assert get_today_study_seconds(logs_dir, today=day2) == 0

    # Adding to Day 2 starts from 0
    assert add_today_study_seconds(logs_dir, 120, today=day2) == 120
    assert get_today_study_seconds(logs_dir, today=day2) == 120


def test_daily_study_manual_reset(tmp_path: Path) -> None:
    logs_dir = tmp_path / "logs"
    d = date(2026, 9, 8)

    add_today_study_seconds(logs_dir, 5000, today=d)
    assert get_today_study_seconds(logs_dir, today=d) == 5000

    # Reset manually
    assert reset_today_study_seconds(logs_dir, today=d) == 0
    assert get_today_study_seconds(logs_dir, today=d) == 0


def test_countdown_progress_tracking(tmp_path: Path) -> None:
    logs_dir = tmp_path / "logs"
    options = BrowserRunOptions(
        url="https://test.com",
        profile_dir=tmp_path / "profile",
        logs_dir=logs_dir,
        daily_limit_seconds=10,  # small limit for testing
    )
    study_cb = MagicMock()
    limit_cb = MagicMock()

    controller = BrowserAutoNextController(
        options,
        study_time_callback=study_cb,
        limit_reached_callback=limit_cb,
    )

    page = MagicMock()
    page.url = "https://daotaoltx.eco-tek.com.vn/slides/slide/1-1-lesson-1"

    # 1. First read: 10 minutes remaining (600s) - establishes baseline, no study delta
    controller._track_countdown_progress(page, TimerValue(0, 10, 0))
    assert get_today_study_seconds(logs_dir) == 0

    # 2. Second read: 9 minutes 58 seconds (598s) - 2 seconds elapsed
    controller._track_countdown_progress(page, TimerValue(0, 9, 58))
    assert get_today_study_seconds(logs_dir) == 2
    study_cb.assert_called_with(2)

    # 3. Same value: video paused, 0 seconds added
    controller._track_countdown_progress(page, TimerValue(0, 9, 58))
    assert get_today_study_seconds(logs_dir) == 2

    # 4. New slide starts: 15 minutes remaining (900s) -> jump up, baseline updated, 0 added
    page.url = "https://daotaoltx.eco-tek.com.vn/slides/slide/1-2-lesson-2"
    controller._track_countdown_progress(page, TimerValue(0, 15, 0))
    assert get_today_study_seconds(logs_dir) == 2

    # 5. Countdown on new slide decrements by 3s -> 900 -> 897
    controller._track_countdown_progress(page, TimerValue(0, 14, 57))
    assert get_today_study_seconds(logs_dir) == 5

    # 6. Reach limit (set to 10s): decrement by 5s -> 897 -> 892
    controller._track_countdown_progress(page, TimerValue(0, 14, 52))
    assert get_today_study_seconds(logs_dir) == 10
    assert controller.stop_requested is True
    limit_cb.assert_called_with(10)


def test_catalog_separation_of_total_and_today(tmp_path: Path) -> None:
    logs_dir = tmp_path / "logs"
    # Seed today with 1800s (30 minutes)
    add_today_study_seconds(logs_dir, 1800)

    course1 = CourseInfo(
        title="Khoa 1",
        url="https://test.com/course-1",
        completed_seconds=14 * 3600 + 20 * 60,  # 14h 20m
    )
    course2 = CourseInfo(
        title="Khoa 2",
        url="https://test.com/course-2",
        completed_seconds=20 * 3600,  # 20h
    )

    catalog = CourseCatalog(
        scanned_at="2026-09-08T10:00:00",
        source_url="https://test.com/slides/all",
        learner_name="Bui Vu Duy Truong",
        courses=[course1, course2],
        today_app_seconds=get_today_study_seconds(logs_dir),
        daily_limit_seconds=DEFAULT_DAILY_LIMIT_SECONDS,
    )

    # Total completed course seconds (Tổng giờ đã học được) = 34h 20m
    assert catalog.completed_seconds == (14 * 3600 + 20 * 60) + 20 * 3600
    # Today seconds (Hôm nay đã học) = 1800s (30m), NOT 34h 20m!
    assert catalog.today_app_seconds == 1800
