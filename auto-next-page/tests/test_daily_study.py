from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from course_catalog import DEFAULT_DAILY_LIMIT_SECONDS
from student_navigation import CountdownStudy
from student_settings import StudyDay
from timer_value import TimerValue


def test_daily_study_resumes_current_day_and_resets_on_rollover() -> None:
    today = date.today()
    study = CountdownStudy(StudyDay(today, 100))
    assert study.day.seconds == 100

    assert not study.observe(TimerValue(0, 10, 0), 0)
    assert study.observe(TimerValue(0, 9, 58), 2)
    assert not study.observe(TimerValue(0, 9, 58), 4)
    assert study.day.seconds == 102

    tomorrow = today + timedelta(days=1)
    assert study.roll_over(tomorrow)
    assert study.day == StudyDay(tomorrow)
    assert not study.observe(TimerValue(0, 9, 56), 6)


def test_daily_study_ignores_previous_days_and_caps_at_ten_hours() -> None:
    today = date.today()
    yesterday = today - timedelta(days=1)
    assert CountdownStudy(StudyDay(yesterday, 500)).day.seconds == 0

    study = CountdownStudy(StudyDay(today, DEFAULT_DAILY_LIMIT_SECONDS - 1))
    assert not study.observe(TimerValue(0, 0, 3), 0)
    assert study.observe(TimerValue(0, 0, 1), 2)
    assert study.day.seconds == DEFAULT_DAILY_LIMIT_SECONDS
