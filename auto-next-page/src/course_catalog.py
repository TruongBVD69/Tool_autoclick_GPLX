from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path


@dataclass
class LessonInfo:
    title: str
    url: str
    progress_percent: int | None = None
    kind: str = ""
    completed: bool = False


@dataclass
class CourseInfo:
    title: str
    url: str
    progress_percent: int | None = None
    completed_time_text: str = ""
    completed_seconds: int = 0
    lessons: list[LessonInfo] = field(default_factory=list)

    @property
    def completed(self) -> bool:
        if self.progress_percent is not None and self.progress_percent >= 100:
            return True
        return bool(self.lessons) and all(lesson.completed for lesson in self.lessons)


@dataclass
class CourseCatalog:
    scanned_at: str
    source_url: str
    courses: list[CourseInfo]
    learner_name: str = ""
    today_app_seconds: int = 0
    daily_limit_seconds: int = 10 * 3600

    @property
    def completed_seconds(self) -> int:
        return sum(course.completed_seconds for course in self.courses)

    @property
    def total_lessons(self) -> int:
        return sum(len(course.lessons) for course in self.courses)

    @property
    def completed_lessons(self) -> int:
        return sum(1 for course in self.courses for lesson in course.lessons if lesson.completed)


def strip_accents(text: str) -> str:
    normalized = unicodedata.normalize("NFD", text)
    return "".join(char for char in normalized if unicodedata.category(char) != "Mn")


def normalize_space(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def parse_percent(text: str) -> int | None:
    match = re.search(r"(\d{1,3})\s*%", text or "")
    if not match:
        return None
    value = int(match.group(1))
    if value < 0 or value > 100:
        return None
    return value


def strip_trailing_course_meta(text: str) -> str:
    cleaned = normalize_space(text)
    cleaned = re.sub(r"\s+\d+\s*%\s*$", "", cleaned)
    cleaned = re.sub(r"\s+\d+\s*giờ(?:\s+\d+\s*phút)?\s*$", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+\d+\s*gio(?:\s+\d+\s*phut)?\s*$", "", cleaned, flags=re.IGNORECASE)
    return normalize_space(cleaned)


def infer_percent_after_title(body_text: str, title: str) -> int | None:
    body = normalize_space(body_text)
    lesson_title = normalize_space(title)
    if not body or not lesson_title:
        return None
    match = re.search(re.escape(lesson_title) + r".{0,120}?(\d{1,3})\s*%", body, re.IGNORECASE)
    if not match:
        return None
    value = int(match.group(1))
    if value < 0 or value > 100:
        return None
    return value


def parse_vietnamese_duration_seconds(text: str) -> int:
    normalized = strip_accents((text or "").lower())
    hours = minutes = seconds = 0
    hour_match = re.search(r"(\d+)\s*gio", normalized)
    minute_match = re.search(r"(\d+)\s*phut", normalized)
    second_match = re.search(r"(\d+)\s*giay", normalized)
    if hour_match:
        hours = int(hour_match.group(1))
    if minute_match:
        minutes = int(minute_match.group(1))
    if second_match:
        seconds = int(second_match.group(1))
    return hours * 3600 + minutes * 60 + seconds


def format_duration(seconds: int) -> str:
    total = max(0, int(seconds))
    hours = total // 3600
    minutes = (total % 3600) // 60
    if hours and minutes:
        return f"{hours} giờ {minutes} phút"
    if hours:
        return f"{hours} giờ"
    return f"{minutes} phút"


def load_today_app_seconds(history_path: Path, *, today: date | None = None) -> int:
    current = today or date.today()
    if not history_path.exists():
        return 0
    total = 0
    for line in history_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if str(item.get("event")) != "session_stop":
            continue
        timestamp = str(item.get("time", ""))
        if not timestamp.startswith(current.isoformat()):
            continue
        try:
            total += int(float(item.get("duration_seconds", 0)))
        except (TypeError, ValueError):
            continue
    return total


def catalog_to_dict(catalog: CourseCatalog) -> dict[str, object]:
    return asdict(catalog)


def catalog_from_dict(raw: dict[str, object]) -> CourseCatalog:
    courses = []
    for course_raw in raw.get("courses", []):
        if not isinstance(course_raw, dict):
            continue
        lessons = []
        for lesson_raw in course_raw.get("lessons", []):
            if not isinstance(lesson_raw, dict):
                continue
            lessons.append(
                LessonInfo(
                    title=str(lesson_raw.get("title", "")),
                    url=str(lesson_raw.get("url", "")),
                    progress_percent=lesson_raw.get("progress_percent"),
                    kind=str(lesson_raw.get("kind", "")),
                    completed=bool(lesson_raw.get("completed", False)),
                )
            )
        courses.append(
            CourseInfo(
                title=str(course_raw.get("title", "")),
                url=str(course_raw.get("url", "")),
                progress_percent=course_raw.get("progress_percent"),
                completed_time_text=str(course_raw.get("completed_time_text", "")),
                completed_seconds=int(course_raw.get("completed_seconds", 0)),
                lessons=lessons,
            )
        )
    return CourseCatalog(
        scanned_at=str(raw.get("scanned_at", "")),
        source_url=str(raw.get("source_url", "")),
        learner_name=str(raw.get("learner_name", "")),
        courses=courses,
        today_app_seconds=int(raw.get("today_app_seconds", 0)),
        daily_limit_seconds=int(raw.get("daily_limit_seconds", 10 * 3600)),
    )
