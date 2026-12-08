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

from app_style import BORDER, CANVAS, FIELD, FONT, INK, NAVY, apply_style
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


class StudentLogin(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(f"Auto Next Page — v{APP_VERSION}")
        self.iconbitmap(default=str(bundled_resource("assets", "AutoNextPage.ico")))
        self.geometry("1120x800")
        self.minsize(850, 620)
        self.state("zoomed")
        apply_style(self)
        self.bind("<Escape>", lambda _event: self.set_fullscreen(False))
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
        self.scan_buttons: list[ttk.Button] = []
        self.study_days: dict[str, StudyDay] = {}
        self.study_dirty = False
        self.last_study_save = monotonic()
        self.display_day = date.today()

        hero = ttk.Frame(self, style="Hero.TFrame", padding=(28, 18))
        hero.pack(fill="x")
        self.brand_icon = tk.PhotoImage(master=self, file=str(bundled_resource("assets", "AutoNextPage.png")))
        ttk.Label(hero, image=self.brand_icon, style="HeroSub.TLabel").grid(row=0, column=0, rowspan=2, padx=(0, 12))
        ttk.Label(hero, text="Auto Next Page", style="HeroTitle.TLabel").grid(row=0, column=1, sticky="sw")
        ttk.Label(hero, text="Quản lý phiên học EcoTek", style="HeroSub.TLabel").grid(row=1, column=1, sticky="nw")
        hero.columnconfigure(2, weight=1)
        tools = ttk.Frame(hero, style="Hero.TFrame")
        tools.grid(row=0, column=3, rowspan=2, sticky="e")
        ttk.Button(tools, text="Lưu thông tin", style="Hero.TButton", command=self.save_settings).pack(
            side="left", padx=(0, 8)
        )
        self.fullscreen_button = ttk.Button(
            tools, text="Toàn màn hình", style="Hero.TButton", command=self.toggle_fullscreen
        )
        self.fullscreen_button.pack(side="left")

        panel = ttk.Frame(self, padding=(22, 16, 22, 8))
        panel.pack(fill="both", expand=True)
        header = ttk.Frame(panel, style="Toolbar.TFrame", padding=(16, 9))
        header.pack(fill="x")
        header.columnconfigure(0, weight=1, uniform="header_sides")
        header.columnconfigure(2, weight=1, uniform="header_sides")
        selection = ttk.Frame(header, style="Surface.TFrame")
        selection.grid(row=0, column=0, sticky="w")
        ttk.Label(selection, text="Số học viên", style="Field.TLabel").pack(side="left")
        self.count_picker = ttk.Combobox(
            selection, textvariable=self.count, values=tuple(range(1, STUDENT_LIMIT + 1)), width=5, state="readonly"
        )
        self.count_picker.pack(side="left", padx=10)
        self.count_picker.bind("<<ComboboxSelected>>", self.show_students)
        controls = ttk.Frame(header, style="Surface.TFrame")
        controls.grid(row=0, column=1)
        self.run_button = ttk.Button(
            controls, text="▶  Chạy", style="Primary.TButton", command=self.start, width=10, state="disabled"
        )
        self.run_button.pack(side="left", padx=3)
        self.pause_button = ttk.Button(controls, text="Ⅱ  Tạm dừng", command=self.toggle_monitor, width=12, state="disabled")
        self.pause_button.pack(side="left", padx=3)
        ttk.Button(controls, text="✕  Thoát", command=self.close, width=9).pack(side="left", padx=3)
        ttk.Label(header, textvariable=self.monitor_status, style="Status.TLabel").grid(row=0, column=2, sticky="e")

        cards_area = ttk.Frame(panel)
        cards_area.pack(fill="both", expand=True, pady=(14, 6))
        viewport = self.cards_viewport = tk.Canvas(cards_area, highlightthickness=0, background=CANVAS, yscrollincrement=30)
        viewport.pack(side="left", fill="both", expand=True)
        page_scroll = ttk.Scrollbar(cards_area, orient="vertical", command=viewport.yview)
        page_scroll.pack(side="right", fill="y")
        viewport.configure(yscrollcommand=page_scroll.set)
        cards = ttk.Frame(viewport)
        self.cards_window = viewport.create_window(0, 0, window=cards, anchor="nw")
        viewport.bind("<Configure>", self.resize_student_board)
        cards.bind("<Configure>", lambda _event: viewport.configure(scrollregion=viewport.bbox("all")))
        self.bind("<MouseWheel>", lambda event: viewport.yview_scroll(-int(event.delta / 120), "units"), add=True)
        for column in range(2):
            cards.columnconfigure(column, weight=1, uniform="students")

        self.students = []
        self.course_views: list[tuple[tk.StringVar, ttk.Treeview]] = []
        self.study_views: list[tuple[tk.StringVar, tk.StringVar, tk.IntVar]] = []
        self.activity_views: list[tuple[tk.StringVar, tk.StringVar, tk.StringVar]] = []
        for index in range(STUDENT_LIMIT):
            card = ttk.Frame(cards, style="Card.TFrame", padding=15)
            row, column = divmod(index, 2)
            card.grid(row=row, column=column, sticky="nsew", padx=7, pady=(0, 14))
            card.columnconfigure((0, 1), weight=1, uniform="credentials")
            card_header = ttk.Frame(card, style="Surface.TFrame")
            card_header.grid(row=0, columnspan=2, sticky="ew", pady=(0, 12))
            ttk.Label(card_header, text=f"Học viên {index + 1}", style="CardTitle.TLabel").pack(side="left")
            student_tools = ttk.Frame(card_header, style="Surface.TFrame")
            student_tools.pack(side="right")
            scan = ttk.Button(student_tools, text="Quét khóa học", style="Small.TButton", state="disabled",
                              command=lambda index=index: self.request_scan(index))
            scan.pack(side="left", padx=(0, 6))
            self.scan_buttons.append(scan)
            ttk.Button(student_tools, text="Xóa thông tin", style="Danger.TButton",
                       command=lambda index=index: self.clear_student(index)).pack(side="left")
            ttk.Label(card, text="Tài khoản", style="Field.TLabel").grid(row=1, column=0, sticky="w")
            account = ttk.Entry(card, width=12)
            account.grid(row=2, column=0, padx=(0, 7), pady=(4, 0), sticky="ew")
            ttk.Label(card, text="Mật khẩu", style="Field.TLabel").grid(row=1, column=1, padx=(7, 0), sticky="w")
            password = ttk.Entry(card, width=12, show="•")
            password.grid(row=2, column=1, padx=(7, 0), pady=(4, 0), sticky="ew")
            status = tk.StringVar()
            status_label = ttk.Label(card, textvariable=status, style="Field.TLabel", wraplength=320)
            status_label.grid(row=3, columnspan=2, sticky="ew", pady=(5, 2))
            status_label.bind("<Configure>", lambda event: event.widget.configure(wraplength=event.width))
            self.students.append((card, account, password, status))

            activity = ttk.Frame(card, style="Activity.TFrame", padding=(12, 10))
            activity.grid(row=4, columnspan=2, sticky="ew", pady=(5, 0))
            activity.columnconfigure(0, weight=1)
            course_name, lesson_name, remaining = (tk.StringVar(value="—") for _ in range(3))
            self.activity_views.append((course_name, lesson_name, remaining))
            for row, label, variable in ((0, "Khóa đang học", course_name), (2, "Bài đang học", lesson_name)):
                ttk.Label(activity, text=label, style="ActivityKey.TLabel").grid(
                    row=row, column=0, sticky="w", pady=(4 if row else 0, 0)
                )
                value = ttk.Label(activity, textvariable=variable, style="Activity.TLabel", wraplength=200, justify="left")
                value.grid(row=row + 1, column=0, sticky="ew", padx=(0, 8))
                value.bind("<Configure>", lambda event: event.widget.configure(wraplength=event.width))
            timer = ttk.Frame(activity, style="Hero.TFrame", padding=(12, 8))
            timer.grid(row=0, column=1, rowspan=4, sticky="ns")
            ttk.Label(timer, text="Thời gian còn lại", style="TimerKey.TLabel").pack()
            ttk.Label(timer, textvariable=remaining, style="Timer.TLabel", width=8, anchor="center").pack(expand=True)

            details = ttk.Frame(card, style="Surface.TFrame")
            details.grid(row=5, columnspan=2, sticky="ew", pady=(12, 0))
            ttk.Label(details, text="Thông tin khóa học", style="SectionTitle.TLabel").pack(anchor="w")
            summary = tk.StringVar(value="Chưa quét khóa học.")
            ttk.Label(details, textvariable=summary, style="Field.TLabel").pack(anchor="w", pady=(3, 2))
            totals = tk.StringVar(value="Tổng giờ đã học: 0 phút  ·  Bài đã xong: 0/0")
            today = tk.StringVar(value="Đã học hôm nay: 0 phút / 10 giờ")
            daily_progress = tk.IntVar()
            ttk.Label(details, textvariable=totals, style="Surface.TLabel").pack(anchor="w")
            ttk.Label(details, textvariable=today, style="Field.TLabel").pack(anchor="w", pady=(6, 3))
            ttk.Progressbar(details, variable=daily_progress, maximum=DEFAULT_DAILY_LIMIT_SECONDS).pack(
                fill="x", pady=(0, 8)
            )
            self.study_views.append((totals, today, daily_progress))
            table = ttk.Treeview(details, columns=("progress",), show="tree headings", height=1)
            table.heading("#0", text="Khóa học / Bài học", anchor="w")
            table.heading("progress", text="Tiến độ")
            table.column("#0", width=220, minwidth=32, stretch=True)
            table.column("progress", width=max(94, round(self.winfo_fpixels("64p"))), stretch=False, anchor="center")
            table.tag_configure("alternate", background=FIELD)
            table.tag_configure("course", font=(FONT, 10, "bold"))
            table.pack(fill="x")
            for event_name in ("<<TreeviewOpen>>", "<<TreeviewClose>>"):
                table.bind(event_name, lambda event: event.widget.after_idle(self.resize_course_table, event.widget))
            self.course_views.append((summary, table))

        footer = ttk.Frame(panel)
        footer.pack(fill="x")
        ttk.Label(footer, textvariable=self.save_status, style="Muted.TLabel").pack(side="left")
        self.ota_key_button = ttk.Button(footer, text="Nhập khóa OTA", style="Small.TButton", command=self.configure_ota_key)
        ttk.Label(footer, textvariable=self.update_status, style="Muted.TLabel").pack(side="right")
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.restore_settings()
        self.show_students()
        self.after(100, self.refresh)
        self.after_idle(self.check_for_update)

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
            self.flush_study_days()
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
        dialog.transient(self)
        dialog.protocol("WM_DELETE_WINDOW", lambda: None)
        content = ttk.Frame(dialog, padding=18)
        content.pack(fill="both", expand=True)
        description = tk.StringVar(value="Đang tải bộ cài…")

        def describe_progress(*_args: str) -> None:
            received = self.downloaded_bytes.get()
            if received == release.size:
                description.set("Đang xác minh bộ cài…")
            else:
                description.set(f"Đang tải {received / 1024**2:.1f} / {release.size / 1024**2:.1f} MB "
                                f"({received * 100 // release.size}%)")

        ttk.Label(content, textvariable=description).pack(anchor="w")
        ttk.Progressbar(content, length=380, maximum=release.size, variable=self.downloaded_bytes).pack(
            fill="x", pady=(8, 12)
        )
        details_panel = ttk.Frame(content)
        details = ScrolledText(details_panel, width=52, height=12, wrap="word", font=(FONT, 10),
                               background=FIELD, foreground=INK, relief="flat", borderwidth=0, padx=9, pady=8,
                               highlightthickness=1, highlightbackground=BORDER)
        details.insert("1.0", release.notes.strip() or "Bản này chưa có ghi chú phát hành.")
        details.configure(state="disabled")
        details.pack(fill="both", expand=True)

        def toggle_details() -> None:
            if details_panel.winfo_manager():
                details_panel.pack_forget()
                details_button.configure(text="Xem chi tiết phiên bản")
            else:
                details_panel.pack(fill="both", expand=True, pady=(8, 0))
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

    def save_settings(self) -> None:
        saved = [(account.get().strip(), password.get()) for _, account, password, _ in self.students]
        try:
            _, previous, catalogs, _ = load_student_state(self.settings_path)
            changed = [index for index, (old, new) in enumerate(zip(previous, saved)) if old[0] != new[0]]
            for index in changed:
                catalogs[index] = None
            save_students(self.settings_path, int(self.count.get()), saved, catalogs, self.study_days)
        except (OSError, ValueError):
            self.save_status.set("Không lưu được thông tin trên Windows.")
        else:
            active = {account for account, _ in saved}
            self.study_days = {account: day for account, day in self.study_days.items() if account in active}
            self.study_dirty = False
            for index in changed:
                self.show_courses(index, CourseScan("Chưa quét khóa học."))
                self.refresh_study_label(index)
            self.save_status.set("Đã lưu thông tin trên máy này.")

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
        width = min(available, 820 if self.count.get() == "1" else 1480)
        viewport.itemconfigure(self.cards_window, width=width)
        viewport.coords(self.cards_window, (available - width) // 2, 0)

    def clear_student(self, index: int) -> None:
        try:
            count, saved, catalogs, _ = load_student_state(self.settings_path)
            removed_account = saved[index][0]
            saved[index] = ("", "")
            catalogs[index] = None
            remaining_days = dict(self.study_days)
            if not any(account == removed_account for account, _ in saved):
                remaining_days.pop(removed_account, None)
            save_students(self.settings_path, count, saved, catalogs, remaining_days)
        except (OSError, ValueError):
            self.save_status.set("Không xóa được thông tin đã lưu trên Windows.")
            return
        _, account, password, _ = self.students[index]
        account.delete(0, tk.END)
        password.delete(0, tk.END)
        self.study_days = remaining_days
        self.study_dirty = False
        self.refresh_study_label(index)
        self.cleared_courses.add(index)
        self.scan_requests[index].clear()
        self.scan_buttons[index].configure(text="Quét khóa học", state="disabled")
        self.show_activity(index, LessonActivity())
        self.show_courses(index, CourseScan("Chưa quét khóa học."))
        self.save_status.set(f"Đã xóa thông tin đã lưu của học viên {index + 1}.")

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
        self.study_views[index][0].set(f"Tổng giờ đã học: {total}  ·  Bài đã xong: {done}/{lessons}")
        expanded = {table.item(item, "text") for item in table.get_children() if table.item(item, "open")}
        table.delete(*table.get_children())
        for course_index, course in enumerate(result.catalog.courses if result.catalog else ()):
            percent = f"{course.progress_percent}%" if course.progress_percent is not None else "—"
            tags = ("course", "alternate") if course_index % 2 else ("course",)
            group = table.insert("", "end", text=course.title, values=(percent,), tags=tags, open=course.title in expanded)
            for lesson_index, lesson in enumerate(course.lessons):
                percent = f"{lesson.progress_percent}%" if lesson.progress_percent is not None else "—"
                table.insert(group, "end", text=lesson.title, values=(percent,),
                             tags=("alternate",) if lesson_index % 2 == 0 else ())
        self.resize_course_table(table)

    def show_activity(self, index: int, activity: LessonActivity) -> None:
        course, lesson, remaining = self.activity_views[index]
        course.set(activity.course or "—")
        lesson.set(activity.lesson or "—")
        timer = activity.remaining
        remaining.set(f"{timer.hours:02d}:{timer.minutes:02d}:{timer.seconds:02d}" if timer else "—")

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
        observed = format_duration(seconds)
        _, today, progress = self.study_views[index]
        today.set(f"Đã học hôm nay: {observed} / {format_duration(DEFAULT_DAILY_LIMIT_SECONDS)}")
        progress.set(seconds)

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

    def flush_study_days(self) -> None:
        if not self.study_dirty:
            return
        self.last_study_save = monotonic()
        try:
            count, saved, catalogs, _ = load_student_state(self.settings_path)
            save_students(self.settings_path, count, saved, catalogs, self.study_days)
        except (OSError, ValueError):
            self.save_status.set("Không lưu được thời gian học trên Windows.")
        else:
            self.study_dirty = False

    def toggle_monitor(self) -> None:
        if self.running.is_set():
            self.running.clear()
            self.pause_button.configure(text="▶  Tiếp tục")
            self.monitor_status.set("Đã tạm dừng theo dõi")
        else:
            self.running.set()
            self.pause_button.configure(text="Ⅱ  Tạm dừng")
            self.monitor_status.set("Đang theo dõi")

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
            return

        self.save_settings()
        self.count_picker.configure(state="disabled")
        self.run_button.configure(state="disabled")
        self.running.set()
        self.pause_button.configure(text="Ⅱ  Tạm dừng", state="normal")
        self.monitor_status.set("Đang theo dõi")
        self.cleared_courses.clear()
        for request, button in zip(self.scan_requests, self.scan_buttons):
            request.clear()
            button.configure(text="Quét khóa học", state="disabled")
        for index, (_, _, _, status) in enumerate(students):
            self.show_activity(index, LessonActivity())
            self.course_views[index][0].set("Đang chờ đăng nhập…")
            status.set("Đang đăng nhập…")
        self.worker = Thread(target=self.run_sessions, args=(credentials, dict(self.study_days)), daemon=True)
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

    def refresh(self) -> None:
        self.refresh_update()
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
            else:
                self.students[index][3].set(status)

        today = date.today()
        if self.display_day != today:
            self.display_day = today
            for index in range(STUDENT_LIMIT):
                self.refresh_study_label(index)
        if monotonic() - self.last_study_save >= 15:
            self.flush_study_days()
        if self.worker is not None and not self.worker.is_alive():
            self.flush_study_days()
            self.worker = None
            self.count_picker.configure(state="readonly")
            self.run_button.configure(state="normal")
            self.running.clear()
            self.pause_button.configure(text="Ⅱ  Tạm dừng", state="disabled")
            self.monitor_status.set("Sẵn sàng")
            for button in self.scan_buttons:
                button.configure(text="Quét khóa học", state="disabled")
        if self.stop.is_set() and self.worker is None:
            self.flush_study_days()
            self.destroy()
        else:
            self.after(100, self.refresh)

    def close(self) -> None:
        if self.update_dialog is not None:
            return
        self.stop.set()
        self.withdraw()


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
