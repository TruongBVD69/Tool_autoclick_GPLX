from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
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


DEFAULT_DAILY_LIMIT_SECONDS: int = 10 * 3600


def get_daily_study_file(logs_dir: Path) -> Path:
    return logs_dir / "daily-study.json"


def _read_daily_study_raw(logs_dir: Path) -> dict[str, object]:
    path = get_daily_study_file(logs_dir)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_daily_study_raw(logs_dir: Path, data: dict[str, object]) -> None:
    try:
        logs_dir.mkdir(parents=True, exist_ok=True)
        path = get_daily_study_file(logs_dir)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except Exception:
        pass


def get_today_study_seconds(logs_dir: Path, *, today: date | None = None) -> int:
    current = (today or date.today()).isoformat()
    raw = _read_daily_study_raw(logs_dir)
    if not raw:
        return 0
    stored_date = str(raw.get("date", ""))
    if stored_date != current:
        if stored_date and "today_seconds" in raw:
            history = raw.get("history", {})
            if not isinstance(history, dict):
                history = {}
            history[stored_date] = int(raw.get("today_seconds", 0))
            raw["history"] = history
        raw["date"] = current
        raw["today_seconds"] = 0
        raw["last_updated"] = datetime.now().isoformat(timespec="seconds")
        _write_daily_study_raw(logs_dir, raw)
        return 0
    return max(0, int(raw.get("today_seconds", 0)))


def add_today_study_seconds(logs_dir: Path, seconds: int, *, today: date | None = None) -> int:
    if seconds <= 0:
        return get_today_study_seconds(logs_dir, today=today)
    current = (today or date.today()).isoformat()
    raw = _read_daily_study_raw(logs_dir)
    stored_date = str(raw.get("date", ""))
    history = raw.get("history", {})
    if not isinstance(history, dict):
        history = {}

    if stored_date != current:
        if stored_date and "today_seconds" in raw:
            history[stored_date] = int(raw.get("today_seconds", 0))
        today_seconds = seconds
    else:
        today_seconds = max(0, int(raw.get("today_seconds", 0))) + seconds

    raw["date"] = current
    raw["today_seconds"] = today_seconds
    raw["daily_limit_seconds"] = int(raw.get("daily_limit_seconds", DEFAULT_DAILY_LIMIT_SECONDS))
    raw["last_updated"] = datetime.now().isoformat(timespec="seconds")
    raw["history"] = history
    _write_daily_study_raw(logs_dir, raw)
    return today_seconds


def reset_today_study_seconds(logs_dir: Path, *, today: date | None = None) -> int:
    current = (today or date.today()).isoformat()
    raw = _read_daily_study_raw(logs_dir)
    history = raw.get("history", {})
    if not isinstance(history, dict):
        history = {}
    raw["date"] = current
    raw["today_seconds"] = 0
    raw["daily_limit_seconds"] = int(raw.get("daily_limit_seconds", DEFAULT_DAILY_LIMIT_SECONDS))
    raw["last_updated"] = datetime.now().isoformat(timespec="seconds")
    raw["history"] = history
    _write_daily_study_raw(logs_dir, raw)
    return 0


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
    scanned_at = str(raw.get("scanned_at", ""))
    today_seconds = int(raw.get("today_app_seconds", 0))
    if scanned_at and not scanned_at.startswith(date.today().isoformat()):
        today_seconds = 0

    return CourseCatalog(
        scanned_at=scanned_at,
        source_url=str(raw.get("source_url", "")),
        learner_name=str(raw.get("learner_name", "")),
        courses=courses,
        today_app_seconds=today_seconds,
        daily_limit_seconds=int(raw.get("daily_limit_seconds", 10 * 3600)),
    )
