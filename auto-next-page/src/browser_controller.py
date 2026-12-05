from __future__ import annotations

import json
import os
import re
import time
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import Callable, Iterable

import pyautogui
from pynput import keyboard

from config import ClickTarget
from course_catalog import (
    DEFAULT_DAILY_LIMIT_SECONDS,
    CourseCatalog,
    CourseInfo,
    LessonInfo,
    add_today_study_seconds,
    catalog_to_dict,
    format_duration,
    get_today_study_seconds,
    infer_percent_after_title,
    load_today_app_seconds,
    normalize_space,
    parse_percent,
    parse_vietnamese_duration_seconds,
    reset_today_study_seconds,
    strip_trailing_course_meta,
)
from power import prevent_sleep, restore_sleep
from runtime_paths import app_root
from screen_capture import logical_point_to_virtual_image_point
from timer_reader import TimerValue


StatusCallback = Callable[[str], None]
CatalogCallback = Callable[[CourseCatalog], None]
StudyTimeCallback = Callable[[int], None]


class BrowserAutomationError(RuntimeError):
    pass


@dataclass(frozen=True)
class BrowserRunOptions:
    url: str | None
    profile_dir: Path
    logs_dir: Path
    manual: bool = False
    headless: bool = False
    dry_run: bool = False
    debug: bool = False
    poll_interval_seconds: float = 0.5
    min_consecutive_zero_reads: int = 2
    click_lock_seconds: float = 5.0
    page_change_timeout_seconds: float = 20.0
    next_button_selector: str = "#next-slide-button"
    next_button_text: str = "Trang sau"
    enable_log: bool = True
    keep_awake: bool = True
    safe_dom_confirmation: bool = False
    lesson_url_pattern: str = "daotaoltx.eco-tek.com.vn"
    auto_click_buttons: tuple[ClickTarget, ...] = field(default_factory=tuple)
    auto_open_next_course: bool = True
    initial_catalog: CourseCatalog | None = None
    daily_limit_seconds: int = DEFAULT_DAILY_LIMIT_SECONDS


_LABEL_PATTERN = re.compile(r"\b(gio|phut|giay)\b", re.IGNORECASE)


def _strip_accents(text: str) -> str:
    normalized = unicodedata.normalize("NFD", text)
    return "".join(char for char in normalized if unicodedata.category(char) != "Mn")


def _normalize_vietnamese_timer_text(text: str) -> str:
    return (
        _strip_accents(text)
        .lower()
        .replace(":", " ")
        .replace("/", " ")
        .replace("\xa0", " ")
        .replace("\r", "\n")
    )


def _label_key(label: str) -> str:
    normalized = label.lower()
    if normalized == "gio":
        return "hours"
    if normalized == "phut":
        return "minutes"
    if normalized == "giay":
        return "seconds"
    raise ValueError(f"Unsupported timer label: {label}")


def parse_timer_from_visible_text(text: str) -> TimerValue:
    """Read the course timer from visible DOM text.

    This intentionally requires the Gio/Phut/Giay labels so audio progress text
    like 00:00/00:00 is ignored.
    """

    normalized = _normalize_vietnamese_timer_text(text)
    number_before_label = re.search(
        r"(\d{1,3})\s*gio\D+(\d{1,2})\s*phut\D+(\d{1,2})\s*giay",
        normalized,
        re.IGNORECASE,
    )
    label_before_number = re.search(
        r"gio\D+(\d{1,3})\D+phut\D+(\d{1,2})\D+giay\D+(\d{1,2})",
        normalized,
        re.IGNORECASE,
    )
    direct_match = number_before_label or label_before_number
    if direct_match is not None:
        hours, minutes, seconds = (int(part) for part in direct_match.groups())
        return _validate_timer_parts(hours, minutes, seconds)

    token_pattern = re.compile(r"(\d{1,3}|gio|phut|giay)", re.IGNORECASE)
    tokens = [match.group(1) for match in token_pattern.finditer(normalized)]
    values: dict[str, int] = {}

    for index, token in enumerate(tokens):
        if not _LABEL_PATTERN.fullmatch(token):
            continue
        key = _label_key(token)

        before = tokens[index - 1] if index > 0 else ""
        after = tokens[index + 1] if index + 1 < len(tokens) else ""
        number: int | None = None
        if before.isdigit():
            number = int(before)
        elif after.isdigit():
            number = int(after)

        if number is not None:
            values[key] = number

    missing = [key for key in ("hours", "minutes", "seconds") if key not in values]
    if missing:
        raise BrowserAutomationError(f"Khong tim thay du 3 gia tri timer trong DOM: missing={missing}")

    return _validate_timer_parts(values["hours"], values["minutes"], values["seconds"])


def _validate_timer_parts(hours: int, minutes: int, seconds: int) -> TimerValue:
    if hours < 0:
        raise BrowserAutomationError(f"Gia tri gio khong hop le: {hours}")
    if minutes < 0 or minutes > 59:
        raise BrowserAutomationError(f"Gia tri phut khong hop le: {minutes}")
    if seconds < 0 or seconds > 59:
        raise BrowserAutomationError(f"Gia tri giay khong hop le: {seconds}")
    return TimerValue(hours=hours, minutes=minutes, seconds=seconds)


def parse_timer_from_text_candidates(candidates: Iterable[str]) -> TimerValue:
    errors: list[str] = []
    for text in candidates:
        if not _LABEL_PATTERN.search(text):
            continue
        try:
            return parse_timer_from_visible_text(text)
        except BrowserAutomationError as exc:
            errors.append(str(exc))
    details = "; ".join(errors[-3:]) if errors else "khong co text nao chua nhan Gio/Phut/Giay"
    raise BrowserAutomationError(f"Khong doc duoc timer tu DOM: {details}")


def parse_timer_from_countdown_text(text: str) -> TimerValue:
    try:
        return parse_timer_from_visible_text(text)
    except BrowserAutomationError:
        pass

    normalized = _normalize_vietnamese_timer_text(text)
    numbers = [int(value) for value in re.findall(r"\d{1,3}", normalized)]
    if len(numbers) < 3:
        raise BrowserAutomationError("Countdown DOM text khong co du 3 so")

    # Inside the countdown component itself, three visible numbers map to
    # hours/minutes/seconds. Audio 00:00/00:00 is outside this scoped node.
    hours, minutes, seconds = numbers[-3], numbers[-2], numbers[-1]
    return _validate_timer_parts(hours, minutes, seconds)


def parse_timer_from_network_payload(payload: object) -> TimerValue:
    numbers = _flatten_json_numbers(payload)

    hours = _first_number_by_keys(numbers, ("hour", "hours", "gio"))
    minutes = _first_number_by_keys(numbers, ("minute", "minutes", "min", "phut"))
    seconds = _first_number_by_keys(numbers, ("second", "seconds", "sec", "giay"))
    if hours is not None and minutes is not None and seconds is not None:
        return _validate_timer_parts(int(hours), int(minutes), int(seconds))

    total = _first_number_by_keys(
        numbers,
        (
            "end_time",
            "endtime",
            "remaining_seconds",
            "remain_seconds",
            "remaining_time",
            "remain_time",
            "time_left",
            "timer",
            "countdown",
            "duration",
        ),
    )
    if total is None:
        raise BrowserAutomationError("JSON countdown khong co field thoi gian nhan dien duoc")

    if total > 1_000_000_000:
        return timer_from_epoch_end_time(total)

    total_seconds = int(total)
    if total_seconds < 0 or total_seconds > 24 * 3600:
        raise BrowserAutomationError(f"Gia tri countdown khong hop le: {total_seconds}")
    return timer_from_remaining_seconds(total_seconds)


def timer_from_remaining_seconds(total_seconds: int | float) -> TimerValue:
    total = int(max(0, round(float(total_seconds))))
    if total > 24 * 3600:
        raise BrowserAutomationError(f"Gia tri countdown khong hop le: {total}")
    return TimerValue(
        hours=total // 3600,
        minutes=(total % 3600) // 60,
        seconds=total % 60,
    )


def timer_from_epoch_end_time(end_time: int | float, *, now: float | None = None) -> TimerValue:
    current = time.time() if now is None else now
    remaining = max(0.0, float(end_time) - float(current))
    return timer_from_remaining_seconds(remaining)


def _timer_to_seconds(value: TimerValue) -> int:
    return value.hours * 3600 + value.minutes * 60 + value.seconds


def _flatten_json_numbers(payload: object, prefix: str = "") -> list[tuple[str, float]]:
    if isinstance(payload, dict):
        result: list[tuple[str, float]] = []
        for key, value in payload.items():
            next_prefix = f"{prefix}.{key}" if prefix else str(key)
            result.extend(_flatten_json_numbers(value, next_prefix))
        return result
    if isinstance(payload, list):
        result = []
        for index, value in enumerate(payload):
            result.extend(_flatten_json_numbers(value, f"{prefix}.{index}"))
        return result
    if isinstance(payload, bool):
        return []
    if isinstance(payload, (int, float)):
        return [(prefix.lower(), float(payload))]
    if isinstance(payload, str) and payload.strip().isdigit():
        return [(prefix.lower(), float(payload.strip()))]
    return []


def _first_number_by_keys(numbers: list[tuple[str, float]], keys: tuple[str, ...]) -> float | None:
    normalized_keys = tuple(_normalize_json_key(key) for key in keys)
    for path, value in numbers:
        leaf = _normalize_json_key(path.rsplit(".", 1)[-1])
        if leaf in normalized_keys:
            return value
    for path, value in numbers:
        normalized_path = _normalize_json_key(path)
        if any(key in normalized_path for key in normalized_keys):
            return value
    return None


def _normalize_json_key(key: str) -> str:
    return re.sub(r"[^a-z0-9]", "", key.lower())


def _is_real_lesson_url(url: str) -> bool:
    lowered = (url or "").lower()
    return "/slides/slide/" in lowered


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


class BrowserAutoNextController:
    def __init__(
        self,
        options: BrowserRunOptions,
        *,
        status_callback: StatusCallback | None = None,
        catalog_callback: CatalogCallback | None = None,
        study_time_callback: StudyTimeCallback | None = None,
        limit_reached_callback: Callable[[int], None] | None = None,
    ) -> None:
        self.options = options
        self.status_callback = status_callback
        self.catalog_callback = catalog_callback
        self.study_time_callback = study_time_callback
        self.limit_reached_callback = limit_reached_callback
        self.running = False
        self.stop_requested = False
        self._zero_reads = 0
        self._last_click_monotonic = 0.0
        self._last_timer_source = "unknown"
        self._network_timer_lock = Lock()
        self._network_timer_value: TimerValue | None = None
        self._network_timer_monotonic = 0.0
        self._last_countdown_url = ""
        self._last_countdown_remaining_seconds: int | None = None
        self._last_countdown_slide_url: str = ""
        self._last_countdown_tick_monotonic: float = 0.0
        self._active_page = None
        self._attached_page_ids: set[int] = set()
        self._last_keep_awake_monotonic = 0.0
        self._session_id = datetime.now().strftime("%Y%m%d-%H%M%S")
        self._session_started_at = datetime.now()
        self._last_periodic_clicks: dict[str, float] = {}
        self._selector_check_requested = False
        self._catalog_scan_requested = False
        self._open_next_lesson_requested = False
        self._last_catalog: CourseCatalog | None = options.initial_catalog
        self._last_state_url = ""

    def _emit(self, message: str, *, force: bool = False) -> None:
        if not force and not self.options.enable_log:
            return
        print(message)
        if self.status_callback is not None:
            self.status_callback(message)

    def _history(self, event: str, **details: object) -> None:
        try:
            self.options.logs_dir.mkdir(parents=True, exist_ok=True)
            payload = {
                "session_id": self._session_id,
                "event": event,
                "time": datetime.now().isoformat(timespec="seconds"),
                "started_at": self._session_started_at.isoformat(timespec="seconds"),
                **details,
            }
            with (self.options.logs_dir / "session-history.jsonl").open("a", encoding="utf-8") as file:
                file.write(json.dumps(payload, ensure_ascii=False) + "\n")
        except Exception:
            pass

    def _save_browser_state(self, page) -> None:
        try:
            url = str(page.url or "")
            if not url or url == self._last_state_url:
                return
            self._last_state_url = url
            payload = {
                "last_url": url,
                "updated_at": datetime.now().isoformat(timespec="seconds"),
            }
            (self.options.logs_dir / "browser-state.json").write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        except Exception:
            pass

    def _on_key_press(self, key: keyboard.Key | keyboard.KeyCode | None) -> bool | None:
        if key == keyboard.Key.f8:
            self.running = not self.running
            self._emit(f"[{datetime.now().strftime('%H:%M:%S')}] {'RUNNING' if self.running else 'PAUSED'}", force=True)
        elif key == keyboard.Key.esc:
            self._emit("Dang thoat an toan...", force=True)
            self.stop_requested = True
            return False
        return None

    def request_selector_check(self) -> None:
        self._selector_check_requested = True

    def request_catalog_scan(self) -> None:
        self._catalog_scan_requested = True

    def request_open_next_lesson(self) -> None:
        self._open_next_lesson_requested = True

    def run_forever(self) -> None:
        for root in (self.options.profile_dir.parent, app_root()):
            local_browsers = root / "ms-playwright"
            if local_browsers.is_dir():
                os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(local_browsers))
                break
        try:
            from playwright.sync_api import Error as PlaywrightError
            from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise BrowserAutomationError(
                "Chua cai Playwright. Chay: pip install playwright && python -m playwright install chromium"
            ) from exc

        self._emit("PAUSED - nhan F8 de bat dau/tam dung, Esc de thoat.", force=True)
        self._history("session_start", url=self.options.url, profile_dir=str(self.options.profile_dir))
        listener = keyboard.Listener(on_press=self._on_key_press)
        listener.daemon = True
        listener.start()
        prevent_sleep(self.options.keep_awake)

        try:
            with sync_playwright() as playwright:
                context = playwright.chromium.launch_persistent_context(
                    user_data_dir=str(self.options.profile_dir),
                    headless=self.options.headless,
                    viewport={"width": 1400, "height": 900} if self.options.headless else None,
                )
                for existing_page in context.pages:
                    self._attach_page(existing_page)
                context.on("page", self._attach_page)
                page = self._active_page or context.new_page()
                self._attach_page(page)
                if self.options.url:
                    page.goto(self.options.url, wait_until="domcontentloaded")
                else:
                    self._emit(
                        "Manual mode: hay mo trang hoc trong cua so Chromium nay, roi nhan F8 de bat dau.",
                        force=True,
                    )

                try:
                    while not self.stop_requested:
                        if self.options.keep_awake and time.monotonic() - self._last_keep_awake_monotonic >= 30.0:
                            prevent_sleep(True)
                            self._last_keep_awake_monotonic = time.monotonic()
                        if not self.running:
                            time.sleep(0.1)
                            continue

                        today_sec = get_today_study_seconds(self.options.logs_dir)
                        if today_sec >= self.options.daily_limit_seconds:
                            limit_text = format_duration(self.options.daily_limit_seconds)
                            self._emit(
                                f"[GIỚI HẠN 10 GIỜ] Đã đủ {limit_text} countdown hôm nay! Tự động dừng Chrome và thoát app...",
                                force=True,
                            )
                            self.stop_requested = True
                            if self.limit_reached_callback is not None:
                                try:
                                    self.limit_reached_callback(today_sec)
                                except Exception:
                                    pass
                            break

                        started = time.monotonic()
                        try:
                            current_page = self._detect_active_lesson_page(context) or self._active_page or page
                            self._active_page = current_page
                            self._save_browser_state(current_page)
                            if self._catalog_scan_requested:
                                self._catalog_scan_requested = False
                                self._scan_course_catalog(context, current_page)
                            if self._open_next_lesson_requested:
                                self._open_next_lesson_requested = False
                                self._open_next_unfinished_lesson(context, current_page)
                            if self._selector_check_requested:
                                self._selector_check_requested = False
                                ok, detail = self.check_next_button(current_page)
                                prefix = "OK" if ok else "LOI"
                                self._emit(f"[KIEM TRA SELECTOR] {prefix}: {detail}", force=True)
                            value = self._read_timer(current_page)
                            self._emit(f"[RUNNING/BROWSER] {self._last_timer_source}: {value}")
                            self._track_countdown_progress(current_page, value)
                            if self.stop_requested:
                                break
                            self._handle_periodic_clicks()
                            self._handle_timer_value(current_page, value)
                        except BrowserAutomationError as exc:
                            self._zero_reads = 0
                            self._last_countdown_remaining_seconds = None
                            self._last_countdown_slide_url = ""
                            self._emit(f"[BROWSER ERROR] {exc}", force=True)
                        except (PlaywrightError, PlaywrightTimeoutError) as exc:
                            self._zero_reads = 0
                            self._last_countdown_remaining_seconds = None
                            self._last_countdown_slide_url = ""
                            self._emit(f"[PLAYWRIGHT ERROR] {exc}", force=True)

                        elapsed = time.monotonic() - started
                        time.sleep(max(0.0, self.options.poll_interval_seconds - elapsed))
                finally:
                    context.close()
        finally:
            self._history(
                "session_stop",
                duration_seconds=int((datetime.now() - self._session_started_at).total_seconds()),
            )
            restore_sleep(self.options.keep_awake)

    def _attach_page(self, page) -> None:
        self._active_page = page
        page_id = id(page)
        if page_id in self._attached_page_ids:
            return
        self._attached_page_ids.add(page_id)
        try:
            page.on("response", self._on_response)
        except Exception:
            pass

    def _detect_active_lesson_page(self, context):
        pattern = (self.options.lesson_url_pattern or "").lower().strip()
        candidates = []
        for page in context.pages:
            try:
                if page.is_closed():
                    continue
                url = (page.url or "").lower()
                score = 0
                if pattern and pattern in url:
                    score += 10
                if "/slides/" in url or "/slide/" in url:
                    score += 5
                if page == self._active_page:
                    score += 1
                if score > 0:
                    candidates.append((score, page))
            except Exception:
                continue
        if not candidates:
            return None
        candidates.sort(key=lambda item: item[0], reverse=True)
        page = candidates[0][1]
        self._attach_page(page)
        return page

    def _extract_learner_name(self, page) -> str:
        script = """
        () => {
          const clean = (text) => (text || '').replace(/\\s+/g, ' ').trim();
          const candidates = [
            '.o_user_menu .dropdown-toggle',
            'header .dropdown-toggle',
            'header [data-toggle="dropdown"]',
            'nav .dropdown-toggle',
            '.o_user_menu',
            '.dropdown-toggle'
          ];
          for (const selector of candidates) {
            const nodes = Array.from(document.querySelectorAll(selector));
            for (const node of nodes) {
              const style = window.getComputedStyle(node);
              const rect = node.getBoundingClientRect();
              if (style.display === 'none' || style.visibility === 'hidden' || rect.width <= 0 || rect.height <= 0) {
                continue;
              }
              const text = clean(node.innerText || node.textContent || '');
              if (text && text.length < 80) {
                return text;
              }
            }
          }
          return '';
        }
        """
        try:
            return normalize_space(str(page.evaluate(script)))
        except Exception:
            return ""

    def _base_origin(self, page) -> str:
        match = re.match(r"^(https?://[^/]+)", page.url or "")
        if match:
            return match.group(1)
        if self.options.url:
            match = re.match(r"^(https?://[^/]+)", self.options.url)
            if match:
                return match.group(1)
        return "https://daotaoltx.eco-tek.com.vn"

    def _scan_course_catalog(self, context, page) -> CourseCatalog:
        from datetime import datetime

        base = self._base_origin(page)
        list_url = f"{base}/slides/all?my=1"
        scan_page = context.new_page()
        learner_name = ""
        courses: list[CourseInfo] = []
        self._emit("[CATALOG] Dang quet danh sach khoa hoc...", force=True)
        try:
            scan_page.goto(list_url, wait_until="domcontentloaded")
            try:
                scan_page.wait_for_load_state("networkidle", timeout=5000)
            except Exception:
                pass
            learner_name = self._extract_learner_name(scan_page)
            courses = self._extract_courses_from_list_page(scan_page, base)
            self._emit(f"[CATALOG] Tim thay {len(courses)} khoa hoc.", force=True)
            for index, course in enumerate(courses, start=1):
                try:
                    scan_page.goto(course.url, wait_until="domcontentloaded")
                    try:
                        scan_page.wait_for_load_state("networkidle", timeout=5000)
                    except Exception:
                        pass
                    detail = self._extract_course_detail(scan_page, course)
                    course.progress_percent = detail.progress_percent if detail.progress_percent is not None else course.progress_percent
                    course.completed_time_text = detail.completed_time_text or course.completed_time_text
                    course.completed_seconds = detail.completed_seconds or course.completed_seconds
                    course.lessons = detail.lessons
                    self._emit(
                        f"[CATALOG] {index}/{len(courses)} {course.title}: {course.progress_percent or 0}%, "
                        f"{len(course.lessons)} bai",
                        force=True,
                    )
                except Exception as exc:
                    self._emit(f"[CATALOG WARNING] Khong quet duoc khoa '{course.title}': {exc}", force=True)
        finally:
            try:
                scan_page.close()
            except Exception:
                pass

        catalog = CourseCatalog(
            scanned_at=datetime.now().isoformat(timespec="seconds"),
            source_url=list_url,
            learner_name=learner_name,
            courses=courses,
            today_app_seconds=get_today_study_seconds(self.options.logs_dir),
            daily_limit_seconds=self.options.daily_limit_seconds,
        )
        self._last_catalog = catalog
        self._save_catalog(catalog)
        if self.catalog_callback is not None:
            self.catalog_callback(catalog)
        self._emit("[CATALOG] Da quet xong danh sach khoa/bai.", force=True)
        return catalog

    def _extract_courses_from_list_page(self, page, base_url: str) -> list[CourseInfo]:
        script = """
        () => {
          const clean = (text) => (text || '').replace(/\\s+/g, ' ').trim();
          const absolutize = (href) => {
            try { return new URL(href, location.href).href; } catch { return href || ''; }
          };
          const anchors = Array.from(document.querySelectorAll('a[href*="/slides/"]'));
          const seen = new Set();
          const result = [];
          for (const anchor of anchors) {
            const href = absolutize(anchor.getAttribute('href'));
            if (!href || seen.has(href) || href.includes('/slide/')) continue;
            if (href.includes('/slides/all') || href.replace(/\\/$/, '').endsWith('/slides')) continue;
            const card = anchor.closest('.card, .o_wslides_card, .col, article, li, div') || anchor;
            const text = clean(card.innerText || anchor.innerText || '');
            const title = clean(anchor.innerText || text.split('\\n')[0] || '');
            if (!title || title.length < 4) continue;
            seen.add(href);
            result.push({ title, url: href, text });
          }
          return result;
        }
        """
        raw_courses = page.evaluate(script)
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
            progress = parse_percent(text)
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

    def _extract_course_detail(self, page, fallback: CourseInfo) -> CourseInfo:
        script = """
        () => {
          const clean = (text) => (text || '').replace(/\\s+/g, ' ').trim();
          const absolutize = (href) => {
            try { return new URL(href, location.href).href; } catch { return href || ''; }
          };
          const bodyText = clean(document.body ? document.body.innerText : '');
          const heading = clean((document.querySelector('h1') || {}).innerText || '');
          const lessons = [];
          const anchors = Array.from(document.querySelectorAll('a[href*="/slides/slide/"], a[href*="/slides/"][href*="-"]'));
          const seen = new Set();
          for (const anchor of anchors) {
            const href = absolutize(anchor.getAttribute('href'));
            if (!href || seen.has(href)) continue;
            if (href.includes('/slides/all')) continue;
            const row = anchor.closest('li, tr, .list-group-item, .o_wslides_lesson, .o_wslides_slides_list_slide, div') || anchor;
            const rowText = clean(row.innerText || anchor.innerText || '');
            const title = clean(anchor.innerText || rowText);
            if (!title || title.length < 2) continue;
            const percentMatch = rowText.match(/(\\d{1,3})\\s*%/);
            const progress = percentMatch ? Number(percentMatch[1]) : null;
            const iconText = clean(row.querySelector('.fa-file-pdf-o, .fa-file-pdf, .fa-youtube-play, .fa-play, i, svg')?.className?.toString() || '');
            seen.add(href);
            lessons.push({ title, url: href, text: rowText, progress, kind: iconText });
          }
          return { title: heading, bodyText, lessons };
        }
        """
        raw = page.evaluate(script)
        body_text = normalize_space(str(raw.get("bodyText", "")))
        title = normalize_space(str(raw.get("title", ""))) or fallback.title
        progress = parse_percent(body_text)
        completed_seconds = parse_vietnamese_duration_seconds(body_text)
        lessons: list[LessonInfo] = []
        for raw_lesson in raw.get("lessons", []):
            text = normalize_space(str(raw_lesson.get("text", "")))
            lesson_progress = raw_lesson.get("progress")
            if lesson_progress is None:
                lesson_progress = parse_percent(text)
            if lesson_progress is None:
                lesson_title = normalize_space(str(raw_lesson.get("title", "")))
                lesson_progress = infer_percent_after_title(body_text, lesson_title)
            if lesson_progress is not None:
                lesson_progress = int(lesson_progress)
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

    def _save_catalog(self, catalog: CourseCatalog) -> None:
        catalog_dir = self.options.logs_dir / "catalog"
        catalog_dir.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(catalog_to_dict(catalog), ensure_ascii=False, indent=2)
        (catalog_dir / "latest.json").write_text(payload + "\n", encoding="utf-8")
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        (catalog_dir / f"{stamp}.json").write_text(payload + "\n", encoding="utf-8")

    def _open_next_unfinished_lesson(self, context, page) -> None:
        catalog = self._last_catalog or self._scan_course_catalog(context, page)
        self._open_next_from_catalog(page, catalog)

    def _open_next_unfinished_lesson_from_page(self, page) -> None:
        if self._last_catalog is None:
            raise BrowserAutomationError("Chua co catalog. Hay bam 'Quet khoa' truoc khi tu chuyen khoa.")
        self._open_next_from_catalog(page, self._last_catalog)

    def _open_next_from_catalog(self, page, catalog: CourseCatalog) -> None:
        for course in catalog.courses:
            if course.completed:
                continue
            for lesson in course.lessons:
                if not lesson.completed:
                    page.goto(lesson.url, wait_until="domcontentloaded")
                    self._save_browser_state(page)
                    self._catalog_scan_requested = True
                    self._emit(f"[CATALOG] Da mo bai can hoc: {course.title} / {lesson.title}", force=True)
                    return
            page.goto(course.url, wait_until="domcontentloaded")
            self._save_browser_state(page)
            self._catalog_scan_requested = True
            self._emit(f"[CATALOG] Khoa chua 100%, da mo khoa: {course.title}", force=True)
            return
        self._emit("[CATALOG] Tat ca khoa/bai trong danh sach deu da hoan thanh.", force=True)

    def _read_timer(self, page) -> TimerValue:
        network_value = self._read_timer_from_network()
        if network_value is not None:
            if self.options.safe_dom_confirmation:
                dom_value = self._read_timer_from_dom_data(page)
                if dom_value is None:
                    raise BrowserAutomationError("Bo loc an toan: API co timer nhung DOM chua xac nhan duoc.")
                if abs(_timer_to_seconds(network_value) - _timer_to_seconds(dom_value)) > 2:
                    raise BrowserAutomationError(f"Bo loc an toan: API={network_value}, DOM={dom_value} khong khop.")
                self._last_timer_source = "NETWORK+DOM"
                return network_value
            self._last_timer_source = "NETWORK"
            return network_value
        dom_value = self._read_timer_from_dom_data(page)
        if dom_value is not None:
            self._last_timer_source = "DOM-DATA"
            return dom_value
        raise BrowserAutomationError(
            "Chua bat duoc API countdown hoac DOM data-end-time. Hay mo dung trang bai hoc hoac reload trang sau khi tool da chay."
        )

    def check_next_button(self, page=None) -> tuple[bool, str]:
        target_page = page or self._active_page
        if target_page is None:
            return False, "Chua co tab dang hoat dong de kiem tra selector."
        name_pattern = re.compile(re.escape(self.options.next_button_text), re.IGNORECASE)
        details: list[str] = []
        for frame in target_page.frames:
            checks = [
                ("selector", frame.locator(self.options.next_button_selector)),
                ("button text", frame.get_by_role("button", name=name_pattern)),
                ("link text", frame.get_by_role("link", name=name_pattern)),
            ]
            for label, locator in checks:
                try:
                    count = locator.count()
                    details.append(f"{label}={count}")
                    if count > 0:
                        return True, f"Tim thay nut bang {label}: {count}"
                except Exception as exc:
                    details.append(f"{label}=loi {exc}")
        return False, "Khong tim thay nut. " + "; ".join(details)

    def _on_response(self, response) -> None:
        url = response.url
        if "countdown" not in url.lower():
            return
        try:
            if response.status < 200 or response.status >= 300:
                return
            content_type = response.headers.get("content-type", "")
            if "json" not in content_type.lower():
                return
            payload = response.json()
            if self.options.debug:
                self._dump_countdown_payload(url, payload)
            value = parse_timer_from_network_payload(payload)
        except Exception as exc:
            if self.options.debug:
                self._dump_countdown_response_error(url, str(exc))
            return

        with self._network_timer_lock:
            self._network_timer_value = value
            self._network_timer_monotonic = time.monotonic()
            self._last_countdown_url = url
        self._emit(f"[NETWORK] countdown response: {value}", force=True)
        self._history("timer_network", url=url, timer=str(value))

    def _read_timer_from_network(self) -> TimerValue | None:
        with self._network_timer_lock:
            value = self._network_timer_value
            captured_at = self._network_timer_monotonic
        if value is None:
            return None

        elapsed = max(0, int(time.monotonic() - captured_at))
        total = max(0, value.hours * 3600 + value.minutes * 60 + value.seconds - elapsed)
        return TimerValue(
            hours=total // 3600,
            minutes=(total % 3600) // 60,
            seconds=total % 60,
        )

    def _clear_network_timer(self) -> None:
        with self._network_timer_lock:
            self._network_timer_value = None
            self._network_timer_monotonic = 0.0
            self._last_countdown_url = ""

    def _read_timer_from_dom_data(self, page) -> TimerValue | None:
        script = """
        () => {
          const nodes = Array.from(document.querySelectorAll(
            '.ect_countdown[data-end-time], [data-snippet="ect_countdown"][data-end-time], [data-end-time]'
          ));
          const isVisible = (node) => {
            const style = window.getComputedStyle(node);
            const rect = node.getBoundingClientRect();
            return style.display !== 'none' && style.visibility !== 'hidden' && rect.width > 0 && rect.height > 0;
          };
          const collectText = (node) => {
            if (!node) return '';
            if (node.nodeType === Node.TEXT_NODE) {
              return node.textContent || '';
            }
            if (node.nodeType !== Node.ELEMENT_NODE) {
              return '';
            }
            const tag = node.tagName ? node.tagName.toLowerCase() : '';
            if (tag === 'script' || tag === 'style') {
              return '';
            }
            let parts = [];
            for (const child of node.childNodes) {
              const value = collectText(child);
              if (value) parts.push(value);
            }
            return parts.join(' ');
          };
          for (const node of nodes) {
            const raw = node.getAttribute('data-end-time');
            const end = Number.parseFloat(raw || '');
            const text = collectText(node).replace(/\\s+/g, ' ').trim();
            const innerText = (node.innerText || '').replace(/\\s+/g, ' ').trim();
            const subtree = `${text} ${innerText}`.replace(/\\s+/g, ' ').trim();
            const visible = isVisible(node);
            const remaining = Number.isFinite(end) ? Math.max(0, end - Date.now() / 1000) : null;
            if (visible) {
              return {
                remaining,
                raw,
                selector: node.id ? `#${node.id}` : node.className,
                text,
                innerText,
                subtree,
                outerHTML: (node.outerHTML || '').slice(0, 400),
                visible
              };
            }
          }
          return null;
        }
        """
        candidates: list[dict[str, object]] = []
        for frame in page.frames:
            try:
                data = frame.evaluate(script)
            except Exception:
                continue
            if not data:
                continue
            try:
                candidates.append(data)
            except (KeyError, TypeError, ValueError, BrowserAutomationError):
                continue
        if not candidates:
            return None

        visible_candidates = [item for item in candidates if bool(item.get("visible"))]
        ranked_candidates = visible_candidates or candidates
        ranked_candidates = sorted(
            ranked_candidates,
            key=lambda item: float(item.get("remaining") or -1),
            reverse=True,
        )

        chosen = ranked_candidates[0]
        if self.options.debug:
            summary = ", ".join(
                (
                    f"{item.get('selector', '?')}={float(item.get('remaining') or -1):.1f}"
                    f"{'v' if item.get('visible') else 'h'} text='{str(item.get('subtree') or item.get('innerText') or item.get('text') or '')[:80]}'"
                )
                for item in sorted(candidates, key=lambda item: float(item.get("remaining") or -1), reverse=True)[:5]
            )
            self._emit(f"[DOM-DATA DEBUG] {summary}", force=True)

        text = str(chosen.get("subtree") or chosen.get("innerText") or chosen.get("text") or "")
        if text.strip():
            try:
                return parse_timer_from_countdown_text(text)
            except BrowserAutomationError:
                pass

        remaining = float(chosen.get("remaining") or -1)
        if remaining < 0:
            return None
        return timer_from_remaining_seconds(remaining)

    def _dump_countdown_response_error(self, url: str, error: str) -> None:
        debug_dir = self.options.logs_dir / "browser-debug"
        debug_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        try:
            (debug_dir / f"{stamp}-countdown-error.json").write_text(
                json.dumps({"url": url, "error": error}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    def _dump_countdown_payload(self, url: str, payload: object) -> None:
        debug_dir = self.options.logs_dir / "browser-debug"
        debug_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        try:
            (debug_dir / f"{stamp}-countdown-payload.json").write_text(
                json.dumps({"url": url, "payload": payload}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    def _track_countdown_progress(self, page, value: TimerValue) -> None:
        current_url = str(page.url or "")
        current_remaining = value.hours * 3600 + value.minutes * 60 + value.seconds
        now = time.monotonic()

        if (
            self._last_countdown_remaining_seconds is not None
            and self._last_countdown_slide_url == current_url
            and self._last_countdown_remaining_seconds > current_remaining
        ):
            delta = self._last_countdown_remaining_seconds - current_remaining
            elapsed = now - self._last_countdown_tick_monotonic
            max_allowed_delta = max(5, int(elapsed * 2.0 + 3))
            if 0 < delta <= max_allowed_delta:
                today_sec = add_today_study_seconds(self.options.logs_dir, delta)
                if self.study_time_callback is not None:
                    try:
                        self.study_time_callback(today_sec)
                    except Exception:
                        pass
                if today_sec >= self.options.daily_limit_seconds:
                    limit_text = format_duration(self.options.daily_limit_seconds)
                    self._emit(
                        f"[GIỚI HẠN 10 GIỜ] Đã hoàn thành đủ {limit_text} countdown hôm nay! Tự động dừng Chrome và thoát app...",
                        force=True,
                    )
                    self.stop_requested = True
                    if self.limit_reached_callback is not None:
                        try:
                            self.limit_reached_callback(today_sec)
                        except Exception:
                            pass

        self._last_countdown_remaining_seconds = current_remaining
        self._last_countdown_slide_url = current_url
        self._last_countdown_tick_monotonic = now

    def _handle_timer_value(self, page, value: TimerValue) -> None:
        if value.is_zero:
            self._zero_reads += 1
        else:
            self._zero_reads = 0

        if self._zero_reads < self.options.min_consecutive_zero_reads:
            return

        if time.monotonic() - self._last_click_monotonic < self.options.click_lock_seconds:
            return

        if self.options.dry_run:
            self._emit(f"[DRY-RUN/BROWSER] Se click '{self.options.next_button_text}', nhung da bo qua.", force=True)
            self._history("next_click_dry_run", url=page.url, timer=str(value), source=self._last_timer_source)
            self._last_click_monotonic = time.monotonic()
            self._zero_reads = 0
            return

        before_url = page.url
        before_text = self._safe_page_text(page)
        ok, detail = self.check_next_button(page)
        if not ok:
            if self.options.auto_open_next_course:
                self._emit("[CATALOG] Nut Trang sau khong san sang, thu mo bai/khoa chua hoan thanh tiep theo.", force=True)
                self._open_next_unfinished_lesson_from_page(page)
                self._last_click_monotonic = time.monotonic()
                self._zero_reads = 0
                return
            raise BrowserAutomationError(f"Kiem tra selector that bai truoc khi click: {detail}")
        self._click_next_button(page)
        self._clear_network_timer()
        self._last_countdown_remaining_seconds = None
        self._last_countdown_slide_url = ""
        self._last_click_monotonic = time.monotonic()
        self._zero_reads = 0
        self._history("next_click", url=before_url, timer=str(value), source=self._last_timer_source)
        self._emit(
            f"[CLICK/BROWSER] Da click '{self.options.next_button_text}' luc {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            force=True,
        )
        if self._wait_for_page_change(page, before_url, before_text):
            self._emit("[PAGE/BROWSER] Da xac nhan trang thay doi.", force=True)
            self._save_browser_state(page)
            self._catalog_scan_requested = True
        else:
            self._emit("[PAGE WARNING/BROWSER] Chua xac nhan duoc trang da thay doi.", force=True)

    def _handle_periodic_clicks(self) -> None:
        targets = [target for target in self.options.auto_click_buttons if target.enabled and target.trigger == "periodic"]
        if not targets:
            return
        now = time.monotonic()
        for target in sorted(targets, key=lambda item: item.order):
            interval = max(1.0, float(target.delay_after_seconds))
            key = f"{target.order}:{target.name}"
            last = self._last_periodic_clicks.get(key, 0.0)
            if now - last < interval:
                continue
            self._last_periodic_clicks[key] = now
            if self.options.dry_run:
                self._emit(f"[AUTOCLICK DRY-RUN] {key} tai ({target.point.x}, {target.point.y})", force=True)
                self._history("periodic_click_dry_run", target=asdict(target))
                continue
            click_point = logical_point_to_virtual_image_point(target.point)
            pyautogui.click(click_point.x, click_point.y)
            self._emit(f"[AUTOCLICK] {key} tai ({target.point.x}, {target.point.y})", force=True)
            self._history("periodic_click", target=asdict(target))

    def _click_next_button(self, page) -> None:
        name_pattern = re.compile(re.escape(self.options.next_button_text), re.IGNORECASE)
        last_error: Exception | None = None
        for frame in page.frames:
            locators = [
                frame.locator(self.options.next_button_selector),
                frame.get_by_role("button", name=name_pattern),
                frame.get_by_role("link", name=name_pattern),
                frame.get_by_text(name_pattern),
            ]
            for locator in locators:
                try:
                    if locator.count() == 0:
                        continue
                    target = locator.first
                    target.scroll_into_view_if_needed(timeout=2000)
                    target.click(timeout=5000)
                    return
                except Exception as exc:
                    last_error = exc
        detail = f": {last_error}" if last_error else ""
        raise BrowserAutomationError(f"Khong click duoc nut '{self.options.next_button_text}'{detail}")

    def _safe_page_text(self, page) -> str:
        parts: list[str] = []
        for frame in page.frames:
            try:
                body = frame.locator("body")
                if body.count() > 0:
                    parts.append(body.first.inner_text(timeout=500))
            except Exception:
                continue
        return "\n".join(parts)

    def _wait_for_page_change(self, page, before_url: str, before_text: str) -> bool:
        deadline = time.monotonic() + self.options.page_change_timeout_seconds
        while time.monotonic() < deadline and not self.stop_requested:
            try:
                page.wait_for_load_state("domcontentloaded", timeout=1000)
            except Exception:
                pass
            if page.url != before_url:
                return True
            current_text = self._safe_page_text(page)
            if current_text and current_text != before_text:
                return True
            time.sleep(0.5)
        return False
