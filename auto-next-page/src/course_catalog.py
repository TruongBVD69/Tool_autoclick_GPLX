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

    @property
    def is_complete(self) -> bool:
        return self.completed if self.progress_percent is None else self.progress_percent == 100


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
        if self.progress_percent is not None:
            return self.progress_percent == 100
        return bool(self.lessons) and all(lesson.is_complete for lesson in self.lessons)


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
        return sum(1 for course in self.courses for lesson in course.lessons if lesson.is_complete)


def strip_accents(text: str) -> str:
    normalized = unicodedata.normalize("NFD", text)
    return "".join(char for char in normalized if unicodedata.category(char) != "Mn")


def normalize_space(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def parse_percent(text: str) -> int | None:
    match = re.search(r"(?<![\d.,])(\d{1,3}(?:[.,]\d+)?)\s*%", text or "")
    if not match:
        return None
    value = float(match.group(1).replace(",", "."))
    if value < 0 or value > 100:
        return None
    return int(value)


def read_progress_percent(value: object) -> int | None:
    return value if type(value) is int and 0 <= value <= 100 else None


def strip_trailing_course_meta(text: str) -> str:
    cleaned = normalize_space(text)
    cleaned = re.sub(r"\s+(?:Completed|Đã hoàn thành)\s*$", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+\d+\s*%\s*$", "", cleaned)
    cleaned = re.sub(r"\s+\d+\s*giờ(?:\s+\d+\s*phút)?\s*$", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+\d+\s*gio(?:\s+\d+\s*phut)?\s*$", "", cleaned, flags=re.IGNORECASE)
    return normalize_space(cleaned)


PROGRESS_READER_SCRIPT = r"""
const progressSelector = [
  'progress', '[role="progressbar"]', '.progress-bar', '.o_wslides_progress_percentage',
  '[data-progress]', '[data-progress-percent]', '[data-lesson-progress]', '[data-course-progress]'
].join(', ');
const isAvailable = node => !node.closest('[hidden], .d-none, [aria-hidden="true"]') &&
  node.checkVisibility?.({checkVisibilityCSS: true}) !== false;
const parseValue = value => {
  const match = String(value ?? '').trim().match(/^(\d{1,3}(?:[.,]\d+)?)\s*%?$/);
  if (!match) return null;
  const percent = Number(match[1].replace(',', '.'));
  return percent >= 0 && percent <= 100 ? Math.floor(percent) : null;
};
const percentLabelSelector = '.badge, [class*="badge-"], .o_wslides_progress_percentage, [data-progress-label], span, small';
const readVisiblePercent = root => {
  for (const node of [root, ...root.querySelectorAll(percentLabelSelector)]) {
    if (!node.matches(percentLabelSelector) || !isAvailable(node)) continue;
    const label = (node.innerText || '').trim();
    if (label.endsWith('%')) {
      const percent = parseValue(label);
      if (percent !== null) return percent;
    }
  }
  return null;
};
const readProgress = root => {
  const nodes = [root, ...root.querySelectorAll(progressSelector)];
  for (const node of nodes) {
    if (!node.matches(progressSelector) || !isAvailable(node)) continue;
    const nativeProgress = node.tagName === 'PROGRESS' && node.hasAttribute('value') ?
      node.value / node.max * 100 : null;
    const width = node.matches('.progress-bar') && node.style.width.endsWith('%') ? node.style.width : null;
    for (const value of [
      node.getAttribute('data-lesson-progress'), node.getAttribute('data-course-progress'),
      node.getAttribute('data-progress-percent'), node.getAttribute('data-progress'),
      node.getAttribute('aria-valuenow'), nativeProgress, width,
      node.getAttribute('aria-valuetext'), node.innerText
    ]) {
      const percent = parseValue(value);
      if (percent !== null) return percent;
    }
  }
  return null;
};
const readStatus = root => {
  const nodes = [root, ...root.querySelectorAll(
    '[data-completed], [data-started], [data-progress-status], .badge, .o_wslides_channel_completion_completed'
  )];
  for (const node of nodes) {
    if (!isAvailable(node)) continue;
    if (/^(true|1|yes)$/i.test(node.getAttribute('data-completed') ?? '')) return 100;
    if (/^(false|0|no)$/i.test(node.getAttribute('data-started') ?? '')) return 0;
    const label = node !== root || node.matches('.badge, .o_wslides_channel_completion_completed') ? node.innerText : '';
    const status = (node.getAttribute('data-progress-status') ?? label ?? '').trim();
    if (/^(completed|đã hoàn thành|hoàn thành)$/i.test(status)) return 100;
    if (/^(not[ _-]started|chưa (bắt đầu|học))$/i.test(status)) return 0;
  }
  return null;
};
"""


COURSE_LIST_SCRIPT = r"""
() => {
""" + PROGRESS_READER_SCRIPT + r"""
  const clean = (text) => (text || '').replace(/\s+/g, ' ').trim();
  const courseLinks = 'a[href*="/slides/"]';
  const cardLinks = document.querySelectorAll(':is(.o_wslides_course_card, .o_wslides_card, .card, article) ' + courseLinks);
  const anchors = cardLinks.length ? cardLinks : document.querySelectorAll(courseLinks);
  const seen = new Set();
  const result = [];
  for (const anchor of anchors) {
    const url = new URL(anchor.href, location.href);
    if (url.origin !== location.origin || !/^\/slides\/[^/]+\/?$/.test(url.pathname) ||
        url.pathname.replace(/\/$/, '') === '/slides/all') continue;
    const href = url.origin + url.pathname;
    if (seen.has(href)) continue;
    const card = anchor.closest('.o_wslides_course_card, .card, .o_wslides_card, article, li') ||
      anchor.parentElement || anchor;
    const text = clean(card.innerText || anchor.innerText || '');
    const titleLink = card.querySelector('a.card-title[href]');
    const preferredTitle = titleLink && new URL(titleLink.href).pathname === url.pathname ? titleLink.innerText : '';
    const title = clean(preferredTitle || anchor.innerText || anchor.title || text);
    if (!title || title.length < 4) continue;
    seen.add(href);
    result.push({ title, url: href, text, progress: readVisiblePercent(card) ?? readProgress(card) ?? readStatus(card) });
  }
  return result;
}
"""


def _dedupe_courses(courses: list[CourseInfo]) -> list[CourseInfo]:
    seen: set[str] = set()
    result: list[CourseInfo] = []
    for course in courses:
        key = course.url
        if key in seen:
            continue
        seen.add(key)
        result.append(course)
    return result


def parse_listed_courses(raw_courses: list[dict[str, object]]) -> list[CourseInfo]:
    courses: list[CourseInfo] = []
    for raw in raw_courses:
        title = strip_trailing_course_meta(str(raw.get("title", "")))
        text = normalize_space(str(raw.get("text", "")))
        url = str(raw.get("url", ""))
        if not title or not url:
            continue
        lowered = title.lower()
        if "english (us)" in lowered or "tiếng việt" in lowered or "tieng viet" in lowered:
            continue
        progress = read_progress_percent(raw.get("progress"))
        if progress is None:
            progress = parse_percent(text)
        if progress is None and re.search(r"\s+(?:Completed|Đã hoàn thành)$", text, re.IGNORECASE):
            progress = 100
        seconds = parse_vietnamese_duration_seconds(text)
        courses.append(
            CourseInfo(
                title=title,
                url=url,
                progress_percent=progress,
                completed_time_text=text if seconds else "",
                completed_seconds=seconds,
            )
        )
    return _dedupe_courses(courses)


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


COURSE_DETAIL_SCRIPT = r"""
() => {
""" + PROGRESS_READER_SCRIPT + r"""
  const clean = (text) => (text || '').replace(/\s+/g, ' ').trim();
  const bodyText = clean(document.body ? document.body.innerText : '');
  const heading = clean((document.querySelector('h1') || {}).innerText || '');
  const courseNodes = document.querySelectorAll(
    '[data-course-progress], .o_wslides_channel_completion_progressbar, .o_wslides_channel_completion_completed, ' +
    '.o_wslides_course_progress, .o_wslides_progress_percentage'
  );
  const lessonLink = 'a[href*="/slides/slide/"]';
  const lessonRow = '.o_wslides_slides_list_slide, .o_wslides_lesson_card, .o_wslides_lesson_aside_list_link, ' +
    '.o_wslides_lesson, .list-group-item, li, tr';
  let courseProgress = null;
  for (const node of courseNodes) {
    if (node.closest(lessonRow)?.querySelector(lessonLink)) continue;
    courseProgress = readVisiblePercent(node) ?? readProgress(node);
    if (courseProgress !== null) break;
  }
  if (courseProgress === null) {
    for (const node of courseNodes) {
      if (node.closest(lessonRow)?.querySelector(lessonLink)) continue;
      courseProgress = readStatus(node);
      if (courseProgress !== null) break;
    }
  }
  const lessons = [];
  const anchors = document.querySelectorAll(lessonLink);
  const seen = new Set();
  for (const anchor of anchors) {
    const url = new URL(anchor.href, location.href);
    if (url.origin !== location.origin || !/^\/slides\/slide\/[^/]+\/?$/.test(url.pathname)) continue;
    const href = url.origin + url.pathname.replace(/\/$/, '');
    if (seen.has(href)) continue;
    let row = anchor.closest(lessonRow) || anchor.parentElement || anchor;
    for (let parent = row.parentElement, depth = 0;
         readVisiblePercent(row) === null && parent && depth < 3; parent = parent.parentElement, depth++) {
      const peers = [...parent.querySelectorAll(lessonLink)].map(link => new URL(link.href).pathname.replace(/\/$/, ''));
      if (peers.some(path => path !== url.pathname.replace(/\/$/, ''))) break;
      if (readVisiblePercent(parent) !== null) {
        row = parent;
        break;
      }
    }
    const rowText = clean(row.innerText || anchor.innerText || '');
    const titleLink = row.querySelector('a.o_wslides_js_slides_list_slide_link, a.card-title');
    const preferredTitle = titleLink && new URL(titleLink.href).pathname === url.pathname ? titleLink.innerText : '';
    const title = clean(preferredTitle || anchor.innerText || anchor.title || rowText);
    if (!title || title.length < 2) continue;
    const visiblePercent = readVisiblePercent(row);
    const progress = visiblePercent ?? readProgress(row);
    const status = progress === null ? readStatus(row) : null;
    const iconText = clean(row.querySelector('.fa-file-pdf-o, .fa-file-pdf, .fa-youtube-play, .fa-play, i, svg')?.className?.toString() || '');
    seen.add(href);
    lessons.push({ title, url: href, text: rowText, displayProgress: visiblePercent, progress, status, kind: iconText });
  }
  return { title: heading, bodyText, progress: courseProgress, lessons };
}
"""


def _is_real_lesson_url(url: str) -> bool:
    lowered = (url or "").lower()
    return "/slides/slide/" in lowered


def _dedupe_lessons(lessons: list[LessonInfo]) -> list[LessonInfo]:
    seen: set[str] = set()
    result: list[LessonInfo] = []
    for lesson in lessons:
        key = lesson.url
        if key in seen:
            continue
        seen.add(key)
        result.append(lesson)
    return result


def parse_course_detail(
    raw: dict[str, object], fallback: CourseInfo, *, infer_missing_progress: bool = True
) -> CourseInfo:
    body_text = normalize_space(str(raw.get("bodyText", "")))
    title = normalize_space(str(raw.get("title", ""))) or fallback.title
    progress = read_progress_percent(raw.get("progress"))
    if progress is None and infer_missing_progress:
        progress = parse_percent(body_text)
    completed_seconds = parse_vietnamese_duration_seconds(body_text)
    lessons: list[LessonInfo] = []
    for raw_lesson in raw.get("lessons", []):
        text = normalize_space(str(raw_lesson.get("text", "")))
        lesson_progress = read_progress_percent(raw_lesson.get("displayProgress"))
        if lesson_progress is None:
            lesson_title = normalize_space(str(raw_lesson.get("title", "")))
            lesson_progress = parse_percent(text.replace(lesson_title, "", 1)) if lesson_title else None
        if lesson_progress is None:
            lesson_progress = read_progress_percent(raw_lesson.get("progress"))
        if lesson_progress is None:
            lesson_progress = read_progress_percent(raw_lesson.get("status"))
        if lesson_progress is None and infer_missing_progress:
            lesson_title = normalize_space(str(raw_lesson.get("title", "")))
            lesson_progress = infer_percent_after_title(body_text, lesson_title)
        lesson_url = str(raw_lesson.get("url", ""))
        lesson_title = normalize_space(str(raw_lesson.get("title", "")))
        if not _is_real_lesson_url(lesson_url):
            continue
        if lesson_title.lower() in {"english (us)", "tiếng việt", "tieng viet"}:
            continue
        lesson = LessonInfo(
            title=lesson_title,
            url=lesson_url,
            progress_percent=lesson_progress,
            kind=str(raw_lesson.get("kind", "")),
            completed=bool(lesson_progress is not None and lesson_progress >= 100),
        )
        if lesson.title and lesson.url:
            lessons.append(lesson)
    return CourseInfo(
        title=title,
        url=fallback.url,
        progress_percent=progress,
        completed_time_text=body_text,
        completed_seconds=completed_seconds,
        lessons=_dedupe_lessons(lessons),
    )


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


def countdown_study_delta(previous: int, remaining: int, elapsed: float) -> int:
    delta = previous - remaining
    return delta if 0 < delta <= max(5, int(elapsed * 2.0 + 3)) else 0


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
