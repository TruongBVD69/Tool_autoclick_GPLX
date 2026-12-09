from __future__ import annotations

import asyncio
import logging
import os
import tkinter as tk
from contextlib import asynccontextmanager
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event, Thread
from time import monotonic
from tkinter import messagebox, simpledialog, ttk
from tkinter.scrolledtext import ScrolledText
from urllib.parse import urlsplit

from playwright.async_api import Page
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import async_playwright

from app_style import DARK_THEME, FONT, LIGHT_THEME, ThemeTokens, apply_style
from app_update import UpdateAuthError, UpdateError, UpdateRelease, cleanup_update, download_update, find_update, launch_update
from app_version import APP_VERSION
from course_catalog import (
    COURSE_DETAIL_SCRIPT, COURSE_LIST_SCRIPT, DEFAULT_DAILY_LIMIT_SECONDS, CourseCatalog, CourseInfo,
    format_duration, parse_course_detail, parse_listed_courses,
)
from power import prevent_sleep, restore_sleep
from runtime_paths import app_root, bundled_resource, local_data_root
from student_navigation import LessonActivity, LessonNetworkCountdown, lesson_key, monitor_learning
from student_settings import STUDENT_LIMIT, StudyDay, load_ota_key, load_student_state, save_ota_key, save_students
from ui_widgets import (
    ModernEntry,
    NumberBadge,
    PillButton,
    RoundedSurface,
    SegmentedControl,
    SmoothProgressBar,
    StatusPill,
    ToastBanner,
)


LOGIN_URL = "https://daotaoltx.eco-tek.com.vn/web/login"
LOGIN_SITE = urlsplit(LOGIN_URL)
COURSE_LIST_URL = LOGIN_SITE._replace(path="/slides/all", query="my=1").geturl()


@dataclass
class CourseScan:
    message: str
    catalog: CourseCatalog | None = None
    account: str = ""
    failed_urls: set[str] = field(default_factory=set)


@dataclass(frozen=True)
class StudyUpdate:
    account: str
    day: StudyDay


@dataclass(frozen=True)
class ScanAvailability:
    ready: bool


def course_summary(catalog: CourseCatalog) -> str:
    return f"{len(catalog.courses)} khóa học · {catalog.total_lessons} bài học"


def is_ecotek_url(url: str) -> bool:
    target = urlsplit(url)
    return target.scheme == LOGIN_SITE.scheme and target.netloc == LOGIN_SITE.netloc


def is_login_url(url: str) -> bool:
    return is_ecotek_url(url) and urlsplit(url).path == LOGIN_SITE.path


async def open_student_page(
    page: Page, index: int, account: str, password: str, updates: SimpleQueue, stop: Event, running: Event
) -> bool:
    try:
        response = await page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=20000)
        if response is None or not response.ok or not is_login_url(page.url):
            updates.put((index, "Không mở được trang đăng nhập EcoTek"))
            return False

        form = page.locator("form").filter(has=page.get_by_label("Mật khẩu", exact=True))
        submit = form.get_by_role("button", name="Đăng nhập", exact=True)
        action, method = await submit.evaluate(
            "button => [button.hasAttribute('formaction') ? button.formAction : button.form.action, "
            "button.hasAttribute('formmethod') ? button.formMethod : button.form.method]",
            timeout=10000,
        )
        if not is_login_url(action) or method.lower() != "post":
            updates.put((index, "Biểu mẫu EcoTek đã thay đổi. Kiểm tra trong Chromium."))
            return False

        await form.get_by_label("Email", exact=True).fill(account, timeout=10000)
        await form.get_by_label("Mật khẩu", exact=True).fill(password, timeout=10000)
        while not running.is_set() and not stop.is_set():
            await asyncio.sleep(0.1)
        if stop.is_set():
            return False
        await submit.click(timeout=10000)
        await page.wait_for_url(
            lambda url: is_ecotek_url(url) and not is_login_url(url),
            wait_until="domcontentloaded",
            timeout=10000,
        )
        updates.put((index, "Đã đăng nhập"))
        return True
    except PlaywrightError:
        updates.put((index, "Chưa xác nhận đăng nhập. Kiểm tra trong Chromium."))
        return False


async def read_course_detail(scan_page: Page, course: CourseInfo) -> CourseInfo | None:
    response = await scan_page.goto(course.url, wait_until="domcontentloaded", timeout=15000)
    if (response is None or not response.ok or not is_ecotek_url(scan_page.url)
            or urlsplit(scan_page.url).path.rstrip("/") != urlsplit(course.url).path.rstrip("/")):
        return None
    raw = await scan_page.evaluate(COURSE_DETAIL_SCRIPT)
    return parse_course_detail(raw, course, infer_missing_progress=False)


async def scan_student_courses(
    page: Page, index: int, account: str, updates: SimpleQueue, stop: Event
) -> CourseScan | None:
    updates.put((index, CourseScan("Đang quét khóa học…")))
    scan_page = None
    try:
        scan_page = await page.context.new_page()
        response = await scan_page.goto(COURSE_LIST_URL, wait_until="domcontentloaded", timeout=20000)
        if (response is None or not response.ok or not is_ecotek_url(scan_page.url)
                or urlsplit(scan_page.url).path.rstrip("/") != "/slides/all"):
            updates.put((index, CourseScan("Không tải được danh sách khóa học.")))
            return
        courses = parse_listed_courses(await scan_page.evaluate(COURSE_LIST_SCRIPT))
        courses = [course for course in courses if is_ecotek_url(course.url)]
        failed_urls = set()
        for course in courses:
            if stop.is_set():
                return
            try:
                detail = await read_course_detail(scan_page, course)
                if detail is None:
                    failed_urls.add(course.url)
                    continue
                if detail.progress_percent is not None:
                    course.progress_percent = detail.progress_percent
                if detail.completed_seconds:
                    course.completed_seconds = detail.completed_seconds
                course.lessons = [lesson for lesson in detail.lessons if is_ecotek_url(lesson.url)]
            except PlaywrightError:
                failed_urls.add(course.url)
        catalog = CourseCatalog(datetime.now().isoformat(timespec="seconds"), COURSE_LIST_URL, courses)
        message = course_summary(catalog) if courses else "Chưa tìm thấy khóa học."
        result = CourseScan(message, catalog, account, failed_urls)
        updates.put((index, deepcopy(result)))
        return result
    except PlaywrightError:
        updates.put((index, CourseScan("Không quét được danh sách khóa học.")))
    finally:
        if scan_page is not None and not scan_page.is_closed():
            await scan_page.close()


async def tile_windows(pages: list[Page]) -> None:
    left, top, width, height = await pages[0].evaluate(
        "() => [screen.availLeft, screen.availTop, screen.availWidth, screen.availHeight]"
    )
    half_width, half_height = width // 2, height // 2
    for index, page in enumerate(pages):
        row, column = divmod(index, 2)
        cdp = await page.context.new_cdp_session(page)
        try:
            window = await cdp.send("Browser.getWindowForTarget")
            window_id = window["windowId"]
            if window["bounds"]["windowState"] != "normal":
                await cdp.send("Browser.setWindowBounds", {"windowId": window_id, "bounds": {"windowState": "normal"}})
            await cdp.send("Browser.setWindowBounds", {
                "windowId": window_id,
                "bounds": {
                    "left": left + column * half_width,
                    "top": top + row * half_height,
                    "width": half_width if column == 0 else width - half_width,
                    "height": half_height if row == 0 else height - half_height,
                },
            })
        finally:
            await cdp.detach()


async def run_student_session(
    page: Page, index: int, account: str, password: str, updates: SimpleQueue, stop: Event, running: Event,
    saved_study: StudyDay | None = None, scan_request: Event | None = None,
) -> None:
    network = LessonNetworkCountdown(page, LOGIN_URL, running)
    try:
        authenticated = await open_student_page(page, index, account, password, updates, stop, running)
        if authenticated:
            result = await scan_student_courses(page, index, account, updates, stop)
        else:
            result = None
            updates.put((index, CourseScan("Chưa quét vì đăng nhập chưa thành công.")))
    except BaseException:
        network.close()
        raise
    del password

    def report(message: str) -> None:
        updates.put((index, message))

    def study_updated(day: StudyDay) -> None:
        updates.put((index, StudyUpdate(account, day)))

    def activity_updated(activity: LessonActivity) -> None:
        updates.put((index, activity))

    catalog = result.catalog if result else None
    catalog_lock = asyncio.Lock()
    pending_courses: asyncio.Queue[str] = asyncio.Queue()
    pending_course_urls: set[str] = set()

    async def rescan_courses() -> CourseCatalog | None:
        nonlocal result, catalog
        try:
            if not is_ecotek_url(page.url) or is_login_url(page.url):
                updates.put((index, CourseScan("Đăng nhập EcoTek trước khi quét khóa học.")))
                return None
            async with catalog_lock:
                updated = await scan_student_courses(page, index, account, updates, stop)
                if updated is None:
                    return None
                result = updated
                catalog = updated.catalog
                return catalog
        finally:
            updates.put((index, ScanAvailability(not stop.is_set() and not page.is_closed())))

    def request_course_refresh(key: str) -> None:
        course = next((course for course in catalog.courses
                       if any(lesson_key(lesson.url, LOGIN_URL) == key for lesson in course.lessons)), None) if catalog else None
        if course is not None and course.url not in pending_course_urls:
            pending_course_urls.add(course.url)
            pending_courses.put_nowait(course.url)

    async def refresh_course_progress() -> None:
        while not stop.is_set() and not page.is_closed():
            course_url = await pending_courses.get()
            scan_page = None
            try:
                async with catalog_lock:
                    course = next((item for item in catalog.courses if item.url == course_url), None) if catalog else None
                    if course is None:
                        continue
                    scan_page = await page.context.new_page()
                    detail = await read_course_detail(scan_page, course)
                    if detail is None:
                        continue
                    changed = False
                    if detail.progress_percent is not None and detail.progress_percent != course.progress_percent:
                        course.progress_percent = detail.progress_percent
                        changed = True
                    if detail.completed_seconds and detail.completed_seconds != course.completed_seconds:
                        course.completed_seconds = detail.completed_seconds
                        changed = True
                    refreshed_lessons = {lesson_key(lesson.url, LOGIN_URL): lesson for lesson in detail.lessons}
                    for lesson in course.lessons:
                        refreshed = refreshed_lessons.get(lesson_key(lesson.url, LOGIN_URL))
                        if refreshed is None or refreshed.progress_percent is None:
                            continue
                        if (lesson.progress_percent, lesson.completed) != (refreshed.progress_percent, refreshed.completed):
                            lesson.progress_percent = refreshed.progress_percent
                            lesson.completed = refreshed.completed
                            changed = True
                    if changed:
                        updates.put((index, deepcopy(result)))
            except PlaywrightError:
                logging.warning("Could not refresh course progress for student %s", index + 1)
            finally:
                pending_course_urls.discard(course_url)
                if scan_page is not None and not scan_page.is_closed():
                    await scan_page.close()

    progress_task = asyncio.create_task(refresh_course_progress())
    try:
        updates.put((index, ScanAvailability(not stop.is_set() and not page.is_closed())))
        await monitor_learning(
            page, catalog, LOGIN_URL, stop, running, report, request_course_refresh,
            network=network, saved_study=saved_study, study_updated=study_updated,
            activity_updated=activity_updated, verify_lesson=request_course_refresh,
            scan_request=scan_request, rescan_courses=rescan_courses,
        )
    finally:
        updates.put((index, ScanAvailability(False)))
        progress_task.cancel()
        await asyncio.gather(progress_task, return_exceptions=True)


async def open_sessions(
    credentials: list[tuple[str, str]], updates: SimpleQueue, stop: Event, running: Event,
    study_days: dict[str, StudyDay],
    scan_requests: list[Event],
) -> None:
    async with student_chromium() as browser:
        tasks = []
        try:
            pages = []
            for _ in credentials:
                context = await browser.new_context(no_viewport=True)
                pages.append(await context.new_page())

            if len(pages) > 1:
                try:
                    await tile_windows(pages)
                except PlaywrightError:
                    logging.warning("Could not arrange Chromium windows")
                updates.put((None, "minimize"))

            tasks = [
                asyncio.create_task(run_student_session(
                    page, index, account, password, updates, stop, running, study_days.get(account), scan_requests[index]
                ))
                for index, (page, (account, password)) in enumerate(zip(pages, credentials))
            ]
            credentials.clear()
            while not stop.is_set() and browser.is_connected():
                if all(task.done() for task in tasks):
                    await asyncio.gather(*tasks)
                    break
                await asyncio.sleep(0.25)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


@asynccontextmanager
async def student_chromium():
    bundled_browsers = app_root() / "ms-playwright"
    browser_cache = bundled_browsers if bundled_browsers.is_dir() else local_data_root().parent / "ms-playwright"
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(browser_cache))
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=False, timeout=20000)
        try:
            yield browser
        finally:
            await browser.close()


def _classify_student_status(message: str, *, is_running: bool, is_active: bool) -> tuple[str, str]:
    text = (message or "").strip()
    lower = text.lower()
    if "đã đủ 10 giờ" in lower:
        return ("Đủ 10 giờ", "warning")
    if any(token in lower for token in ("không ", "chưa xác nhận", "nhập đủ", "đã thay đổi", "lỗi")):
        return ("Cần kiểm tra", "danger")
    if "đã hoàn thành" in lower or "cuối danh sách" in lower:
        return ("Hoàn thành", "accent")
    if not is_active:
        return ("Sẵn sàng", "neutral")
    if not is_running or "tạm dừng" in lower:
        return ("Tạm dừng", "paused")
    if not text:
        return ("Đang chạy", "running")
    if any(token in lower for token in ("chờ", "chưa chuyển", "thử lại", "đang đăng nhập", "đang quét")):
        return ("Đang xử lý", "paused")
    if any(token in lower for token in ("đang theo dõi", "đã đăng nhập", "đã bấm", "đã mở bài")):
        return ("Đang học", "running")
    return (text if len(text) <= 18 else "Đang hoạt động", "running")


class StudentLogin(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(f"Auto Next Page — v{APP_VERSION}")
        self.iconbitmap(default=str(bundled_resource("assets", "AutoNextPage.ico")))
        self.geometry("1200x840")
        self.minsize(900, 640)
        self.state("zoomed")

        self.theme: ThemeTokens = LIGHT_THEME
        apply_style(self, self.theme)

        self.bind("<Escape>", lambda _event: self.set_fullscreen(False))
        self.bind("<F11>", lambda _event: self.toggle_fullscreen())
        self.bind("<Control-s>", lambda _event: self.save_settings())
        self.bind("<Control-S>", lambda _event: self.save_settings())

        self.settings_path = local_data_root() / "students.dpapi"
        self.update_key_path = local_data_root() / "ota-key.dpapi"
        self.count = tk.StringVar(value="1")
        self.save_status = tk.StringVar()
        self.monitor_status = tk.StringVar(value="Sẵn sàng")
        self.updates = SimpleQueue()
        self.stop = Event()
        self.update_results: SimpleQueue[UpdateRelease | Path | UpdateError | int | None] = SimpleQueue()
        self.update_dialog: tk.Toplevel | None = None
        self.update_status = tk.StringVar()
        self.downloaded_bytes = tk.IntVar()
        self.update_key = os.environ.get("AUTONEXTPAGE_OTA_API_KEY", "").strip()
        if not self.update_key:
            try:
                self.update_key = load_ota_key(self.update_key_path)
            except (OSError, UnicodeError):
                logging.warning("Could not read the local OTA key")
        self.running = Event()
        self.worker = None
        self.cleared_courses: set[int] = set()
        self.scan_requests = [Event() for _ in range(STUDENT_LIMIT)]
        self.scan_buttons: list[PillButton] = []
        self.study_days: dict[str, StudyDay] = {}
        self.study_dirty = False
        self.last_study_save = monotonic()
        self.display_day = date.today()
        self._wheel_remainder = 0

        self._themed_surfaces: list[RoundedSurface] = []
        self._themed_buttons: list[PillButton] = []
        self._themed_entries: list[ModernEntry] = []
        self._themed_pills: list[StatusPill] = []
        self._themed_bars: list[SmoothProgressBar] = []
        self._themed_controls: list[SegmentedControl] = []
        self._themed_frames: list[tuple[tk.Misc, str]] = []

        # Top Brand Bar
        hero = ttk.Frame(self, style="Hero.TFrame", padding=(24, 12))
        hero.pack(fill="x")
        self.brand_icon = tk.PhotoImage(master=self, file=str(bundled_resource("assets", "AutoNextPage.png")))
        ttk.Label(hero, image=self.brand_icon, style="HeroSub.TLabel").grid(row=0, column=0, rowspan=2, padx=(0, 12))
        title_row = ttk.Frame(hero, style="Hero.TFrame")
        title_row.grid(row=0, column=1, sticky="sw")
        ttk.Label(title_row, text="Auto Next Page", style="HeroTitle.TLabel").pack(side="left")
        ttk.Label(title_row, text=f"v{APP_VERSION}", style="HeroBadge.TLabel").pack(side="left", padx=(10, 0), pady=(2, 0))
        ttk.Label(hero, text="Trình điều phối phiên học EcoTek tự động", style="HeroSub.TLabel").grid(
            row=1, column=1, sticky="nw"
        )
        hero.columnconfigure(2, weight=1)

        tools = ttk.Frame(hero, style="Hero.TFrame")
        tools.grid(row=0, column=3, rowspan=2, sticky="e")
        self.theme_button = PillButton(
            tools, text="Giao diện tối", variant="hero", theme=self.theme, outer_bg_token="bg_header",
            command=self.toggle_theme, padx=12, pady=6,
        )
        self.theme_button.pack(side="left", padx=(0, 8))
        self._themed_buttons.append(self.theme_button)

        self.save_button = PillButton(
            tools, text="Lưu thông tin", variant="hero", theme=self.theme, outer_bg_token="bg_header",
            command=self.save_settings, padx=12, pady=6,
        )
        self.save_button.pack(side="left", padx=(0, 8))
        self._themed_buttons.append(self.save_button)

        self.fullscreen_button = PillButton(
            tools, text="Toàn màn hình", variant="hero", theme=self.theme, outer_bg_token="bg_header",
            command=self.toggle_fullscreen, padx=12, pady=6,
        )
        self.fullscreen_button.pack(side="left")
        self._themed_buttons.append(self.fullscreen_button)

        panel = ttk.Frame(self, padding=(20, 14, 20, 8))
        panel.pack(fill="both", expand=True)

        # Command Toolbar
        toolbar_surface = RoundedSurface(
            panel, theme=self.theme, radius=12, padding=(16, 10), bg_token="bg_surface", outer_bg_token="bg_app"
        )
        toolbar_surface.pack(fill="x")
        self._themed_surfaces.append(toolbar_surface)
        header = toolbar_surface.body
        header.columnconfigure(0, weight=1, uniform="header_sides")
        header.columnconfigure(2, weight=1, uniform="header_sides")

        selection = ttk.Frame(header, style="Surface.TFrame")
        selection.grid(row=0, column=0, sticky="w")
        ttk.Label(selection, text="Số học viên", style="Field.TLabel").pack(side="left", padx=(0, 10))
        self.count_picker = SegmentedControl(
            selection,
            options=tuple(str(i) for i in range(1, STUDENT_LIMIT + 1)),
            variable=self.count,
            command=lambda _v: self.show_students(),
            theme=self.theme,
            outer_bg_token="bg_surface",
        )
        self.count_picker.pack(side="left")
        self._themed_controls.append(self.count_picker)

        controls = ttk.Frame(header, style="Surface.TFrame")
        controls.grid(row=0, column=1)
        self.run_button = PillButton(
            controls, text="▶  Chạy", variant="primary", theme=self.theme, outer_bg_token="bg_surface",
            command=self.start, min_width=108, padx=16, pady=7, state="disabled",
        )
        self.run_button.pack(side="left", padx=4)
        self._themed_buttons.append(self.run_button)

        self.pause_button = PillButton(
            controls, text="Ⅱ  Tạm dừng", variant="secondary", theme=self.theme, outer_bg_token="bg_surface",
            command=self.toggle_monitor, min_width=122, padx=14, pady=7, state="disabled",
        )
        self.pause_button.pack(side="left", padx=4)
        self._themed_buttons.append(self.pause_button)

        self.exit_button = PillButton(
            controls, text="✕  Thoát", variant="ghost", theme=self.theme, outer_bg_token="bg_surface",
            command=self.close, min_width=90, padx=12, pady=7,
        )
        self.exit_button.pack(side="left", padx=4)
        self._themed_buttons.append(self.exit_button)

        status_holder = ttk.Frame(header, style="Surface.TFrame")
        status_holder.grid(row=0, column=2, sticky="e")
        self.global_status_pill = StatusPill(
            status_holder, text="Sẵn sàng", tone="neutral", theme=self.theme, outer_bg_token="bg_surface"
        )
        self.global_status_pill.pack(side="right")
        self._themed_pills.append(self.global_status_pill)

        # Scrollable Student Board
        cards_area = ttk.Frame(panel)
        cards_area.pack(fill="both", expand=True, pady=(12, 6))
        viewport = self.cards_viewport = tk.Canvas(
            cards_area, highlightthickness=0, background=self.theme.bg_app, yscrollincrement=24
        )
        viewport.pack(side="left", fill="both", expand=True)
        page_scroll = ttk.Scrollbar(cards_area, orient="vertical", command=viewport.yview)
        page_scroll.pack(side="right", fill="y")
        viewport.configure(yscrollcommand=page_scroll.set)
        cards = ttk.Frame(viewport)
        self.cards_window = viewport.create_window(0, 0, window=cards, anchor="nw")
        viewport.bind("<Configure>", self.resize_student_board)
        cards.bind("<Configure>", lambda _event: viewport.configure(scrollregion=viewport.bbox("all")))
        self.bind("<MouseWheel>", self._on_mousewheel, add=True)
        for column in range(2):
            cards.columnconfigure(column, weight=1, uniform="students")

        self.students = []
        self.course_views: list[tuple[tk.StringVar, ttk.Treeview]] = []
        self.study_views: list[tuple[tk.StringVar, tk.StringVar, tk.IntVar]] = []
        self.activity_views: list[tuple[tk.StringVar, tk.StringVar, tk.StringVar]] = []
        self.card_badges: list[StatusPill] = []
        self.card_progress_bars: list[SmoothProgressBar] = []
        self.card_progress_pcts: list[tk.StringVar] = []
        self.card_timer_labels: list[ttk.Label] = []
        self.card_expand_buttons: list[PillButton] = []
        self.card_empty_labels: list[ttk.Label] = []
        self.card_tree_wraps: list[tk.Frame] = []
        self.card_index_badges: list[NumberBadge] = []

        for index in range(STUDENT_LIMIT):
            card = RoundedSurface(
                cards, theme=self.theme, radius=14, padding=(16, 13),
                bg_token="bg_surface", outer_bg_token="bg_app", shadow=True,
            )
            row, column = divmod(index, 2)
            card.grid(row=row, column=column, sticky="nsew", padx=8, pady=(0, 12))
            self._themed_surfaces.append(card)
            body = card.body
            body.columnconfigure((0, 1), weight=1, uniform="credentials")

            # Card Header
            card_header = ttk.Frame(body, style="Surface.TFrame")
            card_header.grid(row=0, columnspan=2, sticky="ew", pady=(0, 10))
            card_header.columnconfigure(0, weight=1)
            title_cluster = ttk.Frame(card_header, style="Surface.TFrame")
            title_cluster.grid(row=0, column=0, sticky="w")

            index_badge = NumberBadge(
                title_cluster, number=index + 1, theme=self.theme, outer_bg_token="bg_surface"
            )
            index_badge.pack(side="left", padx=(0, 8))
            self.card_index_badges.append(index_badge)

            ttk.Label(title_cluster, text=f"Học viên {index + 1}", style="CardTitle.TLabel").pack(side="left")
            card_badge = StatusPill(
                title_cluster, text="Sẵn sàng", tone="neutral", theme=self.theme, outer_bg_token="bg_surface"
            )
            card_badge.pack(side="left", padx=(10, 0))
            self.card_badges.append(card_badge)
            self._themed_pills.append(card_badge)

            student_tools = ttk.Frame(card_header, style="Surface.TFrame")
            student_tools.grid(row=0, column=1, sticky="e", padx=(8, 0))
            scan = PillButton(
                student_tools, text="Quét khóa học", variant="subtle", theme=self.theme,
                outer_bg_token="bg_surface", padx=10, pady=5, font_size=8, state="disabled",
                command=lambda index=index: self.request_scan(index),
            )
            scan.pack(side="left", padx=(0, 6))
            self.scan_buttons.append(scan)
            self._themed_buttons.append(scan)

            clear_btn = PillButton(
                student_tools, text="Xóa", variant="danger_ghost", theme=self.theme,
                outer_bg_token="bg_surface", padx=10, pady=5, font_size=8,
                command=lambda index=index: self.clear_student(index),
            )
            clear_btn.pack(side="left")
            self._themed_buttons.append(clear_btn)
            for widget in (card_header, title_cluster, student_tools):
                widget.bind("<Configure>", lambda _event, header=card_header, title=title_cluster, tools=student_tools:
                            self.layout_card_header(header, title, tools))

            # Credentials
            ttk.Label(body, text="Tài khoản EcoTek", style="Field.TLabel").grid(row=1, column=0, sticky="w")
            account = ModernEntry(body, is_password=False, theme=self.theme, outer_bg_token="bg_surface")
            account.grid(row=2, column=0, padx=(0, 7), pady=(4, 0), sticky="ew")
            self._themed_entries.append(account)

            ttk.Label(body, text="Mật khẩu", style="Field.TLabel").grid(row=1, column=1, padx=(7, 0), sticky="w")
            password = ModernEntry(body, is_password=True, theme=self.theme, outer_bg_token="bg_surface")
            password.grid(row=2, column=1, padx=(7, 0), pady=(4, 0), sticky="ew")
            self._themed_entries.append(password)

            status = tk.StringVar()
            status.trace_add("write", lambda *_args, idx=index: self._sync_student_badge(idx))
            status_label = ttk.Label(body, textvariable=status, style="SurfaceMuted.TLabel", wraplength=320)
            status_label.grid(row=3, columnspan=2, sticky="ew", pady=(6, 4))
            status_label.bind("<Configure>", lambda event: event.widget.configure(wraplength=max(120, event.width)))
            self.students.append((card, account, password, status))

            # Focal Activity & Countdown Pod
            activity_surface = RoundedSurface(
                body, theme=self.theme, radius=12, padding=(14, 10),
                bg_token="bg_activity", outer_bg_token="bg_surface", border_token=None, shadow=False,
            )
            activity_surface.grid(row=4, columnspan=2, sticky="ew", pady=(4, 0))
            self._themed_surfaces.append(activity_surface)
            activity = activity_surface.body
            activity.columnconfigure(0, weight=1)
            activity.columnconfigure(1, weight=0)

            course_name, lesson_name, remaining = (tk.StringVar(value="—") for _ in range(3))
            self.activity_views.append((course_name, lesson_name, remaining))
            for r_idx, label, variable in ((0, "KHÓA ĐANG HỌC", course_name), (2, "BÀI ĐANG HỌC", lesson_name)):
                ttk.Label(activity, text=label, style="ActivityKey.TLabel").grid(
                    row=r_idx, column=0, sticky="w", pady=(5 if r_idx else 0, 0)
                )
                value = ttk.Label(
                    activity,
                    textvariable=variable,
                    style="Activity.TLabel" if r_idx == 0 else "ActivitySub.TLabel",
                    wraplength=240,
                    justify="left",
                )
                value.grid(row=r_idx + 1, column=0, sticky="ew", padx=(0, 12))
                value.bind("<Configure>", lambda event: event.widget.configure(wraplength=max(120, event.width)))

            timer_surface = RoundedSurface(
                activity, theme=self.theme, radius=10, padding=(14, 8),
                bg_token="bg_timer", outer_bg_token="bg_activity", border_token=None, shadow=False,
                fixed_width=204,
            )
            timer_surface.grid(row=0, column=1, rowspan=4, sticky="ns")
            self._themed_surfaces.append(timer_surface)
            timer = timer_surface.body
            ttk.Label(timer, text="THỜI GIAN CÒN LẠI", style="TimerKey.TLabel").pack()
            timer_val = ttk.Label(timer, textvariable=remaining, style="Timer.TLabel", width=8, anchor="center")
            timer_val.pack(expand=True, pady=(2, 0))
            self.card_timer_labels.append(timer_val)

            # Daily Study Progress & Course Tree
            details = ttk.Frame(body, style="Surface.TFrame")
            details.grid(row=5, columnspan=2, sticky="ew", pady=(10, 0))

            totals = tk.StringVar(value="Tổng giờ EcoTek: 0 phút  ·  Bài đã xong: 0/0")
            today = tk.StringVar(value="Đã học hôm nay: 0 phút / 10 giờ")
            daily_pct = tk.StringVar(value="0%")
            daily_progress = tk.IntVar()
            self.study_views.append((totals, today, daily_progress))
            self.card_progress_pcts.append(daily_pct)

            ttk.Label(details, textvariable=totals, style="Surface.TLabel").pack(anchor="w")
            daily_row = ttk.Frame(details, style="Surface.TFrame")
            daily_row.pack(fill="x", pady=(8, 4))
            ttk.Label(daily_row, textvariable=today, style="Field.TLabel").pack(side="left")
            ttk.Label(daily_row, textvariable=daily_pct, style="Field.TLabel").pack(side="right")

            pbar = SmoothProgressBar(
                details, maximum=DEFAULT_DAILY_LIMIT_SECONDS, theme=self.theme, outer_bg_token="bg_surface", height=10
            )
            pbar.pack(fill="x", pady=(0, 12))
            self.card_progress_bars.append(pbar)
            self._themed_bars.append(pbar)

            tree_header = ttk.Frame(details, style="Surface.TFrame")
            tree_header.pack(fill="x", pady=(0, 4))
            tree_header.columnconfigure(0, weight=1)
            ttk.Label(tree_header, text="Thông tin khóa học", style="SectionTitle.TLabel").grid(row=0, column=0, sticky="w")
            summary = tk.StringVar(value="Chưa quét khóa học.")
            summary_label = ttk.Label(tree_header, textvariable=summary, style="SurfaceMuted.TLabel")
            summary_label.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(2, 0))
            summary_label.bind("<Configure>", lambda event: event.widget.configure(wraplength=event.width))

            expand_btn = PillButton(
                tree_header, text="Mở rộng", variant="ghost", theme=self.theme,
                outer_bg_token="bg_surface", padx=8, pady=3, font_size=8, bold=False,
                command=lambda idx=index: self.toggle_course_tree(idx),
            )
            expand_btn.grid(row=0, column=1, sticky="e", padx=(8, 0))
            self.card_expand_buttons.append(expand_btn)
            self._themed_buttons.append(expand_btn)

            empty_lbl = ttk.Label(
                details,
                text="Chưa có dữ liệu khóa học. Nhấn \"▶ Chạy\" để đăng nhập và quét tiến độ EcoTek.",
                style="SurfaceMuted.TLabel",
            )
            empty_lbl.pack(fill="x", pady=(0, 6))
            empty_lbl.bind("<Configure>", lambda event: event.widget.configure(wraplength=event.width))
            self.card_empty_labels.append(empty_lbl)

            tree_wrap = tk.Frame(details, background=self.theme.border_subtle, bd=0, padx=1, pady=1)
            tree_wrap.pack(fill="x")
            self.card_tree_wraps.append(tree_wrap)
            self._themed_frames.append((tree_wrap, "border_subtle"))

            table = ttk.Treeview(tree_wrap, columns=("progress",), show="tree headings", height=1)
            table.heading("#0", text="Khóa học / Bài học", anchor="w")
            table.heading("progress", text="Tiến độ", anchor="center")
            table.column("#0", width=220, minwidth=32, stretch=True)
            table.column("progress", width=max(92, round(self.winfo_fpixels("62p"))), stretch=False, anchor="center")
            table.tag_configure("alternate", background=self.theme.bg_surface_alt)
            table.tag_configure("course", font=(FONT, 9, "bold"))
            table.tag_configure("done", foreground=self.theme.success_fg)
            table.tag_configure("active", foreground=self.theme.accent_soft_fg)
            table.tag_configure("pending", foreground=self.theme.text_muted)
            table.pack(fill="x")
            for event_name in ("<<TreeviewOpen>>", "<<TreeviewClose>>"):
                table.bind(event_name, lambda event, idx=index: event.widget.after_idle(self._on_tree_toggled, idx))
            self.course_views.append((summary, table))

        # Footer Bar
        footer = ttk.Frame(panel, padding=(2, 4, 2, 2))
        footer.pack(fill="x")
        ttk.Label(footer, textvariable=self.save_status, style="Muted.TLabel").pack(side="left")
        self.ota_key_button = PillButton(
            footer, text="Nhập khóa OTA", variant="secondary", theme=self.theme, outer_bg_token="bg_app",
            command=self.configure_ota_key, padx=10, pady=4, font_size=8,
        )
        self._themed_buttons.append(self.ota_key_button)
        ttk.Label(footer, textvariable=self.update_status, style="Muted.TLabel").pack(side="right")

        self.toast = ToastBanner(self, theme=self.theme)

        self.protocol("WM_DELETE_WINDOW", self.close)
        self.restore_settings()
        self.show_students()
        self.after(100, self.refresh)
        self.after_idle(self.check_for_update)

    def _on_mousewheel(self, event: tk.Event) -> None:
        widget = event.widget
        if isinstance(widget, (tk.Text, ScrolledText)):
            return
        self._wheel_remainder += event.delta
        steps = int(self._wheel_remainder / 120)
        if steps:
            self._wheel_remainder -= steps * 120
            self.cards_viewport.yview_scroll(-steps, "units")

    def toggle_theme(self) -> None:
        self.theme = DARK_THEME if not self.theme.is_dark else LIGHT_THEME
        apply_style(self, self.theme)
        self.cards_viewport.configure(background=self.theme.bg_app)
        self.theme_button.configure(text="Giao diện sáng" if self.theme.is_dark else "Giao diện tối")
        for surface in self._themed_surfaces:
            surface.apply_theme(self.theme)
        for button in self._themed_buttons:
            button.apply_theme(self.theme)
        for entry in self._themed_entries:
            entry.apply_theme(self.theme)
        for pill in self._themed_pills:
            pill.apply_theme(self.theme)
        for bar in self._themed_bars:
            bar.apply_theme(self.theme)
        for ctrl in self._themed_controls:
            ctrl.apply_theme(self.theme)
        for frame, token in self._themed_frames:
            frame.configure(background=getattr(self.theme, token))
        for badge in self.card_index_badges:
            badge.apply_theme(self.theme)
        for _, table in self.course_views:
            table.tag_configure("alternate", background=self.theme.bg_surface_alt)
            table.tag_configure("done", foreground=self.theme.success_fg)
            table.tag_configure("active", foreground=self.theme.accent_soft_fg)
            table.tag_configure("pending", foreground=self.theme.text_muted)
        self.toast.apply_theme(self.theme)
        self.toast.show("Đã chuyển sang giao diện tối." if self.theme.is_dark else "Đã chuyển sang giao diện sáng.")

    def _sync_student_badge(self, index: int) -> None:
        message = self.students[index][3].get()
        is_active = index < int(self.count.get()) and self.worker is not None and index not in self.cleared_courses
        label, tone = _classify_student_status(message, is_running=self.running.is_set(), is_active=is_active)
        self.card_badges[index].set_status(label, tone)

    def _sync_global_status_pill(self, text: str) -> None:
        lower = text.lower()
        if "tạm dừng" in lower:
            tone = "paused"
        elif "đang theo dõi" in lower:
            tone = "running"
        else:
            tone = "neutral"
        self.global_status_pill.set_status(text, tone)

    def _on_tree_toggled(self, index: int) -> None:
        _, table = self.course_views[index]
        self.resize_course_table(table)
        children = table.get_children()
        any_open = any(table.item(item, "open") for item in children)
        self.card_expand_buttons[index].configure(text="Thu gọn" if any_open else "Mở rộng")

    def toggle_course_tree(self, index: int) -> None:
        _, table = self.course_views[index]
        children = table.get_children()
        if not children:
            return
        should_open = not any(table.item(item, "open") for item in children)
        for item in children:
            table.item(item, open=should_open)
        self.resize_course_table(table)
        self.card_expand_buttons[index].configure(text="Thu gọn" if should_open else "Mở rộng")

    def toggle_fullscreen(self) -> None:
        self.set_fullscreen(not self.attributes("-fullscreen"))

    def set_fullscreen(self, enabled: bool) -> None:
        self.attributes("-fullscreen", enabled)
        self.fullscreen_button.configure(text="Thoát toàn màn hình" if enabled else "Toàn màn hình")

    def configure_ota_key(self) -> None:
        key = simpledialog.askstring(
            "Cập nhật OTA", "Nhập khóa API của máy chủ cập nhật:", show="*", parent=self
        )
        if not key or not key.strip():
            return
        self.update_key = key.strip()
        try:
            save_ota_key(self.update_key_path, self.update_key)
        except OSError:
            messagebox.showwarning(
                "Cập nhật OTA", "Windows không lưu được khóa. App sẽ dùng khóa trong phiên này.", parent=self
            )
        self.check_for_update()

    def check_for_update(self) -> None:
        if self.stop.is_set():
            return
        self.ota_key_button.pack_forget()
        if not self.update_key:
            self.update_status.set("Cần khóa OTA để kiểm tra bản cập nhật.")
            self.ota_key_button.pack(side="right", padx=(8, 0))
            if self.worker is None:
                self.run_button.configure(state="normal")
            return
        self.update_status.set("Đang kiểm tra bản cập nhật…")
        self.run_button.configure(state="disabled")
        Thread(target=self.run_update_task, args=(self.update_key,), daemon=True).start()

    def run_update_task(self, api_key: str, release: UpdateRelease | None = None) -> None:
        try:
            if release is None:
                result = find_update(api_key)
            else:
                result = download_update(release, api_key, self.stop, self.update_results.put)
        except UpdateError as exc:
            result = exc
        self.update_results.put(result)

    def refresh_update(self) -> None:
        while True:
            try:
                result = self.update_results.get_nowait()
            except Empty:
                return
            if not isinstance(result, int):
                break
            self.downloaded_bytes.set(result)
        if self.stop.is_set():
            if isinstance(result, Path):
                cleanup_update(result)
            return
        was_downloading = self.update_dialog is not None
        if self.update_dialog is not None:
            self.update_dialog.destroy()
            self.update_dialog = None
        self.update_status.set("")
        if isinstance(result, UpdateError):
            if isinstance(result, UpdateAuthError):
                self.update_key = ""
                self.ota_key_button.pack(side="right", padx=(8, 0))
            if self.worker is None:
                self.run_button.configure(state="normal")
            if was_downloading:
                messagebox.showerror("Cập nhật OTA", str(result), parent=self)
            else:
                self.update_status.set(str(result))
        elif isinstance(result, UpdateRelease):
            if messagebox.askyesno(
                "Cập nhật OTA",
                f"Đang dùng bản {APP_VERSION}. Có bản {result.version} ({result.size / 1024**2:.1f} MB).\n\n"
                "Bạn có muốn cập nhật ngay?",
                parent=self,
            ):
                if self.worker is not None:
                    messagebox.showinfo(
                        "Cập nhật OTA", "Hãy hoàn tất phiên học rồi mở lại app để cập nhật.", parent=self
                    )
                else:
                    self.show_update_download(result)
                    Thread(target=self.run_update_task, args=(self.update_key, result), daemon=True).start()
                    return
            if self.worker is None:
                self.run_button.configure(state="normal")
        elif isinstance(result, Path):
            if not self.flush_study_days():
                self.run_button.configure(state="normal")
                self.update_status.set("Hãy lưu thời gian học trước khi cài bản cập nhật.")
                return
            try:
                launch_update(result)
            except OSError:
                self.run_button.configure(state="normal")
                messagebox.showerror("Cập nhật OTA", "Windows chưa chạy bộ cài. Bạn có thể mở lại app để thử lại.", parent=self)
            else:
                self.close()
        elif self.worker is None:
            self.run_button.configure(state="normal")

    def show_update_download(self, release: UpdateRelease) -> None:
        self.downloaded_bytes.set(0)
        dialog = self.update_dialog = tk.Toplevel(self)
        dialog.title(f"Cập nhật lên {release.version}")
        dialog.configure(background=self.theme.bg_surface)
        dialog.transient(self)
        dialog.protocol("WM_DELETE_WINDOW", lambda: None)
        content = ttk.Frame(dialog, style="Dialog.TFrame", padding=20)
        content.pack(fill="both", expand=True)
        description = tk.StringVar(value="Đang tải bộ cài…")

        def describe_progress(*_args: str) -> None:
            received = self.downloaded_bytes.get()
            if received == release.size:
                description.set("Đang xác minh bộ cài…")
            else:
                description.set(f"Đang tải {received / 1024**2:.1f} / {release.size / 1024**2:.1f} MB "
                                f"({received * 100 // release.size}%)")

        ttk.Label(content, textvariable=description, style="Dialog.TLabel").pack(anchor="w")
        ttk.Progressbar(content, length=380, maximum=release.size, variable=self.downloaded_bytes).pack(
            fill="x", pady=(10, 14)
        )
        details_panel = ttk.Frame(content, style="Dialog.TFrame")
        details = ScrolledText(
            details_panel, width=52, height=12, wrap="word", font=(FONT, 10),
            background=self.theme.entry_bg, foreground=self.theme.text_primary,
            relief="flat", borderwidth=0, padx=10, pady=8,
            highlightthickness=1, highlightbackground=self.theme.border_subtle,
        )
        details.insert("1.0", release.notes.strip() or "Bản này chưa có ghi chú phát hành.")
        details.configure(state="disabled")
        details.pack(fill="both", expand=True)

        def toggle_details() -> None:
            if details_panel.winfo_manager():
                details_panel.pack_forget()
                details_button.configure(text="Xem chi tiết phiên bản")
            else:
                details_panel.pack(fill="both", expand=True, pady=(10, 0))
                details_button.configure(text="Ẩn chi tiết phiên bản")

        details_button = ttk.Button(content, text="Xem chi tiết phiên bản", command=toggle_details)
        details_button.pack(anchor="w")
        subscription = self.downloaded_bytes.trace_add("write", describe_progress)
        dialog.bind("<Destroy>", lambda event: self.downloaded_bytes.trace_remove("write", subscription)
                    if event.widget is dialog else None)
        dialog.grab_set()

    def restore_settings(self) -> None:
        try:
            count, saved, catalogs, self.study_days = load_student_state(self.settings_path)
        except (OSError, ValueError):
            self.save_status.set("Không đọc được thông tin đã lưu trên Windows.")
            return
        self.count.set(str(count))
        for (_, account, password, _), (login, secret) in zip(self.students, saved):
            account.insert(0, login)
            password.insert(0, secret)
        for index, catalog in enumerate(catalogs):
            self.refresh_study_label(index)
            if catalog is not None:
                self.show_courses(index, CourseScan(course_summary(catalog), catalog))

    def save_settings(self) -> bool:
        saved = [(account.get().strip(), password.get()) for _, account, password, _ in self.students]
        try:
            _, previous, catalogs, _ = load_student_state(self.settings_path)
            changed = [index for index, (old, new) in enumerate(zip(previous, saved)) if old[0] != new[0]]
            for index in changed:
                catalogs[index] = None
            save_students(self.settings_path, int(self.count.get()), saved, catalogs, self.study_days)
        except (OSError, ValueError):
            self.save_status.set("Không lưu được thông tin trên Windows.")
            return False
        else:
            active = {account for account, _ in saved}
            self.study_days = {account: day for account, day in self.study_days.items() if account in active}
            self.study_dirty = False
            for index in changed:
                self.show_courses(index, CourseScan("Chưa quét khóa học."))
                self.refresh_study_label(index)
            self.save_status.set("Đã lưu thông tin trên máy này.")
            self.toast.show("Đã lưu thông tin học viên trên máy này.", tone="success")
            return True

    def show_students(self, _event=None) -> None:
        count = int(self.count.get())
        for index, (card, _, _, _) in enumerate(self.students):
            if index < count:
                card.grid(columnspan=2 if count == 1 else 1)
            else:
                card.grid_remove()
        self.resize_student_board()
        self.cards_viewport.yview_moveto(0)

    def resize_student_board(self, _event=None) -> None:
        viewport = self.cards_viewport
        available = viewport.winfo_width()
        width = min(available, 860 if self.count.get() == "1" else 1520)
        viewport.itemconfigure(self.cards_window, width=width)
        viewport.coords(self.cards_window, max(0, (available - width) // 2), 0)

    @staticmethod
    def layout_card_header(header: ttk.Frame, title: ttk.Frame, tools: ttk.Frame) -> None:
        fits = header.winfo_width() >= title.winfo_reqwidth() + tools.winfo_reqwidth() + 8
        row = 0 if fits else 1
        if tools.grid_info().get("row") == row:
            return
        if fits:
            tools.grid_configure(row=0, column=1, columnspan=1, padx=(8, 0), pady=0)
        else:
            tools.grid_configure(row=1, column=0, columnspan=2, padx=0, pady=(4, 0))

    def clear_student(self, index: int) -> None:
        _, account, password, _ = self.students[index]
        has_data = account.get().strip() or password.get() or self.course_views[index][1].get_children()
        if has_data and not messagebox.askyesno(
            "Xóa thông tin",
            f"Bạn có muốn xóa tài khoản, mật khẩu và toàn bộ tiến độ đã lưu của Học viên {index + 1}?",
            parent=self,
        ):
            return
        try:
            count, saved, catalogs, _ = load_student_state(self.settings_path)
            removed_account = saved[index][0]
            saved[index] = ("", "")
            catalogs[index] = None
            remaining_days = dict(self.study_days)
            if not any(acc == removed_account for acc, _ in saved):
                remaining_days.pop(removed_account, None)
            save_students(self.settings_path, count, saved, catalogs, remaining_days)
        except (OSError, ValueError):
            self.save_status.set("Không xóa được thông tin đã lưu trên Windows.")
            return
        account.clear()
        password.clear()
        self.study_days = remaining_days
        self.study_dirty = False
        self.refresh_study_label(index)
        self.cleared_courses.add(index)
        self.scan_requests[index].clear()
        self.scan_buttons[index].configure(text="Quét khóa học", state="disabled")
        self.show_activity(index, LessonActivity())
        self.show_courses(index, CourseScan("Chưa quét khóa học."))
        self.students[index][3].set("")
        msg = f"Đã xóa thông tin đã lưu của học viên {index + 1}."
        self.save_status.set(msg)
        self.toast.show(msg, tone="warning")

    def request_scan(self, index: int) -> None:
        button = self.scan_buttons[index]
        if self.worker is None or index in self.cleared_courses or button.instate(("disabled",)):
            return
        button.configure(text="Đang quét…", state="disabled")
        self.course_views[index][0].set("Đang quét khóa học…")
        self.scan_requests[index].set()

    def show_courses(self, index: int, result: CourseScan) -> None:
        summary, table = self.course_views[index]
        summary.set(result.message)
        catalog = result.catalog
        total = format_duration(catalog.completed_seconds if catalog else 0)
        done = catalog.completed_lessons if catalog else 0
        lessons = catalog.total_lessons if catalog else 0
        self.study_views[index][0].set(f"Tổng giờ EcoTek: {total}  ·  Bài đã xong: {done}/{lessons}")
        expanded = {table.item(item, "text") for item in table.get_children() if table.item(item, "open")}
        table.delete(*table.get_children())
        courses = result.catalog.courses if result.catalog else ()
        if courses:
            self.card_empty_labels[index].pack_forget()
            self.card_tree_wraps[index].pack(fill="x")
        else:
            self.card_tree_wraps[index].pack_forget()
            if not self.card_empty_labels[index].winfo_manager():
                self.card_empty_labels[index].pack(fill="x", pady=(0, 4))

        for course_index, course in enumerate(courses):
            percent = f"{course.progress_percent}%" if course.progress_percent is not None else "—"
            status_tag = (
                "done" if course.progress_percent == 100
                else ("active" if (course.progress_percent or 0) > 0 else "pending")
            )
            tags = ("course", status_tag, "alternate") if course_index % 2 else ("course", status_tag)
            group = table.insert("", "end", text=course.title, values=(percent,), tags=tags, open=course.title in expanded)
            for lesson_index, lesson in enumerate(course.lessons):
                percent = f"{lesson.progress_percent}%" if lesson.progress_percent is not None else "—"
                l_tag = (
                    "done" if lesson.progress_percent == 100
                    else ("active" if (lesson.progress_percent or 0) > 0 else "pending")
                )
                l_tags = (l_tag, "alternate") if lesson_index % 2 == 0 else (l_tag,)
                table.insert(group, "end", text=lesson.title, values=(percent,), tags=l_tags)
        self.resize_course_table(table)
        any_open = any(table.item(item, "open") for item in table.get_children())
        self.card_expand_buttons[index].configure(text="Thu gọn" if any_open else "Mở rộng")

    def show_activity(self, index: int, activity: LessonActivity) -> None:
        course, lesson, remaining = self.activity_views[index]
        course.set(activity.course or "—")
        lesson.set(activity.lesson or "—")
        timer = activity.remaining
        if timer:
            remaining.set(f"{timer.hours:02d}:{timer.minutes:02d}:{timer.seconds:02d}")
            total_s = timer.hours * 3600 + timer.minutes * 60 + timer.seconds
            self.card_timer_labels[index].configure(
                style="TimerUrgent.TLabel" if total_s <= 60 else "Timer.TLabel"
            )
        else:
            remaining.set("—")
            self.card_timer_labels[index].configure(style="Timer.TLabel")

    @staticmethod
    def resize_course_table(table: ttk.Treeview) -> None:
        courses = table.get_children()
        lessons = sum(len(table.get_children(course)) for course in courses if table.item(course, "open"))
        table.configure(height=max(1, len(courses) + lessons))

    def apply_course_scan(self, index: int, result: CourseScan) -> None:
        if index in self.cleared_courses:
            return
        if result.catalog is None:
            self.course_views[index][0].set(result.message)
            return
        if self.students[index][1].get().strip() != result.account:
            return
        try:
            count, saved, catalogs, _ = load_student_state(self.settings_path)
            if saved[index][0] != result.account:
                self.show_courses(index, result)
                self.save_status.set(f"Chưa lưu khóa học của học viên {index + 1}.")
                return
            previous = catalogs[index]
            if previous and result.failed_urls:
                by_url = {course.url: course for course in previous.courses}
                for course in result.catalog.courses:
                    if course.url in result.failed_urls and course.url in by_url:
                        old_course = by_url[course.url]
                        if course.progress_percent is None:
                            course.progress_percent = old_course.progress_percent
                        if not course.completed_seconds:
                            course.completed_seconds = old_course.completed_seconds
                        course.lessons = old_course.lessons
            catalogs[index] = result.catalog
            save_students(self.settings_path, count, saved, catalogs, self.study_days)
            self.study_dirty = False
        except (OSError, ValueError):
            self.save_status.set(f"Không lưu được khóa học của học viên {index + 1}.")
        if result.catalog.courses:
            result.message = course_summary(result.catalog)
        if result.failed_urls:
            result.message += f" · {len(result.failed_urls)} khóa chưa cập nhật được chi tiết"
        self.show_courses(index, result)

    def refresh_study_label(self, index: int) -> None:
        account = self.students[index][1].get().strip()
        record = self.study_days.get(account)
        seconds = record.seconds_on(self.display_day) if record else 0
        observed = f"{seconds} giây" if 0 < seconds < 60 else format_duration(seconds)
        _, today, progress = self.study_views[index]
        today.set(f"Đã học hôm nay: {observed} / {format_duration(DEFAULT_DAILY_LIMIT_SECONDS)}")
        progress.set(seconds)
        self.card_progress_bars[index].set(seconds)
        pct = min(100, int(seconds * 100 / DEFAULT_DAILY_LIMIT_SECONDS)) if DEFAULT_DAILY_LIMIT_SECONDS else 0
        self.card_progress_pcts[index].set(f"{pct}%")

    def apply_study_update(self, index: int, update: StudyUpdate) -> None:
        if index in self.cleared_courses or self.students[index][1].get().strip() != update.account:
            return
        previous = self.study_days.get(update.account)
        if previous and (previous.day, previous.seconds) >= (update.day.day, update.day.seconds):
            return
        self.study_days[update.account] = update.day
        self.study_dirty = True
        self.refresh_study_label(index)
        if update.day.seconds >= DEFAULT_DAILY_LIMIT_SECONDS:
            self.flush_study_days()

    def flush_study_days(self) -> bool:
        if not self.study_dirty:
            return True
        self.last_study_save = monotonic()
        try:
            count, saved, catalogs, _ = load_student_state(self.settings_path)
            save_students(self.settings_path, count, saved, catalogs, self.study_days)
        except (OSError, ValueError):
            self.save_status.set("Không lưu được thời gian học trên Windows.")
            logging.warning("Could not save the current study totals")
            return False
        self.study_dirty = False
        return True

    def toggle_monitor(self) -> None:
        if self.running.is_set():
            self.running.clear()
            self.pause_button.configure(text="▶  Tiếp tục")
            self.monitor_status.set("Đã tạm dừng theo dõi")
            self._sync_global_status_pill("Đã tạm dừng")
            self.toast.show("Đã tạm dừng theo dõi bộ đếm.", tone="warning")
        else:
            self.running.set()
            self.pause_button.configure(text="Ⅱ  Tạm dừng")
            self.monitor_status.set("Đang theo dõi")
            self._sync_global_status_pill("Đang theo dõi")
            self.toast.show("Đã tiếp tục theo dõi bộ đếm.", tone="success")
        for idx in range(int(self.count.get())):
            self._sync_student_badge(idx)

    def start(self) -> None:
        students = self.students[:int(self.count.get())]
        credentials = []
        missing_input = False
        for _, account, password, status in students:
            login, secret = account.get().strip(), password.get()
            credentials.append((login, secret))
            if not login or not secret:
                status.set("Nhập đủ tài khoản và mật khẩu.")
                missing_input = True
            else:
                status.set("")
        if missing_input:
            self.toast.show("Vui lòng nhập đầy đủ tài khoản và mật khẩu.", tone="danger")
            return

        self.refresh_display_day()
        if not self.save_settings():
            return
        self.count_picker.configure(state="disabled")
        self.run_button.configure(state="disabled")
        self.running.set()
        self.pause_button.configure(text="Ⅱ  Tạm dừng", state="normal")
        self.monitor_status.set("Đang theo dõi")
        self._sync_global_status_pill("Đang theo dõi")
        self.cleared_courses.clear()
        for request, button in zip(self.scan_requests, self.scan_buttons):
            request.clear()
            button.configure(text="Quét khóa học", state="disabled")
        self.worker = Thread(target=self.run_sessions, args=(credentials, dict(self.study_days)), daemon=True)
        for index, (_, account, password, status) in enumerate(students):
            account.set_disabled(True)
            password.set_disabled(True)
            self.show_activity(index, LessonActivity())
            self.course_views[index][0].set("Đang chờ đăng nhập…")
            status.set("Đang đăng nhập…")
        self.worker.start()

    def run_sessions(self, credentials: list[tuple[str, str]], study_days: dict[str, StudyDay]) -> None:
        count = len(credentials)
        prevent_sleep()
        try:
            asyncio.run(open_sessions(credentials, self.updates, self.stop, self.running, study_days, self.scan_requests))
        except Exception as exc:
            logging.error("Could not run student browser sessions (%s)", type(exc).__name__)
            for index in range(count):
                self.updates.put((index, "Không chạy được Chromium. Xem nhật ký ứng dụng."))
        finally:
            credentials.clear()
            restore_sleep()

    def process_session_updates(self) -> None:
        while True:
            try:
                index, status = self.updates.get_nowait()
            except Empty:
                break
            if index is None:
                if not self.stop.is_set() and self.running.is_set():
                    self.iconify()
                continue
            if isinstance(status, CourseScan):
                self.apply_course_scan(index, status)
            elif isinstance(status, StudyUpdate):
                self.apply_study_update(index, status)
            elif isinstance(status, LessonActivity):
                if index not in self.cleared_courses:
                    self.show_activity(index, status)
            elif isinstance(status, ScanAvailability):
                ready = status.ready and index not in self.cleared_courses
                self.scan_buttons[index].configure(text="Quét khóa học", state="normal" if ready else "disabled")
            elif index not in self.cleared_courses:
                self.students[index][3].set(status)

    def refresh_display_day(self) -> None:
        today = date.today()
        if self.display_day != today:
            self.display_day = today
            for index in range(STUDENT_LIMIT):
                self.refresh_study_label(index)

    def refresh(self) -> None:
        self.refresh_update()
        self.process_session_updates()
        self.refresh_display_day()
        if self.worker is not None and not self.worker.is_alive():
            # The worker can publish its last update after the first drain and before it exits.
            self.process_session_updates()
            self.worker = None
            self.count_picker.configure(state="readonly")
            self.run_button.configure(state="normal")
            self.running.clear()
            self.pause_button.configure(text="Ⅱ  Tạm dừng", state="disabled")
            self.monitor_status.set("Sẵn sàng")
            self._sync_global_status_pill("Sẵn sàng")
            for idx, (_, account, password, _) in enumerate(self.students):
                account.set_disabled(False)
                password.set_disabled(False)
                self._sync_student_badge(idx)
            for button in self.scan_buttons:
                button.configure(text="Quét khóa học", state="disabled")
            if not self.stop.is_set():
                self.flush_study_days()
        if self.stop.is_set() and self.worker is None:
            if self.flush_study_days():
                self.destroy()
                return
            self.stop.clear()
            self.run_button.configure(state="normal")
            self.save_status.set("Chưa lưu được thời gian học. Hãy bấm Thoát lần nữa để thử lưu lại.")
        elif monotonic() - self.last_study_save >= 15:
            self.flush_study_days()
        self.after(100, self.refresh)

    def close(self) -> None:
        if self.update_dialog is not None or self.stop.is_set():
            return
        self.stop.set()
        self.run_button.configure(state="disabled")
        self.pause_button.configure(state="disabled")
        self.save_status.set("Đang lưu thời gian học trước khi thoát…")


def run_student_login(installer_to_clean: Path | None = None) -> None:
    app = StudentLogin()
    if installer_to_clean is not None:
        def cleanup_after_start(attempt: int = 0) -> None:
            try:
                cleanup_update(installer_to_clean)
            except OSError:
                if attempt < 60:
                    app.after(1000, cleanup_after_start, attempt + 1)
                else:
                    logging.warning("Could not remove the OTA installer after restarting")

        app.after(1000, cleanup_after_start)
    app.mainloop()
