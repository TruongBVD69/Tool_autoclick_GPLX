from __future__ import annotations

import logging
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk

import pyautogui
import pytesseract
from PIL import ImageTk

from config import AppConfig, ClickTarget, Point, Rect, config_exists, load_config, save_config
from controller import AutoNextController
from screen_capture import (
    capture_region,
    capture_virtual_screen_pil,
    enable_windows_dpi_awareness,
    logical_point_to_virtual_image_point,
    region_to_virtual_image_crop_box,
    save_image,
    virtual_screen_bounds,
)
from timer_reader import TimerReadError, read_timer


class RegionSelector(tk.Toplevel):
    def __init__(self, parent: tk.Tk, title: str) -> None:
        super().__init__(parent)
        self.result: Rect | None = None
        self.bounds = virtual_screen_bounds()
        self.start_x = 0
        self.start_y = 0
        self.rect_id: int | None = None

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
        self.canvas.create_text(
            18,
            18,
            text="Keo chuot de chon vung, nha chuot de xac nhan. Esc de huy.",
            anchor=tk.NW,
            fill="white",
            font=("Segoe UI", 15, "bold"),
        )
        self.canvas.create_text(
            20,
            20,
            text="Keo chuot de chon vung, nha chuot de xac nhan. Esc de huy.",
            anchor=tk.NW,
            fill="black",
            font=("Segoe UI", 15, "bold"),
        )

        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Return>", self._confirm)
        self.bind("<Escape>", self._cancel)

    def _on_press(self, event) -> None:
        self.start_x = int(event.x)
        self.start_y = int(event.y)
        if self.rect_id is not None:
            self.canvas.delete(self.rect_id)
        self.rect_id = self.canvas.create_rectangle(
            self.start_x,
            self.start_y,
            self.start_x,
            self.start_y,
            outline="#00ff66",
            width=3,
        )

    def _on_drag(self, event) -> None:
        if self.rect_id is None:
            return
        self.canvas.coords(self.rect_id, self.start_x, self.start_y, int(event.x), int(event.y))

    def _on_release(self, event) -> None:
        self._set_result_from_canvas_points(self.start_x, self.start_y, int(event.x), int(event.y))
        self._confirm()

    def _set_result_from_canvas_points(self, x1: int, y1: int, x2: int, y2: int) -> None:
        self.result = Rect(
            left=self.bounds.left + min(x1, x2),
            top=self.bounds.top + min(y1, y2),
            width=abs(x2 - x1),
            height=abs(y2 - y1),
        )

    def _confirm(self, _event=None) -> None:
        if self.result is None:
            return
        try:
            self.result.validate("selected_region")
        except ValueError:
            messagebox.showerror("Vung khong hop le", "Hay keo mot vung co kich thuoc lon hon.")
            return
        self.destroy()

    def _cancel(self, _event=None) -> None:
        self.result = None
        self.destroy()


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
        text = "Click vao tam nut can auto-click. Esc de huy."
        self.canvas.create_text(18, 18, text=text, anchor=tk.NW, fill="white", font=("Segoe UI", 15, "bold"))
        self.canvas.create_text(20, 20, text=text, anchor=tk.NW, fill="black", font=("Segoe UI", 15, "bold"))

        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Escape>", self._cancel)

    def _on_release(self, event) -> None:
        self.result = Point(
            x=self.bounds.left + int(event.x),
            y=self.bounds.top + int(event.y),
        )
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
        self.title("Auto Next Page")
        self.geometry("900x620")
        self.minsize(820, 560)

        self.config_path = config_path
        self.logs_dir = logs_dir
        self.config_data: AppConfig | None = load_config(config_path) if config_exists(config_path) else None
        self.controller: AutoNextController | None = None
        self.controller_thread: threading.Thread | None = None

        self.status_var = tk.StringVar(value="PAUSED")
        self.timer_region_var = tk.StringVar(value="")
        self.page_region_var = tk.StringVar(value="")
        self.tesseract_var = tk.StringVar(value="")
        self.ocr_backend_var = tk.StringVar(value="hybrid")
        self.debug_var = tk.BooleanVar(value=debug)
        self.dry_run_var = tk.BooleanVar(value=dry_run)
        self.enable_log_var = tk.BooleanVar(value=True)

        if tesseract_cmd:
            self.tesseract_var.set(tesseract_cmd)
        elif self.config_data is not None and self.config_data.tesseract_cmd:
            self.tesseract_var.set(self.config_data.tesseract_cmd)
        if self.config_data is not None:
            self.ocr_backend_var.set(self.config_data.ocr_backend)
            self.enable_log_var.set(self.config_data.enable_log)

        self._build_ui()
        self._refresh_view()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self) -> None:
        root = ttk.Frame(self, padding=12)
        root.pack(fill=tk.BOTH, expand=True)

        header = ttk.Frame(root)
        header.pack(fill=tk.X)
        ttk.Label(header, text="Auto Next Page", font=("Segoe UI", 16, "bold")).pack(side=tk.LEFT)
        ttk.Label(header, textvariable=self.status_var, font=("Segoe UI", 12, "bold")).pack(side=tk.RIGHT)

        settings = ttk.LabelFrame(root, text="Cau hinh nhan dang", padding=10)
        settings.pack(fill=tk.X, pady=(12, 8))
        settings.columnconfigure(1, weight=1)

        ttk.Button(settings, text="Chon vung theo doi thoi gian", command=self._select_timer_region).grid(
            row=0, column=0, sticky="ew", padx=(0, 8), pady=4
        )
        ttk.Label(settings, textvariable=self.timer_region_var).grid(row=0, column=1, sticky="w", pady=4)
        ttk.Button(settings, text="Test OCR vung nay", command=self._test_ocr).grid(
            row=0, column=2, sticky="ew", padx=(8, 0), pady=4
        )

        ttk.Button(settings, text="Chon vung xac nhan doi trang", command=self._select_page_change_region).grid(
            row=1, column=0, sticky="ew", padx=(0, 8), pady=4
        )
        ttk.Label(settings, textvariable=self.page_region_var).grid(row=1, column=1, sticky="w", pady=4)

        ttk.Label(settings, text="Tesseract").grid(row=2, column=0, sticky="w", padx=(0, 8), pady=4)
        ttk.Entry(settings, textvariable=self.tesseract_var).grid(row=2, column=1, sticky="ew", pady=4)

        ttk.Label(settings, text="OCR backend").grid(row=3, column=0, sticky="w", padx=(0, 8), pady=4)
        ttk.Combobox(
            settings,
            textvariable=self.ocr_backend_var,
            values=("hybrid", "opencv", "tesseract"),
            state="readonly",
            width=14,
        ).grid(row=3, column=1, sticky="w", pady=4)

        options = ttk.Frame(settings)
        options.grid(row=4, column=1, sticky="w", pady=4)
        ttk.Checkbutton(options, text="Debug", variable=self.debug_var, command=self._save_current_config).pack(side=tk.LEFT)
        ttk.Checkbutton(options, text="Dry-run", variable=self.dry_run_var).pack(side=tk.LEFT, padx=(12, 0))
        ttk.Checkbutton(options, text="Enable log", variable=self.enable_log_var, command=self._save_current_config).pack(side=tk.LEFT, padx=(12, 0))

        buttons_frame = ttk.LabelFrame(root, text="Nut auto-click", padding=10)
        buttons_frame.pack(fill=tk.BOTH, expand=True, pady=8)
        buttons_frame.columnconfigure(0, weight=1)
        buttons_frame.rowconfigure(0, weight=1)

        self.targets_tree = ttk.Treeview(
            buttons_frame,
            columns=("order", "name", "trigger", "x", "y", "enabled", "delay"),
            show="headings",
            height=8,
        )
        for column, label, width in (
            ("order", "Thu tu", 70),
            ("name", "Ten nut", 180),
            ("trigger", "Event trigger", 120),
            ("x", "X", 80),
            ("y", "Y", 80),
            ("enabled", "Bat", 70),
            ("delay", "Delay sau click", 120),
        ):
            self.targets_tree.heading(column, text=label)
            self.targets_tree.column(column, width=width, anchor=tk.CENTER if column != "name" else tk.W)
        self.targets_tree.grid(row=0, column=0, sticky="nsew")

        scrollbar = ttk.Scrollbar(buttons_frame, orient=tk.VERTICAL, command=self.targets_tree.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.targets_tree.configure(yscrollcommand=scrollbar.set)

        target_actions = ttk.Frame(buttons_frame)
        target_actions.grid(row=1, column=0, sticky="w", pady=(8, 0))
        ttk.Button(target_actions, text="Tao nut auto-click", command=self._add_click_target).pack(side=tk.LEFT)
        ttk.Button(target_actions, text="Sua nut", command=self._edit_selected_target).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(target_actions, text="Xoa nut", command=self._delete_selected_target).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(target_actions, text="Len", command=lambda: self._move_selected_target(-1)).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(target_actions, text="Xuong", command=lambda: self._move_selected_target(1)).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(target_actions, text="Test nut da chon", command=self._test_selected_target).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(target_actions, text="Test theo thu tu", command=self._test_all_targets).pack(side=tk.LEFT, padx=(8, 0))

        controls = ttk.Frame(root)
        controls.pack(fill=tk.X, pady=(8, 0))
        ttk.Button(controls, text="Bat dau / Tam dung (F8)", command=self._toggle_running).pack(side=tk.LEFT)
        ttk.Button(controls, text="Dung va thoat (Esc)", command=self._on_close).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(controls, text="Luu cau hinh", command=self._save_current_config).pack(side=tk.LEFT, padx=(8, 0))

        log_frame = ttk.LabelFrame(root, text="Trang thai", padding=8)
        log_frame.pack(fill=tk.BOTH, expand=False, pady=(8, 0))
        self.log_text = tk.Text(log_frame, height=8, wrap=tk.WORD)
        self.log_text.pack(fill=tk.BOTH, expand=True)

    def _refresh_view(self) -> None:
        config = self.config_data
        if config is None:
            self.timer_region_var.set("Chua chon")
            self.page_region_var.set("Chua chon")
            targets: list[ClickTarget] = []
        else:
            self.timer_region_var.set(self._format_rect(config.timer_region))
            self.page_region_var.set(self._format_rect(config.normalized_page_change_region()))
            self.debug_var.set(config.debug_save_preprocessed)
            if config.tesseract_cmd:
                self.tesseract_var.set(config.tesseract_cmd)
            self.ocr_backend_var.set(config.ocr_backend)
            self.enable_log_var.set(config.enable_log)
            targets = sorted(config.auto_click_buttons, key=lambda target: target.order)

        self.targets_tree.delete(*self.targets_tree.get_children())
        for index, target in enumerate(targets):
            self.targets_tree.insert(
                "",
                tk.END,
                iid=str(index),
                values=(
                    target.order,
                    target.name,
                    target.trigger,
                    target.point.x,
                    target.point.y,
                    "Yes" if target.enabled else "No",
                    f"{target.delay_after_seconds:.1f}s",
                ),
            )

    def _format_rect(self, rect: Rect) -> str:
        return f"left={rect.left}, top={rect.top}, width={rect.width}, height={rect.height}"

    def _log(self, message: str) -> None:
        self.log_text.insert(tk.END, message + "\n")
        self.log_text.see(tk.END)
        if "RUNNING" in message:
            self.status_var.set("RUNNING")
        elif "PAUSED" in message:
            self.status_var.set("PAUSED")

    def _thread_log(self, message: str) -> None:
        self.after(0, lambda: self._log(message))

    def _capture_mouse_after_delay(self, label: str) -> Point:
        self.withdraw()
        selector = PointSelector(self, label)
        self.wait_window(selector)
        self.deiconify()
        self.lift()
        if selector.result is None:
            raise ValueError("Da huy chon toa do nut.")
        return selector.result

    def _select_rect(self, title: str) -> Rect:
        self.withdraw()
        selector = RegionSelector(self, title)
        self.wait_window(selector)
        self.deiconify()
        self.lift()
        if selector.result is None:
            raise ValueError("Da huy chon vung.")
        selector.result.validate(title)
        return selector.result

    def _ensure_config(self, timer_region: Rect | None = None) -> AppConfig:
        if self.config_data is not None:
            return self.config_data
        if timer_region is None:
            raise ValueError("Can chon vung theo doi thoi gian truoc.")
        self.config_data = AppConfig(timer_region=timer_region)
        return self.config_data

    def _select_timer_region(self) -> None:
        try:
            rect = self._select_rect("Vung bo dem 3 vong tron")
            config = self._ensure_config(rect)
            config.timer_region = rect
            if config.page_change_region is None:
                config.page_change_region = rect
            preview = capture_region(rect)
            save_image(self.logs_dir / "gui-timer-region.png", preview)
            self._save_current_config()
            self._log(f"Da chon vung theo doi thoi gian: {self._format_rect(rect)}")
        except Exception as exc:
            messagebox.showerror("Loi chon vung", str(exc))

    def _test_ocr(self) -> None:
        try:
            config = self._ensure_config()
            if self.tesseract_var.get().strip():
                pytesseract.pytesseract.tesseract_cmd = self.tesseract_var.get().strip()
            image = capture_region(config.timer_region)
            save_image(self.logs_dir / "gui-test-ocr-region.png", image)
            full = capture_virtual_screen_pil()
            crop_box = region_to_virtual_image_crop_box(
                config.timer_region,
                (full.width, full.height),
                virtual_screen_bounds(),
            )
            self._log(
                f"[TEST OCR] region={self._format_rect(config.timer_region)}, "
                f"virtual_image={full.width}x{full.height}, crop_box={crop_box}"
            )
            value = read_timer(
                image,
                whitelist=config.ocr_digit_whitelist,
                debug_dir=self.logs_dir / "debug",
                save_debug=True,
                backend=self.ocr_backend_var.get(),
            )
            self._log(f"[TEST OCR] {value}")
            messagebox.showinfo("Test OCR", f"Doc duoc: {value}")
        except TimerReadError as exc:
            self._log(f"[TEST OCR ERROR] {exc}")
            messagebox.showerror("Test OCR loi", f"OCR loi: {exc}\nDa luu anh vao logs.")
        except Exception as exc:
            messagebox.showerror("Test OCR loi", str(exc))

    def _select_page_change_region(self) -> None:
        try:
            config = self._ensure_config()
            config.page_change_region = self._select_rect("Vung xac nhan doi trang")
            self._save_current_config()
            self._log(f"Da chon vung xac nhan doi trang: {self._format_rect(config.page_change_region)}")
        except Exception as exc:
            messagebox.showerror("Loi chon vung", str(exc))

    def _add_click_target(self) -> None:
        try:
            config = self._ensure_config()
            name = simpledialog.askstring("Tao nut auto-click", "Ten nut:", initialvalue="Trang sau", parent=self)
            if not name:
                return
            default_order = len(config.auto_click_buttons) + 1
            order = simpledialog.askinteger("Thu tu click", "Thu tu click:", initialvalue=default_order, minvalue=1, parent=self)
            if order is None:
                return
            trigger = simpledialog.askstring(
                "Event trigger",
                "Trigger hien ho tro: timer_zero",
                initialvalue="timer_zero",
                parent=self,
            )
            if not trigger:
                return
            point = self._capture_mouse_after_delay(f"tam nut '{name}'")
            target = ClickTarget(name=name, point=point, order=order, trigger=trigger.strip())
            target.validate()
            config.auto_click_buttons.append(target)
            self._normalize_orders()
            self._save_current_config()
            self._log(f"Da tao nut auto-click: {name} tai ({point.x}, {point.y}).")
        except Exception as exc:
            messagebox.showerror("Loi tao nut", str(exc))

    def _selected_target_index(self) -> int | None:
        selection = self.targets_tree.selection()
        if not selection:
            messagebox.showwarning("Chua chon nut", "Hay chon mot nut auto-click trong danh sach.")
            return None
        return int(selection[0])

    def _edit_selected_target(self) -> None:
        try:
            config = self._ensure_config()
            index = self._selected_target_index()
            if index is None:
                return
            targets = sorted(config.auto_click_buttons, key=lambda target: target.order)
            target = targets[index]
            name = simpledialog.askstring("Sua nut", "Ten nut:", initialvalue=target.name, parent=self)
            if not name:
                return
            order = simpledialog.askinteger("Sua nut", "Thu tu click:", initialvalue=target.order, minvalue=1, parent=self)
            if order is None:
                return
            trigger = simpledialog.askstring("Sua nut", "Event trigger:", initialvalue=target.trigger, parent=self)
            if not trigger:
                return
            delay = simpledialog.askfloat(
                "Sua nut",
                "Delay sau click (giay):",
                initialvalue=target.delay_after_seconds,
                minvalue=0.0,
                parent=self,
            )
            if delay is None:
                return
            if messagebox.askyesno("Cap nhat toa do", "Chon lai toa do nut nay?"):
                target.point = self._capture_mouse_after_delay(f"tam nut '{name}'")
            target.name = name
            target.order = order
            target.trigger = trigger.strip()
            target.delay_after_seconds = delay
            target.validate()
            self._normalize_orders()
            self._save_current_config()
            self._log(f"Da sua nut auto-click: {name} tai ({target.point.x}, {target.point.y}).")
        except Exception as exc:
            messagebox.showerror("Loi sua nut", str(exc))

    def _delete_selected_target(self) -> None:
        config = self.config_data
        if config is None:
            return
        index = self._selected_target_index()
        if index is None:
            return
        targets = sorted(config.auto_click_buttons, key=lambda target: target.order)
        target = targets[index]
        if not messagebox.askyesno("Xoa nut", f"Xoa nut '{target.name}'?"):
            return
        config.auto_click_buttons.remove(target)
        self._normalize_orders()
        self._save_current_config()
        self._log(f"Da xoa nut auto-click: {target.name}.")

    def _move_selected_target(self, direction: int) -> None:
        config = self.config_data
        if config is None:
            return
        index = self._selected_target_index()
        if index is None:
            return
        targets = sorted(config.auto_click_buttons, key=lambda target: target.order)
        swap_index = index + direction
        if swap_index < 0 or swap_index >= len(targets):
            return
        targets[index].order, targets[swap_index].order = targets[swap_index].order, targets[index].order
        self._normalize_orders()
        self._save_current_config()

    def _test_selected_target(self) -> None:
        config = self.config_data
        if config is None:
            return
        index = self._selected_target_index()
        if index is None:
            return
        targets = sorted(config.auto_click_buttons, key=lambda target: target.order)
        self._test_click_targets([targets[index]])

    def _test_all_targets(self) -> None:
        config = self.config_data
        if config is None:
            return
        targets = [
            target
            for target in sorted(config.auto_click_buttons, key=lambda item: item.order)
            if target.enabled
        ]
        if not targets:
            messagebox.showwarning("Khong co nut", "Khong co nut auto-click nao dang bat.")
            return
        self._test_click_targets(targets)

    def _test_click_targets(self, targets: list[ClickTarget]) -> None:
        names = ", ".join(f"{target.order}:{target.name}" for target in targets)
        dry_run = bool(self.dry_run_var.get())
        if dry_run:
            for target in targets:
                self._log(
                    f"[TEST CLICK DRY-RUN] {target.order}:{target.name} tai ({target.point.x}, {target.point.y})"
                )
            return

        if not messagebox.askyesno("Test auto-click", f"Click that cac nut sau?\n{names}"):
            return

        self.withdraw()
        thread = threading.Thread(target=self._perform_test_clicks, args=(targets,), daemon=True)
        thread.start()

    def _perform_test_clicks(self, targets: list[ClickTarget]) -> None:
        try:
            time.sleep(0.5)
            for target in targets:
                click_point = logical_point_to_virtual_image_point(target.point)
                self._thread_log(
                    f"[TEST CLICK] Dang click {target.order}:{target.name} logical=({target.point.x}, {target.point.y}) physical=({click_point.x}, {click_point.y})"
                )
                pyautogui.moveTo(click_point.x, click_point.y, duration=0.15)
                time.sleep(0.15)
                pyautogui.mouseDown()
                time.sleep(0.08)
                pyautogui.mouseUp()
                position = pyautogui.position()
                self._thread_log(
                    f"[TEST CLICK] Da click {target.order}:{target.name}; chuot hien tai ({int(position.x)}, {int(position.y)})"
                )
                if target.delay_after_seconds > 0:
                    time.sleep(target.delay_after_seconds)
        except pyautogui.FailSafeException:
            self._thread_log("PyAutoGUI fail-safe: chuot da vao goc tren ben trai. Dung test click.")
        except Exception as exc:
            self._thread_log(f"[TEST CLICK ERROR] {exc}")
        finally:
            self.after(0, self._restore_after_test_click)

    def _restore_after_test_click(self) -> None:
        self.deiconify()
        self.lift()

    def _normalize_orders(self) -> None:
        if self.config_data is None:
            return
        for order, target in enumerate(sorted(self.config_data.auto_click_buttons, key=lambda item: item.order), start=1):
            target.order = order

    def _save_current_config(self) -> None:
        if self.config_data is None:
            return
        self.config_data.tesseract_cmd = self.tesseract_var.get().strip() or None
        self.config_data.ocr_backend = self.ocr_backend_var.get()
        self.config_data.enable_log = bool(self.enable_log_var.get())
        self.config_data.debug_save_preprocessed = bool(self.debug_var.get())
        save_config(self.config_data, self.config_path)
        self._refresh_view()

    def _toggle_running(self) -> None:
        if self.controller is None or self.controller.stop_event.is_set():
            if self.config_data is None:
                messagebox.showwarning("Thieu cau hinh", "Hay chon vung theo doi thoi gian truoc.")
                return
            if not self.config_data.auto_click_buttons:
                messagebox.showwarning("Thieu nut auto-click", "Hay tao it nhat mot nut auto-click.")
                return
            self._save_current_config()
            if self.config_data.tesseract_cmd:
                pytesseract.pytesseract.tesseract_cmd = self.config_data.tesseract_cmd
            self.controller = AutoNextController(
                self.config_data,
                logs_dir=self.logs_dir,
                debug=bool(self.debug_var.get()),
                dry_run=bool(self.dry_run_var.get()),
                status_callback=self._thread_log,
            )
            self.controller_thread = threading.Thread(target=self.controller.run_forever, daemon=True)
            self.controller_thread.start()
            time.sleep(0.2)
            self.controller.set_running(True)
            return

        self.controller.toggle_running()

    def _on_close(self) -> None:
        if self.controller is not None:
            self.controller.stop()
        self.destroy()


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
    logging.info("Starting GUI")
    app = AutoNextGui(
        config_path=config_path,
        logs_dir=logs_dir,
        debug=debug,
        dry_run=dry_run,
        tesseract_cmd=tesseract_cmd,
    )
    app.mainloop()
