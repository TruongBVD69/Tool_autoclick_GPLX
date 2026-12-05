from __future__ import annotations

import json
import os
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import Callable

import pyautogui
from pynput import keyboard

from browser_timer import (
    COUNTDOWN_DOM_DATA_SCRIPT,
    BrowserAutomationError,
    _timer_to_seconds,
    countdown_after_elapsed,
    next_button_locators,
    parse_timer_from_countdown_text,
    parse_timer_from_network_payload,
    parse_timer_from_text_candidates,
    parse_timer_from_visible_text,
    timer_from_dom_countdown,
    timer_from_epoch_end_time,
    timer_from_remaining_seconds,
)
from config import ClickTarget
from course_catalog import (
    COURSE_DETAIL_SCRIPT,
    COURSE_LIST_SCRIPT,
    DEFAULT_DAILY_LIMIT_SECONDS,
    CourseCatalog,
    CourseInfo,
    add_today_study_seconds,
    catalog_to_dict,
    countdown_study_delta,
    format_duration,
    get_today_study_seconds,
    load_today_app_seconds,
    normalize_space,
    parse_course_detail,
    parse_listed_courses,
    parse_percent,
    parse_vietnamese_duration_seconds,
    reset_today_study_seconds,
)
from power import prevent_sleep, restore_sleep
from runtime_paths import app_root
from screen_capture import logical_point_to_virtual_image_point
from timer_value import TimerValue


StatusCallback = Callable[[str], None]
CatalogCallback = Callable[[CourseCatalog], None]
StudyTimeCallback = Callable[[int], None]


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
            courses = parse_listed_courses(scan_page.evaluate(COURSE_LIST_SCRIPT))
            self._emit(f"[CATALOG] Tim thay {len(courses)} khoa hoc.", force=True)
            for index, course in enumerate(courses, start=1):
                try:
                    scan_page.goto(course.url, wait_until="domcontentloaded")
                    try:
                        scan_page.wait_for_load_state("networkidle", timeout=5000)
                    except Exception:
                        pass
                    detail = parse_course_detail(scan_page.evaluate(COURSE_DETAIL_SCRIPT), course)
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
                if not lesson.is_complete:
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

        return countdown_after_elapsed(value, time.monotonic() - captured_at)

    def _clear_network_timer(self) -> None:
        with self._network_timer_lock:
            self._network_timer_value = None
            self._network_timer_monotonic = 0.0
            self._last_countdown_url = ""

    def _read_timer_from_dom_data(self, page) -> TimerValue | None:
        candidates: list[dict[str, object]] = []
        for frame in page.frames:
            try:
                data = frame.evaluate(COUNTDOWN_DOM_DATA_SCRIPT)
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

        return timer_from_dom_countdown(chosen)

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
            delta = countdown_study_delta(
                self._last_countdown_remaining_seconds, current_remaining, now - self._last_countdown_tick_monotonic
            )
            if delta:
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
        last_error: Exception | None = None
        for frame in page.frames:
            for locator in next_button_locators(frame, self.options.next_button_selector, self.options.next_button_text):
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
