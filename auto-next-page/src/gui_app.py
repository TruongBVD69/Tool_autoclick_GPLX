from __future__ import annotations

import json
import logging
import sys
import threading
import time
import tkinter as tk
from dataclasses import asdict, dataclass, field
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

import pyautogui
from PIL import ImageTk

from browser_controller import BrowserAutoNextController, BrowserRunOptions
from config import ClickTarget, Point
from course_catalog import (
    DEFAULT_DAILY_LIMIT_SECONDS,
    CourseCatalog,
    catalog_from_dict,
    format_duration,
    get_today_study_seconds,
    reset_today_study_seconds,
)
from runtime_paths import settings_root
from screen_capture import (
    capture_virtual_screen_pil,
    enable_windows_dpi_awareness,
    logical_point_to_virtual_image_point,
    virtual_screen_bounds,
)


@dataclass
class BrowserProfile:
    name: str = "default"
    url: str = "https://daotaoltx.eco-tek.com.vn/"
    next_button_selector: str = "#next-slide-button"
    next_button_text: str = "Trang sau"
    poll_interval_seconds: float = 0.5
    debug: bool = False
    dry_run: bool = False
    show_log: bool = True
    keep_awake: bool = True
    headless: bool = False
    auto_open_url: bool = True
    safe_dom_confirmation: bool = False
    lesson_url_pattern: str = "daotaoltx.eco-tek.com.vn"
    auto_open_next_course: bool = True
    auto_click_buttons: list[ClickTarget] = field(default_factory=list)


def _profiles_dir(project_root: Path) -> Path:
    return project_root / "profiles"


def _profile_path(project_root: Path, name: str) -> Path:
    safe_name = "".join(ch for ch in name.strip() if ch.isalnum() or ch in ("-", "_")).strip() or "default"
    return _profiles_dir(project_root) / f"{safe_name}.json"


def _point_from_dict(data: dict[str, object]) -> Point:
    return Point(x=int(data["x"]), y=int(data["y"]))


def _target_from_dict(data: dict[str, object]) -> ClickTarget:
    point_data = data.get("point", data)
    if not isinstance(point_data, dict):
        raise ValueError("point không hợp lệ")
    return ClickTarget(
        name=str(data.get("name", "Nút tự động")),
        point=_point_from_dict(point_data),
        order=int(data.get("order", 1)),
        trigger=str(data.get("trigger", "periodic")),
        enabled=bool(data.get("enabled", True)),
        delay_after_seconds=float(data.get("delay_after_seconds", 60.0)),
    )


def load_browser_profile(path: Path) -> BrowserProfile:
    raw = json.loads(path.read_text(encoding="utf-8"))
    targets = [_target_from_dict(item) for item in raw.get("auto_click_buttons", [])]
    profile = BrowserProfile(
        name=str(raw.get("name", path.stem)),
        url=str(raw.get("url", "https://daotaoltx.eco-tek.com.vn/")),
        next_button_selector=str(raw.get("next_button_selector", "#next-slide-button")),
        next_button_text=str(raw.get("next_button_text", "Trang sau")),
        poll_interval_seconds=float(raw.get("poll_interval_seconds", 0.5)),
        debug=bool(raw.get("debug", False)),
        dry_run=bool(raw.get("dry_run", False)),
        show_log=bool(raw.get("show_log", True)),
        keep_awake=bool(raw.get("keep_awake", True)),
        headless=bool(raw.get("headless", False)),
        auto_open_url=bool(raw.get("auto_open_url", True)),
        safe_dom_confirmation=bool(raw.get("safe_dom_confirmation", False)),
        lesson_url_pattern=str(raw.get("lesson_url_pattern", "daotaoltx.eco-tek.com.vn")),
        auto_open_next_course=bool(raw.get("auto_open_next_course", True)),
        auto_click_buttons=targets,
    )
    return profile


def save_browser_profile(project_root: Path, profile: BrowserProfile) -> Path:
    path = _profile_path(project_root, profile.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(profile), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


class PointSelector(tk.Toplevel):
    def __init__(self, parent: tk.Tk, title: str) -> None:
        super().__init__(parent)
        self.result: Point | None = None
        self.bounds = virtual_screen_bounds()

        self.title(title)
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.geometry(f"{self.bounds.width}x{self.bounds.height}+{self.bounds.left}+{self.bounds.top}")
        self.focus_force()
        self.grab_set()

        screenshot = capture_virtual_screen_pil()
        if screenshot.size != (self.bounds.width, self.bounds.height):
            screenshot = screenshot.resize((self.bounds.width, self.bounds.height))
        self.photo = ImageTk.PhotoImage(screenshot)

        self.canvas = tk.Canvas(self, cursor="crosshair", highlightthickness=0)
        self.canvas.pack(fill=tk.BOTH, expand=True)
        self.canvas.create_image(0, 0, image=self.photo, anchor=tk.NW)
        text = "Nhấn chuột trái vào đúng điểm cần tự động click. Esc để hủy."
        self.canvas.create_text(18, 18, text=text, anchor=tk.NW, fill="white", font=("Segoe UI", 15, "bold"))
        self.canvas.create_text(20, 20, text=text, anchor=tk.NW, fill="black", font=("Segoe UI", 15, "bold"))

        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Escape>", self._cancel)

    def _on_release(self, event) -> None:
        self.result = Point(x=self.bounds.left + int(event.x), y=self.bounds.top + int(event.y))
        self.destroy()

    def _cancel(self, _event=None) -> None:
        self.result = None
        self.destroy()


class AutoNextGui(tk.Tk):
    def __init__(
        self,
        *,
        config_path: Path,
        logs_dir: Path,
        debug: bool = False,
        dry_run: bool = False,
        tesseract_cmd: str | None = None,
    ) -> None:
        super().__init__()
        self.title("Tự động sang trang")
        self.geometry("1000x700")
        self.minsize(920, 580)

        self.project_root = settings_root()
        self.logs_dir = logs_dir
        self.browser_controller: BrowserAutoNextController | None = None
        self.browser_thread: threading.Thread | None = None

        self.profile_name_var = tk.StringVar(value="default")
        self.url_var = tk.StringVar(value="https://daotaoltx.eco-tek.com.vn/")
        self.selector_var = tk.StringVar(value="#next-slide-button")
        self.button_text_var = tk.StringVar(value="Trang sau")
        self.poll_var = tk.DoubleVar(value=0.5)
        self.url_pattern_var = tk.StringVar(value="daotaoltx.eco-tek.com.vn")
        self.auto_open_var = tk.BooleanVar(value=True)
        self.headless_var = tk.BooleanVar(value=False)
        self.dry_run_var = tk.BooleanVar(value=dry_run)
        self.debug_var = tk.BooleanVar(value=debug)
        self.show_log_var = tk.BooleanVar(value=True)
        self.keep_awake_var = tk.BooleanVar(value=True)
        self.safe_dom_var = tk.BooleanVar(value=False)
        self.auto_next_course_var = tk.BooleanVar(value=True)
        self.status_var = tk.StringVar(value="TẠM DỪNG")
        self.catalog_summary_var = tk.StringVar(value="Chưa quét khóa học.")
        self.daily_limit_seconds = DEFAULT_DAILY_LIMIT_SECONDS
        self.total_learned_var = tk.StringVar(value="Tổng giờ đã học được: 0 phút")
        self.today_learned_var = tk.StringVar(value=f"Đã học hôm nay: 0 phút / {format_duration(self.daily_limit_seconds)}")

        self.targets: list[ClickTarget] = []
        self.latest_catalog: CourseCatalog | None = None

        self._build_ui()
        self._load_profile_names()
        self._load_selected_profile()
        self._load_latest_catalog()
        self._refresh_daily_study_display()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(600, self._auto_start_browser)
        self.after(2000, self._periodic_study_time_refresh)

    def _build_ui(self) -> None:
        root = ttk.Frame(self, padding=12)
        root.pack(fill=tk.BOTH, expand=True)

        header = ttk.Frame(root)
        header.pack(fill=tk.X)
        ttk.Label(header, text="Tự động sang trang", font=("Segoe UI", 16, "bold")).pack(side=tk.LEFT)
        ttk.Label(header, textvariable=self.status_var, font=("Segoe UI", 12, "bold")).pack(side=tk.RIGHT)

        profile_frame = ttk.LabelFrame(root, text="Profile", padding=10)
        profile_frame.pack(fill=tk.X, pady=(10, 8))
        profile_frame.columnconfigure(1, weight=1)
        ttk.Label(profile_frame, text="Cấu hình").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.profile_combo = ttk.Combobox(profile_frame, textvariable=self.profile_name_var, width=24)
        self.profile_combo.grid(row=0, column=1, sticky="w")
        self.profile_combo.bind("<<ComboboxSelected>>", lambda _event: self._load_selected_profile())
        ttk.Button(profile_frame, text="Tải", command=self._load_selected_profile).grid(row=0, column=2, padx=(8, 0))
        ttk.Button(profile_frame, text="Lưu", command=self._save_profile).grid(row=0, column=3, padx=(8, 0))
        ttk.Button(profile_frame, text="Xuất", command=self._export_profile).grid(row=0, column=4, padx=(8, 0))
        ttk.Button(profile_frame, text="Nhập", command=self._import_profile).grid(row=0, column=5, padx=(8, 0))

        browser_frame = ttk.LabelFrame(root, text="Trình duyệt mặc định", padding=10)
        browser_frame.pack(fill=tk.X, pady=(0, 8))
        browser_frame.columnconfigure(1, weight=1)

        ttk.Label(browser_frame, text="Đường dẫn web").grid(row=0, column=0, sticky="w", padx=(0, 8), pady=4)
        ttk.Entry(browser_frame, textvariable=self.url_var).grid(row=0, column=1, sticky="ew", pady=4)
        ttk.Label(browser_frame, text="Selector nút").grid(row=1, column=0, sticky="w", padx=(0, 8), pady=4)
        ttk.Entry(browser_frame, textvariable=self.selector_var).grid(row=1, column=1, sticky="ew", pady=4)
        ttk.Label(browser_frame, text="Tên nút").grid(row=2, column=0, sticky="w", padx=(0, 8), pady=4)
        ttk.Entry(browser_frame, textvariable=self.button_text_var).grid(row=2, column=1, sticky="ew", pady=4)
        ttk.Label(browser_frame, text="Nhận diện tab").grid(row=3, column=0, sticky="w", padx=(0, 8), pady=4)
        ttk.Entry(browser_frame, textvariable=self.url_pattern_var).grid(row=3, column=1, sticky="ew", pady=4)
        ttk.Label(browser_frame, text="Chu kỳ kiểm tra").grid(row=4, column=0, sticky="w", padx=(0, 8), pady=4)
        ttk.Spinbox(browser_frame, from_=0.2, to=5.0, increment=0.1, textvariable=self.poll_var, width=8).grid(
            row=4, column=1, sticky="w", pady=4
        )

        options = ttk.Frame(browser_frame)
        options.grid(row=5, column=1, sticky="w", pady=(6, 0))
        ttk.Checkbutton(options, text="Tự mở đường dẫn", variable=self.auto_open_var).pack(side=tk.LEFT)
        ttk.Checkbutton(options, text="Chạy ẩn", variable=self.headless_var).pack(side=tk.LEFT, padx=(12, 0))
        ttk.Checkbutton(options, text="Chạy thử không click", variable=self.dry_run_var).pack(side=tk.LEFT, padx=(12, 0))
        ttk.Checkbutton(options, text="Ghi debug", variable=self.debug_var).pack(side=tk.LEFT, padx=(12, 0))
        ttk.Checkbutton(options, text="Hiện log", variable=self.show_log_var).pack(side=tk.LEFT, padx=(12, 0))
        ttk.Checkbutton(options, text="Giữ máy không ngủ", variable=self.keep_awake_var).pack(side=tk.LEFT, padx=(12, 0))

        safety = ttk.Frame(browser_frame)
        safety.grid(row=6, column=1, sticky="w", pady=(6, 0))
        ttk.Checkbutton(safety, text="Chỉ click khi API và DOM cùng xác nhận", variable=self.safe_dom_var).pack(side=tk.LEFT)
        ttk.Checkbutton(safety, text="Tự chuyển sang khóa/bài chưa xong", variable=self.auto_next_course_var).pack(
            side=tk.LEFT, padx=(12, 0)
        )

        action_frame = ttk.Frame(root)
        action_frame.pack(fill=tk.X, pady=(0, 8))
        ttk.Button(action_frame, text="Bắt đầu / Tạm dừng", command=self._toggle_browser_running).pack(side=tk.LEFT)
        ttk.Button(action_frame, text="Kiểm tra selector", command=self._request_selector_check).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(action_frame, text="Quét khóa học", command=self._request_catalog_scan).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(action_frame, text="Mở bài cần học", command=self._request_open_next_lesson).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(action_frame, text="Ẩn xuống nền", command=self.iconify).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(action_frame, text="Thoát an toàn", command=self._on_close).pack(side=tk.RIGHT)

        # Khung nhật ký trạng thái: Ghim ở cạnh đáy (side=tk.BOTTOM) để luôn hiển thị và không bao giờ bị che khuất
        log_frame = ttk.LabelFrame(root, text="Trạng thái", padding=6)
        log_frame.pack(side=tk.BOTTOM, fill=tk.X, expand=False, pady=(4, 0))
        log_container = ttk.Frame(log_frame)
        log_container.pack(fill=tk.BOTH, expand=True)
        self.log_text = tk.Text(log_container, height=5, wrap=tk.WORD)
        self.log_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        log_scrollbar = ttk.Scrollbar(log_container, orient=tk.VERTICAL, command=self.log_text.yview)
        log_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.log_text.configure(yscrollcommand=log_scrollbar.set)
        self.log_text.tag_configure("ok", foreground="#147d33")
        self.log_text.tag_configure("warn", foreground="#9a6700")
        self.log_text.tag_configure("error", foreground="#cf222e")
        self.log_text.tag_configure("click", foreground="#0969da")

        notebook = ttk.Notebook(root)
        notebook.pack(fill=tk.BOTH, expand=True, pady=(0, 4))

        # Tab 1: Khóa học và bài học
        catalog_tab = ttk.Frame(notebook, padding=8)
        notebook.add(catalog_tab, text="Khóa học & Bài học")
        catalog_tab.columnconfigure(0, weight=1)
        catalog_tab.rowconfigure(2, weight=1)

        stats_frame = ttk.Frame(catalog_tab)
        stats_frame.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        ttk.Label(
            stats_frame,
            textvariable=self.total_learned_var,
            font=("Segoe UI", 10, "bold"),
            foreground="#0b5ed7",
        ).pack(side=tk.LEFT, padx=(0, 16))
        ttk.Label(
            stats_frame,
            textvariable=self.today_learned_var,
            font=("Segoe UI", 10, "bold"),
            foreground="#198754",
        ).pack(side=tk.LEFT, padx=(0, 16))
        ttk.Button(
            stats_frame,
            text="Reset giờ hôm nay",
            command=self._on_reset_today_click,
        ).pack(side=tk.LEFT)

        ttk.Label(catalog_tab, textvariable=self.catalog_summary_var).grid(row=1, column=0, sticky="w", pady=(0, 6))
        self.catalog_tree = ttk.Treeview(
            catalog_tab,
            columns=("progress", "time", "status", "url"),
            show="tree headings",
            height=7,
        )
        self.catalog_tree.heading("#0", text="Tên khóa / bài")
        self.catalog_tree.heading("progress", text="Tiến trình")
        self.catalog_tree.heading("time", text="Thời gian")
        self.catalog_tree.heading("status", text="Trạng thái")
        self.catalog_tree.heading("url", text="URL")
        self.catalog_tree.column("#0", width=360)
        self.catalog_tree.column("progress", width=90, anchor=tk.CENTER)
        self.catalog_tree.column("time", width=120, anchor=tk.CENTER)
        self.catalog_tree.column("status", width=110, anchor=tk.CENTER)
        self.catalog_tree.column("url", width=260)
        self.catalog_tree.grid(row=2, column=0, sticky="nsew")
        catalog_scrollbar = ttk.Scrollbar(catalog_tab, orient=tk.VERTICAL, command=self.catalog_tree.yview)
        catalog_scrollbar.grid(row=2, column=1, sticky="ns")
        self.catalog_tree.configure(yscrollcommand=catalog_scrollbar.set)

        # Tab 2: Nút autoclick tọa độ
        buttons_tab = ttk.Frame(notebook, padding=8)
        notebook.add(buttons_tab, text="Nút autoclick tọa độ")
        buttons_tab.columnconfigure(0, weight=1)
        buttons_tab.rowconfigure(0, weight=1)

        self.targets_tree = ttk.Treeview(
            buttons_tab,
            columns=("order", "name", "trigger", "x", "y", "enabled", "interval"),
            show="headings",
            height=6,
        )
        columns = (
            ("order", "Thứ tự", 70),
            ("name", "Tên nút", 180),
            ("trigger", "Sự kiện", 120),
            ("x", "X", 80),
            ("y", "Y", 80),
            ("enabled", "Bật", 70),
            ("interval", "Chu kỳ/đợi", 110),
        )
        for column, label, width in columns:
            self.targets_tree.heading(column, text=label)
            self.targets_tree.column(column, width=width, anchor=tk.CENTER if column != "name" else tk.W)
        self.targets_tree.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(buttons_tab, orient=tk.VERTICAL, command=self.targets_tree.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.targets_tree.configure(yscrollcommand=scrollbar.set)

        target_actions = ttk.Frame(buttons_tab)
        target_actions.grid(row=1, column=0, sticky="w", pady=(8, 0))
        ttk.Button(target_actions, text="Thêm nút", command=self._add_click_target).pack(side=tk.LEFT)
        ttk.Button(target_actions, text="Sửa nút", command=self._edit_selected_target).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(target_actions, text="Xóa nút", command=self._delete_selected_target).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(target_actions, text="Lên", command=lambda: self._move_selected_target(-1)).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(target_actions, text="Xuống", command=lambda: self._move_selected_target(1)).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(target_actions, text="Test nút", command=self._test_selected_target).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(target_actions, text="Test tất cả", command=self._test_all_targets).pack(side=tk.LEFT, padx=(8, 0))

    def _current_profile(self) -> BrowserProfile:
        return BrowserProfile(
            name=self.profile_name_var.get().strip() or "default",
            url=self.url_var.get().strip() or "https://daotaoltx.eco-tek.com.vn/",
            next_button_selector=self.selector_var.get().strip() or "#next-slide-button",
            next_button_text=self.button_text_var.get().strip() or "Trang sau",
            poll_interval_seconds=max(0.2, float(self.poll_var.get())),
            debug=bool(self.debug_var.get()),
            dry_run=bool(self.dry_run_var.get()),
            show_log=bool(self.show_log_var.get()),
            keep_awake=bool(self.keep_awake_var.get()),
            headless=bool(self.headless_var.get()),
            auto_open_url=bool(self.auto_open_var.get()),
            safe_dom_confirmation=bool(self.safe_dom_var.get()),
            lesson_url_pattern=self.url_pattern_var.get().strip() or "daotaoltx.eco-tek.com.vn",
            auto_open_next_course=bool(self.auto_next_course_var.get()),
            auto_click_buttons=sorted(self.targets, key=lambda item: item.order),
        )

    def _apply_profile(self, profile: BrowserProfile) -> None:
        self.profile_name_var.set(profile.name)
        self.url_var.set(profile.url)
        self.selector_var.set(profile.next_button_selector)
        self.button_text_var.set(profile.next_button_text)
        self.poll_var.set(profile.poll_interval_seconds)
        self.debug_var.set(profile.debug)
        self.dry_run_var.set(profile.dry_run)
        self.show_log_var.set(profile.show_log)
        self.keep_awake_var.set(profile.keep_awake)
        self.headless_var.set(profile.headless)
        self.auto_open_var.set(profile.auto_open_url)
        self.safe_dom_var.set(profile.safe_dom_confirmation)
        self.auto_next_course_var.set(profile.auto_open_next_course)
        self.url_pattern_var.set(profile.lesson_url_pattern)
        self.targets = sorted(profile.auto_click_buttons, key=lambda item: item.order)
        self._refresh_targets()

    def _load_profile_names(self) -> None:
        directory = _profiles_dir(self.project_root)
        directory.mkdir(parents=True, exist_ok=True)
        names = sorted(path.stem for path in directory.glob("*.json"))
        if "default" not in names:
            names.insert(0, "default")
        self.profile_combo["values"] = names

    def _load_selected_profile(self) -> None:
        path = _profile_path(self.project_root, self.profile_name_var.get())
        if path.exists():
            profile = load_browser_profile(path)
        else:
            profile = BrowserProfile(name=self.profile_name_var.get().strip() or "default")
            save_browser_profile(self.project_root, profile)
            self._load_profile_names()
        self._apply_profile(profile)
        self._log(f"Đã tải profile: {profile.name}", "ok")

    def _load_browser_state_url(self) -> str | None:
        path = self.logs_dir / "browser-state.json"
        if not path.exists():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        url = str(raw.get("last_url", "")).strip()
        return url or None

    def _load_latest_catalog(self) -> None:
        path = self.logs_dir / "catalog" / "latest.json"
        if not path.exists():
            return
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            catalog = catalog_from_dict(raw)
        except Exception as exc:
            self._log(f"[CATALOG WARNING] Không nạp được catalog cũ: {exc}", "warn")
            return
        self._render_catalog(catalog)
        self._log(f"Đã nạp lại catalog cũ: {path}", "ok")

    def _auto_start_browser(self) -> None:
        if self.browser_controller is not None and not self.browser_controller.stop_requested:
            return
        today_sec = get_today_study_seconds(self.logs_dir)
        if today_sec >= self.daily_limit_seconds:
            limit_text = format_duration(self.daily_limit_seconds)
            self._log(f"Hôm nay đã học đủ {limit_text} countdown, không tự động khởi chạy trình duyệt.", "warn")
            return
        last_url = self._load_browser_state_url()
        if last_url:
            self.url_var.set(last_url)
            self._log(f"Đã nạp lại trang cuối cùng: {last_url}", "ok")
        self._toggle_browser_running()

    def _save_profile(self) -> None:
        path = save_browser_profile(self.project_root, self._current_profile())
        self._load_profile_names()
        self._log(f"Đã lưu cấu hình: {path}", "ok")

    def _export_profile(self) -> None:
        self._save_profile()
        source = _profile_path(self.project_root, self.profile_name_var.get())
        target = filedialog.asksaveasfilename(
            title="Xuất cấu hình",
            defaultextension=".json",
            filetypes=(("JSON", "*.json"), ("Tất cả", "*.*")),
            initialfile=source.name,
        )
        if not target:
            return
        Path(target).write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
        self._log(f"Đã xuất cấu hình: {target}", "ok")

    def _import_profile(self) -> None:
        source = filedialog.askopenfilename(title="Nhập cấu hình", filetypes=(("JSON", "*.json"), ("Tất cả", "*.*")))
        if not source:
            return
        profile = load_browser_profile(Path(source))
        save_browser_profile(self.project_root, profile)
        self._load_profile_names()
        self._apply_profile(profile)
        self._log(f"Đã nhập profile: {profile.name}", "ok")

    def _refresh_targets(self) -> None:
        self.targets_tree.delete(*self.targets_tree.get_children())
        for index, target in enumerate(sorted(self.targets, key=lambda item: item.order)):
            trigger_text = "Đếm về 0" if target.trigger == "timer_zero" else "Định kỳ"
            self.targets_tree.insert(
                "",
                tk.END,
                iid=str(index),
                values=(
                    target.order,
                    target.name,
                    trigger_text,
                    target.point.x,
                    target.point.y,
                    "Có" if target.enabled else "Không",
                    f"{target.delay_after_seconds:.1f}s",
                ),
            )

    def _log(self, message: str, tag: str | None = None) -> None:
        if not self.show_log_var.get() and tag not in {"error", "warn"}:
            return
        if tag is None:
            upper = message.upper()
            if "ERROR" in upper or "LỖI" in upper or "LOI" in upper:
                tag = "error"
            elif "WARNING" in upper or "CẢNH BÁO" in upper:
                tag = "warn"
            elif "CLICK" in upper:
                tag = "click"
            elif "RUNNING" in upper or "OK" in upper:
                tag = "ok"
        self.log_text.insert(tk.END, message + "\n", tag)
        self.log_text.see(tk.END)
        upper = message.upper()
        if "RUNNING" in upper or "ĐANG CHẠY" in upper:
            self.status_var.set("ĐANG CHẠY")
        elif "PAUSED" in upper or "TẠM DỪNG" in upper:
            self.status_var.set("TẠM DỪNG")

    def _thread_log(self, message: str) -> None:
        self.after(0, lambda: self._log(message))

    def _select_point(self, title: str) -> Point:
        self.withdraw()
        selector = PointSelector(self, title)
        self.wait_window(selector)
        self.deiconify()
        self.lift()
        if selector.result is None:
            raise ValueError("Đã hủy chọn tọa độ.")
        return selector.result

    def _add_click_target(self) -> None:
        try:
            name = simpledialog.askstring("Thêm nút autoclick", "Tên nút:", initialvalue="Giữ phiên", parent=self)
            if not name:
                return
            trigger_choice = simpledialog.askstring(
                "Sự kiện",
                "Nhập periodic để click định kỳ, hoặc timer_zero để click khi timer về 0:",
                initialvalue="periodic",
                parent=self,
            )
            if not trigger_choice:
                return
            trigger = trigger_choice.strip()
            if trigger not in {"periodic", "timer_zero"}:
                messagebox.showerror("Sự kiện không hợp lệ", "Chỉ hỗ trợ periodic hoặc timer_zero.")
                return
            default_seconds = 60.0 if trigger == "periodic" else 0.2
            seconds = simpledialog.askfloat(
                "Thời gian autoclick",
                "Với periodic: số giây giữa mỗi lần click. Với timer_zero: số giây đợi sau click.",
                initialvalue=default_seconds,
                minvalue=0.0,
                parent=self,
            )
            if seconds is None:
                return
            point = self._select_point(f"Chọn tọa độ cho {name}")
            target = ClickTarget(
                name=name,
                point=point,
                order=len(self.targets) + 1,
                trigger=trigger,
                enabled=True,
                delay_after_seconds=float(seconds),
            )
            target.validate()
            self.targets.append(target)
            self._normalize_orders()
            self._save_profile()
            self._log(f"Đã thêm nút {name} tại ({point.x}, {point.y}).", "ok")
        except Exception as exc:
            messagebox.showerror("Lỗi thêm nút", str(exc))

    def _selected_target_index(self) -> int | None:
        selection = self.targets_tree.selection()
        if not selection:
            messagebox.showwarning("Chưa chọn nút", "Hãy chọn một nút trong danh sách.")
            return None
        return int(selection[0])

    def _edit_selected_target(self) -> None:
        index = self._selected_target_index()
        if index is None:
            return
        try:
            target = sorted(self.targets, key=lambda item: item.order)[index]
            name = simpledialog.askstring("Sửa nút", "Tên nút:", initialvalue=target.name, parent=self)
            if not name:
                return
            seconds = simpledialog.askfloat(
                "Sửa thời gian",
                "Số giây chu kỳ/đợi:",
                initialvalue=target.delay_after_seconds,
                minvalue=0.0,
                parent=self,
            )
            if seconds is None:
                return
            if messagebox.askyesno("Tọa độ", "Chọn lại tọa độ nút này?"):
                target.point = self._select_point(f"Chọn tọa độ cho {name}")
            target.name = name
            target.delay_after_seconds = float(seconds)
            target.validate()
            self._save_profile()
            self._refresh_targets()
        except Exception as exc:
            messagebox.showerror("Lỗi sửa nút", str(exc))

    def _delete_selected_target(self) -> None:
        index = self._selected_target_index()
        if index is None:
            return
        targets = sorted(self.targets, key=lambda item: item.order)
        target = targets[index]
        if not messagebox.askyesno("Xóa nút", f"Xóa nút '{target.name}'?"):
            return
        self.targets.remove(target)
        self._normalize_orders()
        self._save_profile()
        self._log(f"Đã xóa nút {target.name}.", "ok")

    def _move_selected_target(self, direction: int) -> None:
        index = self._selected_target_index()
        if index is None:
            return
        targets = sorted(self.targets, key=lambda item: item.order)
        swap_index = index + direction
        if swap_index < 0 or swap_index >= len(targets):
            return
        targets[index].order, targets[swap_index].order = targets[swap_index].order, targets[index].order
        self._normalize_orders()
        self._save_profile()

    def _normalize_orders(self) -> None:
        for order, target in enumerate(sorted(self.targets, key=lambda item: item.order), start=1):
            target.order = order
        self._refresh_targets()

    def _test_selected_target(self) -> None:
        index = self._selected_target_index()
        if index is None:
            return
        target = sorted(self.targets, key=lambda item: item.order)[index]
        self._test_click_targets([target])

    def _test_all_targets(self) -> None:
        targets = [target for target in sorted(self.targets, key=lambda item: item.order) if target.enabled]
        if not targets:
            messagebox.showwarning("Không có nút", "Không có nút autoclick nào đang bật.")
            return
        self._test_click_targets(targets)

    def _test_click_targets(self, targets: list[ClickTarget]) -> None:
        if self.dry_run_var.get():
            for target in targets:
                self._log(f"[TEST CLICK - CHẠY THỬ] {target.order}:{target.name} tại ({target.point.x}, {target.point.y})", "click")
            return
        names = ", ".join(f"{target.order}:{target.name}" for target in targets)
        if not messagebox.askyesno("Test autoclick", f"Click các nút sau?\n{names}"):
            return
        self.withdraw()
        threading.Thread(target=self._perform_test_clicks, args=(targets,), daemon=True).start()

    def _perform_test_clicks(self, targets: list[ClickTarget]) -> None:
        try:
            time.sleep(0.4)
            for target in targets:
                point = logical_point_to_virtual_image_point(target.point)
                self._thread_log(
                    f"[TEST CLICK] {target.order}:{target.name} logical=({target.point.x}, {target.point.y}) physical=({point.x}, {point.y})"
                )
                pyautogui.moveTo(point.x, point.y, duration=0.12)
                pyautogui.click()
                time.sleep(max(0.1, min(2.0, target.delay_after_seconds)))
        except pyautogui.FailSafeException:
            self._thread_log("PyAutoGUI fail-safe: chuột đã vào góc trên bên trái, đã dừng test click.")
        except Exception as exc:
            self._thread_log(f"[LỖI TEST CLICK] {exc}")
        finally:
            self.after(0, self._restore_after_test_click)

    def _restore_after_test_click(self) -> None:
        self.deiconify()
        self.lift()

    def _request_catalog_scan(self) -> None:
        if self.browser_controller is None or self.browser_controller.stop_requested:
            messagebox.showinfo("Chưa chạy", "Hãy bấm Bắt đầu trước, đăng nhập nếu cần, rồi quét khóa học.")
            return
        self.browser_controller.request_catalog_scan()
        self._log("Đã yêu cầu quét danh sách khóa học.", "ok")

    def _request_open_next_lesson(self) -> None:
        if self.browser_controller is None or self.browser_controller.stop_requested:
            messagebox.showinfo("Chưa chạy", "Hãy bấm Bắt đầu trước, đăng nhập nếu cần, rồi mở bài cần học.")
            return
        self.browser_controller.request_open_next_lesson()
        self._log("Đã yêu cầu mở bài/khóa chưa hoàn thành tiếp theo.", "ok")

    def _catalog_thread_update(self, catalog: CourseCatalog) -> None:
        self.after(0, lambda: self._render_catalog(catalog))

    def _on_reset_today_click(self) -> None:
        if messagebox.askyesno(
            "Xác nhận Reset",
            "Bạn có chắc chắn muốn reset số giờ đã học hôm nay về 0?\n"
            "(Lưu ý: Thời gian hôm nay sẽ bắt đầu tính lại từ 0 phút / 10 giờ)",
        ):
            reset_today_study_seconds(self.logs_dir)
            self._refresh_daily_study_display()
            self._log("Đã reset số giờ học hôm nay về 0 phút.", "ok")

    def _refresh_daily_study_display(self) -> None:
        today_sec = get_today_study_seconds(self.logs_dir)
        total_sec = self.latest_catalog.completed_seconds if self.latest_catalog else 0
        self.total_learned_var.set(f"Tổng giờ đã học được: {format_duration(total_sec)}")
        self.today_learned_var.set(
            f"Đã học hôm nay: {format_duration(today_sec)} / {format_duration(self.daily_limit_seconds)}"
        )

    def _periodic_study_time_refresh(self) -> None:
        try:
            self._refresh_daily_study_display()
        except Exception:
            pass
        self.after(2000, self._periodic_study_time_refresh)

    def _study_time_thread_update(self, today_seconds: int) -> None:
        self.after(0, lambda: self._on_study_time_update(today_seconds))

    def _on_study_time_update(self, today_seconds: int) -> None:
        limit_text = format_duration(self.daily_limit_seconds)
        self.today_learned_var.set(f"Đã học hôm nay: {format_duration(today_seconds)} / {limit_text}")

    def _limit_reached_thread_update(self, today_seconds: int) -> None:
        self.after(0, lambda: self._on_limit_reached(today_seconds))

    def _on_limit_reached(self, today_seconds: int) -> None:
        limit_text = format_duration(self.daily_limit_seconds)
        self.status_var.set("ĐỦ 10 GIỜ - ĐANG THOÁT")
        self._refresh_daily_study_display()
        self._log(
            f"[GIỚI HẠN 10 GIỜ] Đã hoàn thành đủ {limit_text} countdown hôm nay! Tự động dừng Chrome và thoát app sau 3 giây...",
            "warn",
        )
        self.after(3000, self._exit_app_due_to_limit)

    def _exit_app_due_to_limit(self) -> None:
        try:
            if self.browser_controller is not None:
                self.browser_controller.stop_requested = True
        except Exception:
            pass
        try:
            self.destroy()
        except Exception:
            pass
        sys.exit(0)

    def _render_catalog(self, catalog: CourseCatalog) -> None:
        self.latest_catalog = catalog
        self.catalog_tree.delete(*self.catalog_tree.get_children())
        completed_courses = sum(1 for course in catalog.courses if course.completed)
        today_sec = get_today_study_seconds(self.logs_dir)
        today_text = format_duration(today_sec)
        limit_text = format_duration(catalog.daily_limit_seconds or self.daily_limit_seconds)
        total_learned_text = format_duration(catalog.completed_seconds)

        self.total_learned_var.set(f"Tổng giờ đã học được: {total_learned_text}")
        self.today_learned_var.set(f"Đã học hôm nay: {today_text} / {limit_text}")
        self.catalog_summary_var.set(
            f"{catalog.learner_name or 'Người học'} - {len(catalog.courses)} khóa, {completed_courses} khóa xong, "
            f"{catalog.completed_lessons}/{catalog.total_lessons} bài xong."
        )
        for course_index, course in enumerate(catalog.courses, start=1):
            course_id = f"course-{course_index}"
            progress = f"{course.progress_percent}%" if course.progress_percent is not None else ""
            status = "Hoàn thành" if course.completed else "Đang học"
            time_text = format_duration(course.completed_seconds) if course.completed_seconds else ""
            self.catalog_tree.insert(
                "",
                tk.END,
                iid=course_id,
                text=course.title,
                values=(progress, time_text, status, course.url),
                open=False,
            )
            for lesson_index, lesson in enumerate(course.lessons, start=1):
                lesson_progress = f"{lesson.progress_percent}%" if lesson.progress_percent is not None else ""
                lesson_status = "Xong" if lesson.is_complete else "Chưa xong"
                self.catalog_tree.insert(
                    course_id,
                    tk.END,
                    iid=f"{course_id}-lesson-{lesson_index}",
                    text=lesson.title,
                    values=(lesson_progress, "", lesson_status, lesson.url),
                )

    def _request_selector_check(self) -> None:
        if self.browser_controller is None or self.browser_controller.stop_requested:
            messagebox.showinfo("Chưa chạy", "Hãy bấm Bắt đầu trước, mở đúng trang học, rồi kiểm tra selector.")
            return
        self.browser_controller.request_selector_check()
        self._log("Đã yêu cầu kiểm tra selector trên tab bài học.", "ok")

    def _toggle_browser_running(self) -> None:
        if self.browser_controller is None or self.browser_controller.stop_requested:
            today_sec = get_today_study_seconds(self.logs_dir)
            if today_sec >= self.daily_limit_seconds:
                limit_text = format_duration(self.daily_limit_seconds)
                messagebox.showinfo(
                    "Đã đủ 10 giờ học",
                    f"Hôm nay bạn đã học đủ {limit_text} (tối đa theo quy định).\n"
                    "Ứng dụng sẽ tự động reset vào ngày mai.\n"
                    "(Bấm 'Reset giờ hôm nay' nếu bạn muốn bắt đầu chu kỳ mới).",
                )
                self._log(f"Đã đạt giới hạn {limit_text}/ngày hôm nay.", "warn")
                return

            self._save_profile()
            profile = self._current_profile()
            url = profile.url if profile.auto_open_url else None
            options = BrowserRunOptions(
                url=url,
                profile_dir=self.project_root / ".browser-profile",
                logs_dir=self.logs_dir,
                manual=not profile.auto_open_url,
                headless=profile.headless,
                dry_run=profile.dry_run,
                debug=profile.debug,
                poll_interval_seconds=profile.poll_interval_seconds,
                next_button_selector=profile.next_button_selector,
                next_button_text=profile.next_button_text,
                enable_log=profile.show_log,
                keep_awake=profile.keep_awake,
                safe_dom_confirmation=profile.safe_dom_confirmation,
                lesson_url_pattern=profile.lesson_url_pattern,
                auto_click_buttons=tuple(profile.auto_click_buttons),
                auto_open_next_course=profile.auto_open_next_course,
                initial_catalog=self.latest_catalog,
                daily_limit_seconds=self.daily_limit_seconds,
            )
            self.browser_controller = BrowserAutoNextController(
                options,
                status_callback=self._thread_log,
                catalog_callback=self._catalog_thread_update,
                study_time_callback=self._study_time_thread_update,
                limit_reached_callback=self._limit_reached_thread_update,
            )
            self.browser_thread = threading.Thread(target=self.browser_controller.run_forever, daemon=True)
            self.browser_thread.start()
            time.sleep(0.2)
            self.browser_controller.running = True
            self.status_var.set("ĐANG CHẠY")
            self._log("Đã khởi động chế độ trình duyệt.", "ok")
            return

        self.browser_controller.running = not self.browser_controller.running
        self.status_var.set("ĐANG CHẠY" if self.browser_controller.running else "TẠM DỪNG")
        self._log("RUNNING" if self.browser_controller.running else "PAUSED", "ok")

    def _on_close(self) -> None:
        if self.browser_controller is not None:
            self.browser_controller.stop_requested = True
        try:
            self.destroy()
        except Exception:
            pass


def run_gui(
    *,
    config_path: Path,
    logs_dir: Path,
    debug: bool = False,
    dry_run: bool = False,
    tesseract_cmd: str | None = None,
) -> None:
    enable_windows_dpi_awareness()
    pyautogui.FAILSAFE = True
    logging.info("Starting browser-only GUI")
    app = AutoNextGui(
        config_path=config_path,
        logs_dir=logs_dir,
        debug=debug,
        dry_run=dry_run,
        tesseract_cmd=tesseract_cmd,
    )
    app.mainloop()
