from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from datetime import date
from enum import Enum, auto
from threading import Event
from time import monotonic
from typing import AsyncIterator, Awaitable, Callable
from urllib.parse import urlsplit

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Frame, Locator, Page, Request, Response

from browser_timer import (
    COUNTDOWN_DOM_DATA_SCRIPT,
    BrowserAutomationError,
    countdown_after_elapsed,
    next_button_locators,
    parse_timer_from_countdown_text,
    parse_timer_from_network_payload,
    parse_timer_from_visible_text,
    timer_from_epoch_end_time,
)
from course_catalog import DEFAULT_DAILY_LIMIT_SECONDS, PROGRESS_READER_SCRIPT, CourseCatalog, LessonInfo, countdown_study_delta
from student_settings import StudyDay
from timer_value import TimerValue


NEXT_BUTTON_TEXT = re.compile(r"^\s*(?:Trang\s+sau|Next(?:\s+page)?)\s*[›»→❯]?\s*$", re.IGNORECASE)
COUNTDOWN_VALUE = r"(?:\d{1,3}|NaN)"
LABELED_COUNTDOWN = re.compile(
    rf"(?<!\w){COUNTDOWN_VALUE}\s*giờ\s*{COUNTDOWN_VALUE}\s*phút\s*{COUNTDOWN_VALUE}\s*giây"
    rf"|giờ\s*{COUNTDOWN_VALUE}\s*phút\s*{COUNTDOWN_VALUE}\s*giây\s*{COUNTDOWN_VALUE}(?!\w)",
    re.IGNORECASE,
)
UNLABELED_COUNTDOWN = re.compile(rf"{COUNTDOWN_VALUE}(?:\s+{COUNTDOWN_VALUE}){{2}}", re.IGNORECASE)

COUNTDOWN_DOM_SCRIPT = r"""
  const selector = '.ect_countdown, [data-snippet="ect_countdown"]';
  const visible = node => !node.closest('[hidden], .d-none') &&
    node.checkVisibility?.({checkVisibilityCSS: true}) !== false;
  const text = root => {
    const values = [];
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const parent = node.parentElement;
      if (parent && !parent.closest('script, style, svg title, svg desc') && visible(parent)) {
        values.push(node.textContent.trim());
      }
    }
    return [root.innerText || '', values.filter(Boolean).join(' ')];
  };
  const widgets = [...document.querySelectorAll(selector)].filter(visible);
  const heading = [...document.querySelectorAll('h1, h2, h3, h4, h5, h6, p, strong, b, span, div')].find(node =>
    node.textContent.replace(/\s+/g, ' ').trim().toLowerCase().replace(/[:.!]$/, '').trim() ===
      'thời gian để hoàn thành tiết học' && visible(node)
  );
  const section = [];
  for (let parent = heading?.parentElement, depth = 0;
       parent && parent !== document.body && depth < 4; parent = parent.parentElement, depth++) {
    section.push(parent);
  }
"""

COUNTDOWN_TEXT_SCRIPT = r"""
() => {
""" + COUNTDOWN_DOM_SCRIPT + r"""
  const anchored = widgets.filter(widget => section.some(container => container.contains(widget)));
  return {
    scoped: (anchored.length ? anchored : widgets).flatMap(text),
    nearby: section.flatMap(text)
  };
}
"""

CENTER_COUNTDOWN_SCRIPT = r"""
() => {
""" + COUNTDOWN_DOM_SCRIPT + r"""
  const hasLabels = node => {
    const content = text(node).join(' ').toLowerCase();
    return content.includes('giờ') && content.includes('phút') && content.includes('giây');
  };
  const anchored = widgets.filter(widget => section.some(container => container.contains(widget)));
  let group = null;
  for (const container of section) {
    const label = [...container.querySelectorAll('text, span, small, div')].find(
      node => node.textContent.trim().toLowerCase() === 'giây' && visible(node)
    );
    for (let parent = label?.parentElement; parent && container.contains(parent); parent = parent.parentElement) {
      if (hasLabels(parent)) {
        group = parent;
        break;
      }
    }
    if (group) break;
  }
  const target = anchored.find(hasLabels) ?? group ?? widgets.find(hasLabels) ?? widgets[0];
  if (!target) return false;
  target.scrollIntoView({block: 'center', inline: 'nearest', behavior: 'instant'});
  return true;
}
"""

LESSON_PROGRESS_SCRIPT = r"""
expectedPath => {
""" + PROGRESS_READER_SCRIPT + r"""
  const normalize = path => path.replace(/\/$/, '');
  const id = path => normalize(path).match(/(?:\/|-)(\d+)$/)?.[1];
  const matches = path => normalize(path) === expectedPath ||
    (id(path) !== undefined && id(path) === id(expectedPath));
  if (normalize(location.pathname) !== expectedPath) return null;
  const activeRows = [...document.querySelectorAll(
    '.o_wslides_fs_sidebar_list_item:not([data-is-quiz="1"])[data-slug], ' +
    '.o_wslides_fs_sidebar_list_item.active:not([data-is-quiz="1"]), ' +
    '.o_wslides_lesson_aside_list_link.active, [data-current-lesson="true"], ' +
    '.o_wslides_slides_list_slide, .o_wslides_lesson_card'
  )].filter(row => {
    const link = row.querySelector('a[href*="/slides/slide/"]');
    const slug = row.getAttribute('data-slug');
    if (slug) return matches('/slides/slide/' + encodeURIComponent(slug));
    if (link) return new URL(link.href).origin === location.origin && matches(new URL(link.href).pathname);
    return row.matches('.active, [data-current-lesson="true"]');
  });
  for (const read of [readVisiblePercent, readProgress, readStatus]) {
    for (const row of activeRows) {
      const progress = read(row);
      if (progress !== null) return progress;
    }
  }
  const content = document.querySelector('.o_wslides_lesson_content');
  for (const node of content?.querySelectorAll('[data-lesson-progress], [data-lesson-completed]') ?? []) {
    const progress = readVisiblePercent(node) ?? readProgress(node);
    if (progress !== null) return progress;
    if (['1', 'true'].includes((node.getAttribute('data-lesson-completed') ?? '').toLowerCase()) &&
        isAvailable(node)) return 100;
  }
  return null;
}
"""


LESSON_TITLES_SCRIPT = r"""
() => {
  const firstText = (selectors, courseLink = false) => {
    for (const selector of selectors) {
      for (const node of document.querySelectorAll(selector)) {
        if (courseLink && (!/^\/slides\/[^/]+\/?$/.test(new URL(node.href).pathname) ||
            new URL(node.href).pathname.replace(/\/$/, '') === '/slides/all')) continue;
        const text = node.innerText?.replace(/\s+/g, ' ').trim();
        if (text) return text;
      }
    }
    return '';
  };
  return {
    course: firstText([
      '.o_wslides_fs_sidebar_header a[href^="/slides/"]',
      '.o_wslides_lesson_content .breadcrumb a[href^="/slides/"]',
      '.breadcrumb a[href^="/slides/"]:not([href^="/slides/slide/"]):not([href^="/slides/all"])'
    ], true),
    lesson: firstText([
      '.o_wslides_fs_sidebar_list_item.active .o_wslides_fs_slide_name',
      '.o_wslides_lesson_content h1', 'main h1', 'h1'
    ]) || document.title.replace(/\s*[|–-]\s*EcoTek\s*$/i, '').trim()
  };
}
"""


@dataclass(frozen=True)
class LessonActivity:
    course: str = ""
    lesson: str = ""
    remaining: TimerValue | None = None


def lesson_path(url: str, site: str) -> str:
    target, origin = urlsplit(url), urlsplit(site)
    path = target.path.rstrip("/")
    if (target.scheme, target.netloc) == (origin.scheme, origin.netloc) and re.fullmatch(r"/slides/slide/[^/]+", path):
        return path
    return ""


def lesson_key(url: str, site: str) -> str:
    path = lesson_path(url, site)
    match = re.search(r"(?:/|-)(\d+)$", path)
    return match.group(1) if match else path


class LessonNetworkCountdown:
    """Observe countdown requests made by the current student page."""

    def __init__(self, page: Page, site: str, running: Event) -> None:
        self.page = page
        self.site = site
        self.running = running
        self.origin = urlsplit(site)
        self.pending: dict[Request, tuple[str, float]] = {}
        self.generation = 0
        self.observed: tuple[TimerValue, float, float] | None = None
        page.on("request", self.on_request)
        page.on("requestfailed", self.on_request_failed)
        page.on("response", self.on_response)
        page.on("framenavigated", self.on_navigation)

    def close(self) -> None:
        self.page.remove_listener("request", self.on_request)
        self.page.remove_listener("requestfailed", self.on_request_failed)
        self.page.remove_listener("response", self.on_response)
        self.page.remove_listener("framenavigated", self.on_navigation)
        self.generation += 1
        self.pending.clear()

    def on_navigation(self, frame: Frame) -> None:
        if frame == self.page.main_frame:
            self.generation += 1
            self.pending.clear()
            self.observed = None

    def on_request(self, request: Request) -> None:
        if not self.running.is_set() or request.resource_type not in {"xhr", "fetch"}:
            return
        url = urlsplit(request.url)
        if (url.scheme, url.netloc) != (self.origin.scheme, self.origin.netloc) or "countdown" not in request.url.lower():
            return
        path = lesson_path(self.page.url, self.site)
        if path:
            self.pending[request] = path, monotonic()

    def on_request_failed(self, request: Request) -> None:
        self.pending.pop(request, None)

    async def on_response(self, response: Response) -> None:
        pending = self.pending.pop(response.request, None)
        if pending is None or not response.ok or "json" not in response.headers.get("content-type", "").lower():
            return
        path, requested_at = pending
        generation = self.generation
        captured_at = monotonic()
        try:
            value = parse_timer_from_network_payload(await response.json())
        except (PlaywrightError, BrowserAutomationError, ValueError):
            return
        if generation == self.generation and path == lesson_path(self.page.url, self.site) and self.running.is_set():
            if self.observed is None or requested_at >= self.observed[2]:
                self.observed = value, captured_at, requested_at

    def read(self) -> TimerValue | None:
        if self.observed is None:
            return None
        value, captured_at, _ = self.observed
        return countdown_after_elapsed(value, monotonic() - captured_at)


def parse_countdown(scoped: list[str], nearby: list[str]) -> tuple[TimerValue | None, bool]:
    labeled = [match.group() for text in scoped for match in LABELED_COUNTDOWN.finditer(text)]
    numeric = [text.strip() for text in scoped if UNLABELED_COUNTDOWN.fullmatch(text.strip())]
    if not labeled and not numeric:
        labeled = [match.group() for text in nearby for match in LABELED_COUNTDOWN.finditer(text)]
    readings = []
    invalid = False
    for candidates, parse in ((labeled, parse_timer_from_visible_text), (numeric, parse_timer_from_countdown_text)):
        for text in candidates:
            if "nan" in text.lower():
                invalid = True
                continue
            try:
                readings.append(parse(text))
            except BrowserAutomationError:
                continue
    # Multiple countdown widgets can exist during a render. A positive reading takes precedence over a zero.
    timer = max(readings, key=lambda value: (value.hours, value.minutes, value.seconds), default=None)
    return timer, invalid


async def visible_site_frames(page: Page, site: str) -> AsyncIterator[Frame]:
    origin = urlsplit(site)
    for frame in page.frames:
        url = urlsplit(frame.url)
        if (url.scheme, url.netloc) != (origin.scheme, origin.netloc):
            continue
        if frame != page.main_frame:
            try:
                if not await (await frame.frame_element()).is_visible():
                    continue
            except PlaywrightError:
                continue
        yield frame


async def center_countdown(page: Page, site: str) -> bool:
    async for frame in visible_site_frames(page, site):
        try:
            if await frame.evaluate(CENTER_COUNTDOWN_SCRIPT):
                return True
        except PlaywrightError:
            continue
    return False


async def read_countdown(page: Page, site: str) -> tuple[TimerValue | None, bool, bool]:
    readings = []
    invalid = False
    async for frame in visible_site_frames(page, site):
        has_deadline = False
        try:
            text = await frame.evaluate(COUNTDOWN_TEXT_SCRIPT)
            timer, invalid_read = parse_countdown(text["scoped"], text["nearby"])
            if timer is None or timer.is_zero:
                candidate = await frame.evaluate(COUNTDOWN_DOM_DATA_SCRIPT, True)
                raw = candidate.get("raw") if candidate else None
                if raw is not None and float(raw) >= 1_000_000_000:
                    timer = timer_from_epoch_end_time(float(raw))
                    has_deadline = True
        except (BrowserAutomationError, PlaywrightError, TypeError, ValueError):
            continue
        if timer is not None:
            readings.append((timer, has_deadline))
        invalid = invalid or (invalid_read and not has_deadline)
    timer, has_deadline = max(
        readings,
        key=lambda reading: (reading[0].hours, reading[0].minutes, reading[0].seconds, reading[1]),
        default=(None, False),
    )
    return timer, invalid, has_deadline


async def next_page_candidates(page: Page, site: str) -> AsyncIterator[Locator]:
    async for frame in visible_site_frames(page, site):
        for locator in (
            *next_button_locators(frame, '#next-slide-button:visible', 'Trang sau'),
            frame.get_by_role("button", name=re.compile(r"^Next(?: page)?$", re.IGNORECASE)),
            frame.get_by_role("link", name=re.compile(r"^Next(?: page)?$", re.IGNORECASE)),
            frame.locator(':is(a, button, [role="button"], [role="link"]):visible').filter(has_text=NEXT_BUTTON_TEXT),
        ):
            for target in await locator.all():
                try:
                    if await target.is_visible() and await target.evaluate(
                        'element => Boolean(element.closest(\'a, button, [role="link"], [role="button"], #next-slide-button\'))',
                        timeout=500,
                    ):
                        yield target
                except PlaywrightError:
                    continue


class NextClick(Enum):
    NO_BUTTON = auto()
    BLOCKED = auto()
    WAITING = auto()
    MOVED = auto()
    INTERRUPTED = auto()


class StudentLessons:
    def __init__(self, catalog: CourseCatalog | None, site: str) -> None:
        self.by_path: dict[str, LessonInfo] = {}
        self.course_titles: dict[str, str] = {}
        for course in catalog.courses if catalog else ():
            for lesson in course.lessons:
                key = lesson_key(lesson.url, site)
                if key:
                    self.by_path.setdefault(key, lesson)
                    self.course_titles.setdefault(key, course.title)

    def is_completed(self, path: str) -> bool:
        lesson = self.by_path.get(path)
        return bool(lesson and lesson.is_complete)

    def next_lesson(self, after: str = "") -> LessonInfo | None:
        # Keep site order. An unknown percentage may hide an unfinished lesson.
        paths = list(self.by_path)
        remaining = paths[paths.index(after) + 1:] if after in self.by_path else paths
        return next((self.by_path[path] for path in remaining if not self.is_completed(path)), None)

class CountdownStudy:
    def __init__(self, saved: StudyDay | None) -> None:
        today = date.today()
        self.day = StudyDay(today, saved.seconds_on(today) if saved else 0)
        self.previous: tuple[int, float] | None = None

    def roll_over(self, today: date) -> bool:
        if self.day.day == today:
            return False
        self.day = StudyDay(today)
        self.previous = None
        return True

    def observe(self, timer: TimerValue, observed_at: float) -> bool:
        remaining = timer.hours * 3600 + timer.minutes * 60 + timer.seconds
        previous = self.previous
        self.previous = remaining, observed_at
        if previous is None:
            return False
        delta = countdown_study_delta(previous[0], remaining, observed_at - previous[1])
        if not delta:
            return False
        self.day = StudyDay(self.day.day, min(DEFAULT_DAILY_LIMIT_SECONDS, self.day.seconds + delta))
        return True


class CountdownEnd:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.previous_positive: tuple[int, float] | None = None
        self.zero_reads = 0

    def observe(self, timer: TimerValue, observed_at: float, *, confirmed_zero: bool) -> bool:
        if not timer.is_zero:
            self.previous_positive = timer.hours * 3600 + timer.minutes * 60 + timer.seconds, observed_at
            self.zero_reads = 0
            return False
        if not self.zero_reads and not confirmed_zero:
            # A newly rendered widget can show 0 before the actual countdown starts.
            previous = self.previous_positive
            if previous is None or not countdown_study_delta(previous[0], 0, observed_at - previous[1]):
                self.reset()
                return False
        self.zero_reads += 1
        return self.zero_reads >= 2


async def monitor_learning(
    page: Page,
    catalog: CourseCatalog | None,
    site: str,
    stop: Event,
    running: Event,
    report: Callable[[str], None],
    lesson_transitioned: Callable[[str], None],
    *,
    network: LessonNetworkCountdown | None = None,
    saved_study: StudyDay | None = None,
    study_updated: Callable[[StudyDay], None] | None = None,
    activity_updated: Callable[[LessonActivity], None] | None = None,
    verify_lesson: Callable[[str], None] | None = None,
    scan_request: Event | None = None,
    rescan_courses: Callable[[], Awaitable[CourseCatalog | None]] | None = None,
) -> None:
    network = network if network is not None else LessonNetworkCountdown(page, site, running)
    try:
        await monitor_student_page(
            page, catalog, site, stop, running, report, lesson_transitioned, network, saved_study, study_updated,
            activity_updated,
            verify_lesson, scan_request, rescan_courses,
        )
    finally:
        network.close()
        if activity_updated:
            activity_updated(LessonActivity())


async def monitor_student_page(
    page: Page,
    catalog: CourseCatalog | None,
    site: str,
    stop: Event,
    running: Event,
    report: Callable[[str], None],
    lesson_transitioned: Callable[[str], None],
    network: LessonNetworkCountdown,
    saved_study: StudyDay | None,
    study_updated: Callable[[StudyDay], None] | None,
    activity_updated: Callable[[LessonActivity], None] | None,
    verify_lesson: Callable[[str], None] | None,
    scan_request: Event | None,
    rescan_courses: Callable[[], Awaitable[CourseCatalog | None]] | None,
) -> None:
    lessons = StudentLessons(catalog, site)
    study = CountdownStudy(saved_study)
    startup = bool(lessons.by_path)
    current_document: tuple[str, int] | None = None
    handled_url = ""
    countdown_end = CountdownEnd()
    next_check = 0.0
    click_unlock = 0.0
    last_status = ""
    countdown_centered = False
    active_course = ""
    active_lesson = ""
    last_activity = LessonActivity()
    next_verification = 0.0

    def publish(message: str) -> None:
        nonlocal last_status
        if message != last_status:
            last_status = message
            report(message)

    def can_act(url: str) -> bool:
        return running.is_set() and not stop.is_set() and page.url == url

    def publish_activity(remaining: TimerValue | None = None) -> None:
        nonlocal last_activity
        activity = LessonActivity(active_course, active_lesson, remaining)
        if activity_updated and activity != last_activity:
            last_activity = activity
            activity_updated(activity)

    async def read_timer() -> tuple[TimerValue | None, bool, bool]:
        from_network = network.read()
        if from_network is not None and not from_network.is_zero:
            return from_network, False, True
        visible, invalid, has_deadline = await read_countdown(page, site)
        if visible is not None and not visible.is_zero:
            return visible, False, has_deadline
        if from_network is not None:
            return from_network, False, True
        return visible, invalid, has_deadline

    def reached_next_lesson(previous: str, destination: str) -> bool:
        next_key = lesson_key(destination, site)
        return bool(next_key and next_key != lesson_key(previous, site))

    async def open_lesson(lesson: LessonInfo, before: str) -> bool:
        if not can_act(before):
            return False
        try:
            response = await page.goto(lesson.url, wait_until="domcontentloaded", timeout=15000)
        except PlaywrightError:
            publish(f"Không mở được bài: {lesson.title}")
            return False
        opened = (response is not None and response.ok
                  and lesson_key(page.url, site) == lesson_key(lesson.url, site))
        publish(f"Đã mở bài: {lesson.title}" if opened else f"Không mở được bài: {lesson.title}")
        return opened

    async def click_next(url: str, document: tuple[str, int]) -> NextClick:
        target: Locator | None = None
        found = False
        async for candidate in next_page_candidates(page, site):
            found = True
            try:
                if not can_act(url):
                    return NextClick.INTERRUPTED
                if await candidate.evaluate(
                    """element => Boolean(element.closest('.disabled, [aria-disabled="true"]'))""", timeout=500
                ):
                    continue
                await candidate.scroll_into_view_if_needed(timeout=2000)
                await candidate.click(trial=True, timeout=2000)
                target = candidate
                break
            except PlaywrightError:
                continue
        if not can_act(url):
            return NextClick.INTERRUPTED
        if target is None:
            return NextClick.BLOCKED if found else NextClick.NO_BUTTON
        timer, invalid, _ = await read_timer()
        if timer is None or not timer.is_zero or invalid or not can_act(url) or network.generation != document[1]:
            return NextClick.INTERRUPTED
        try:
            await target.click(timeout=5000)
        except PlaywrightError:
            return NextClick.MOVED if reached_next_lesson(url, page.url) else NextClick.BLOCKED
        try:
            await page.wait_for_url(
                lambda next_url: reached_next_lesson(url, next_url), wait_until="domcontentloaded", timeout=3500
            )
        except PlaywrightError:
            pass
        return NextClick.MOVED if reached_next_lesson(url, page.url) else NextClick.WAITING

    while not stop.is_set() and not page.is_closed():
        await asyncio.sleep(0.1)
        if scan_request is not None and scan_request.is_set() and rescan_courses is not None:
            scan_request.clear()
            countdown_end.reset()
            study.previous = None
            refreshed_catalog = await rescan_courses()
            if refreshed_catalog is not None:
                lessons = StudentLessons(refreshed_catalog, site)
                startup = bool(lessons.by_path)
                current_document = None
                handled_url = ""
                next_check = 0.0
            continue
        if study.roll_over(date.today()):
            countdown_end.reset()
            if study_updated:
                study_updated(study.day)
        if not running.is_set():
            countdown_end.reset()
            study.previous = None
            continue
        if study.day.seconds >= DEFAULT_DAILY_LIMIT_SECONDS:
            study.previous = None
            publish("Đã đủ 10 giờ hôm nay. Dừng tự chuyển bài cho học viên này.")
            continue
        now = monotonic()
        if now < next_check:
            continue
        next_check = now + 1
        url = page.url
        if startup:
            startup = False
            target = lessons.next_lesson()
            if target:
                if lesson_key(url, site) != lesson_key(target.url, site):
                    await open_lesson(target, url)
                    continue
            else:
                publish("Các bài trong danh sách đều đã hoàn thành.")
                handled_url = url

        path = lesson_path(url, site)
        key = lesson_key(url, site)
        document = url, network.generation
        if current_document != document:
            current_document = document
            countdown_end.reset()
            study.previous = None
            countdown_centered = False
            next_verification = 0.0
            active_course = lessons.course_titles.get(key, "")
            listed = lessons.by_path.get(key)
            active_lesson = listed.title if listed else ""
            publish_activity()
        if not path or url == handled_url:
            study.previous = None
            continue

        try:
            if activity_updated and (not active_course or not active_lesson):
                titles = await page.evaluate(LESSON_TITLES_SCRIPT)
                if not can_act(url):
                    continue
                active_course = active_course or titles["course"]
                active_lesson = active_lesson or titles["lesson"]
            if not countdown_centered:
                countdown_centered = await center_countdown(page, site)
            timer, invalid, initialized = await read_timer()
            if not can_act(url) or network.generation != document[1]:
                countdown_end.reset()
                study.previous = None
                continue
            if invalid or timer is None:
                countdown_end.reset()
                study.previous = None
                publish_activity()
                publish("Đang chờ EcoTek trả về Giờ, Phút và Giây.")
                continue
            completed = lessons.is_completed(key)
            if timer.is_zero and initialized:
                live_progress = await page.evaluate(LESSON_PROGRESS_SCRIPT, path)
                if live_progress is not None:
                    completed = live_progress == 100
                if not can_act(url) or network.generation != document[1]:
                    countdown_end.reset()
                    study.previous = None
                    continue
                if not completed and verify_lesson is not None and key in lessons.by_path and now >= next_verification:
                    verify_lesson(key)
                    next_verification = now + 20
            observed_at = monotonic()
            ended = countdown_end.observe(timer, observed_at, confirmed_zero=initialized and completed)
            if timer.is_zero and not countdown_end.zero_reads:
                study.previous = None
                publish_activity()
                publish("Đang chờ EcoTek xác nhận thời gian của bài.")
                continue
            publish_activity(timer)
            if study.observe(timer, observed_at) and study_updated:
                study_updated(study.day)
            if study.day.seconds >= DEFAULT_DAILY_LIMIT_SECONDS:
                publish("Đã đủ 10 giờ hôm nay. Dừng tự chuyển bài cho học viên này.")
                continue
            if not ended:
                publish("Đang theo dõi thời gian." if activity_updated else str(timer))
            if not ended or now < click_unlock:
                continue
            outcome = await click_next(url, document)
            if outcome is NextClick.MOVED:
                lesson_transitioned(key)
                click_unlock = monotonic() + 5
                publish("Đã bấm Trang sau.")
                continue
            if not can_act(url):
                continue
            if outcome is NextClick.INTERRUPTED:
                continue
            if outcome in (NextClick.WAITING, NextClick.BLOCKED):
                publish("Đã bấm Trang sau. EcoTek chưa chuyển bài, app sẽ kiểm tra lại."
                        if outcome is NextClick.WAITING else "Đã về 0. Nút Trang sau chưa bấm được, app sẽ thử lại.")
                countdown_centered = await center_countdown(page, site)
                click_unlock = monotonic() + 5
                next_check = click_unlock
                continue
            timer, invalid, _ = await read_timer()
            if not can_act(url) or network.generation != document[1] or timer is None or not timer.is_zero or invalid:
                continue
            target = lessons.next_lesson(key) if key in lessons.by_path else None
            if target:
                if await open_lesson(target, url):
                    lesson_transitioned(key)
                    click_unlock = monotonic() + 5
                    handled_url = url
                else:
                    next_check = monotonic() + 5
            elif completed and key in lessons.by_path:
                publish("Đã đến cuối danh sách bài học.")
                handled_url = url
            else:
                publish("Đã về 0. Chưa tìm thấy nút Trang sau hoặc bài tiếp theo.")
                next_check = max(next_check, monotonic() + 2, click_unlock)
        except (BrowserAutomationError, PlaywrightError):
            countdown_end.reset()
            study.previous = None
