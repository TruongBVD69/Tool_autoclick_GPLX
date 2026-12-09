from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
from typing import Callable

from app_style import FONT, LIGHT_THEME, ThemeTokens


def rounded_rect_points(x1: float, y1: float, x2: float, y2: float, radius: float) -> list[float]:
    """Build smooth spline control points for a rounded rectangle."""
    w = max(0.0, x2 - x1)
    h = max(0.0, y2 - y1)
    r = max(0.0, min(radius, w / 2.0, h / 2.0))
    if r <= 0.5:
        return [x1, y1, x2, y1, x2, y2, x1, y2]
    return [
        x1 + r, y1,
        x1 + r, y1,
        x2 - r, y1,
        x2 - r, y1,
        x2, y1,
        x2, y1 + r,
        x2, y1 + r,
        x2, y2 - r,
        x2, y2 - r,
        x2, y2,
        x2 - r, y2,
        x2 - r, y2,
        x1 + r, y2,
        x1 + r, y2,
        x1, y2,
        x1, y2 - r,
        x1, y2 - r,
        x1, y1 + r,
        x1, y1 + r,
        x1, y1,
    ]


def draw_rounded_rect(
    canvas: tk.Canvas,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    radius: float,
    *,
    fill: str,
    outline: str = "",
    width: float = 1.0,
    tags: str | tuple[str, ...] = (),
) -> int:
    """Draw a smooth rounded rectangle polygon on a Tk Canvas."""
    points = rounded_rect_points(x1, y1, x2, y2, radius)
    use_smooth = len(points) > 8
    return canvas.create_polygon(
        points,
        smooth=use_smooth,
        splinesteps=24 if use_smooth else 1,
        fill=fill,
        outline=outline if outline else fill,
        width=width if outline else 0,
        tags=tags,
    )


class RoundedSurface(tk.Canvas):
    """Rounded elevated panel hosting a child Frame (`body`) with clean borders."""

    def __init__(
        self,
        master: tk.Misc,
        *,
        theme: ThemeTokens = LIGHT_THEME,
        radius: int = 14,
        padding: tuple[int, int] | tuple[int, int, int, int] = (16, 14),
        bg_token: str = "bg_surface",
        outer_bg_token: str = "bg_app",
        border_token: str | None = "border_subtle",
        shadow: bool = True,
        fixed_width: int | None = None,
    ) -> None:
        self._theme = theme
        self._radius = radius
        self._bg_token = bg_token
        self._outer_bg_token = outer_bg_token
        self._border_token = border_token
        self._shadow = shadow
        self._fixed_width = fixed_width
        if len(padding) == 2:
            px, py = padding
            self._pad = (px, py, px, py)
        else:
            self._pad = padding  # left, top, right, bottom

        canvas_kw: dict[str, object] = {
            "highlightthickness": 0,
            "bd": 0,
            "background": getattr(theme, outer_bg_token),
            "height": 40,
        }
        if fixed_width is not None:
            canvas_kw["width"] = fixed_width
        super().__init__(master, **canvas_kw)
        self.body = tk.Frame(self, background=getattr(theme, bg_token), bd=0, highlightthickness=0)
        self._window_id = self.create_window(self._pad[0], self._pad[1], window=self.body, anchor="nw")
        self._last_size = (0, 0)
        self._sync_scheduled = False

        self.bind("<Configure>", self._on_canvas_configure)
        self.body.bind("<Configure>", self._on_body_configure)

    def apply_theme(self, theme: ThemeTokens) -> None:
        self._theme = theme
        self.configure(background=getattr(theme, self._outer_bg_token))
        self.body.configure(background=getattr(theme, self._bg_token))
        self._redraw()

    def _on_body_configure(self, _event: tk.Event) -> None:
        if not self._sync_scheduled:
            self._sync_scheduled = True
            self.after_idle(self._sync_height)

    def _sync_height(self) -> None:
        self._sync_scheduled = False
        if not self.winfo_exists():
            return
        req_h = self.body.winfo_reqheight()
        extra_shadow = 2 if self._shadow else 0
        target_h = max(24, req_h + self._pad[1] + self._pad[3] + extra_shadow)
        if abs(int(float(self.cget("height"))) - target_h) > 0:
            super().configure(height=target_h)
            self._redraw()

    def _on_canvas_configure(self, event: tk.Event) -> None:
        width = event.width
        height = event.height
        if width < 4 or height < 4:
            return
        inner_w = max(1, width - self._pad[0] - self._pad[2])
        self.itemconfigure(self._window_id, width=inner_w)
        if (width, height) != self._last_size:
            self._last_size = (width, height)
            self._redraw()

    def _redraw(self) -> None:
        w = self.winfo_width()
        h = self.winfo_height()
        if w < 4 or h < 4:
            return
        self.delete("surface")
        fill = getattr(self._theme, self._bg_token)
        border = getattr(self._theme, self._border_token) if self._border_token else ""
        bottom_offset = 3 if self._shadow else 1
        if self._shadow and not self._theme.is_dark:
            draw_rounded_rect(
                self, 1, 3, w - 1, h - 1, self._radius,
                fill=self._theme.shadow_color, outline="", tags="surface",
            )
        draw_rounded_rect(
            self, 1, 1, w - 2, h - bottom_offset, self._radius,
            fill=fill, outline=border, width=1, tags="surface",
        )
        self.tag_lower("surface")


class PillButton(tk.Canvas):
    """Smooth rounded desktop button with hover, press, focus ring, and disabled states."""

    def __init__(
        self,
        master: tk.Misc,
        *,
        text: str = "",
        command: Callable[[], None] | None = None,
        variant: str = "secondary",
        theme: ThemeTokens = LIGHT_THEME,
        outer_bg_token: str = "bg_surface",
        padx: int = 14,
        pady: int = 7,
        radius: int = 9,
        min_width: int = 0,
        font_size: int = 9,
        bold: bool = True,
        state: str = "normal",
    ) -> None:
        self._text = text
        self._command = command
        self._variant = variant
        self._theme = theme
        self._outer_bg_token = outer_bg_token
        self._padx = padx
        self._pady = pady
        self._radius = radius
        self._min_width = min_width
        self._font = tkfont.Font(family=FONT, size=font_size, weight="bold" if bold else "normal")
        self._state = state
        self._hovered = False
        self._pressed = False
        self._focused = False

        w, h = self._measure()
        super().__init__(
            master,
            width=w,
            height=h,
            highlightthickness=0,
            bd=0,
            takefocus=1 if state != "disabled" else 0,
            background=getattr(theme, outer_bg_token),
            cursor="hand2" if state != "disabled" else "",
        )
        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<FocusIn>", self._on_focus_in)
        self.bind("<FocusOut>", self._on_focus_out)
        self.bind("<Return>", self._on_key_activate)
        self.bind("<space>", self._on_key_activate)
        self._redraw()

    def _measure(self) -> tuple[int, int]:
        text_w = self._font.measure(self._text) if self._text else 0
        line_h = self._font.metrics("linespace")
        w = max(self._min_width, text_w + self._padx * 2 + 4)
        h = max(28, line_h + self._pady * 2 + 2)
        return w, h

    def _colors(self) -> tuple[str, str, str]:
        t = self._theme
        if self._state == "disabled":
            if self._variant == "primary":
                return t.accent_disabled_bg, "", t.accent_disabled_fg
            if self._variant in ("ghost", "danger_ghost"):
                return getattr(t, self._outer_bg_token), "", t.btn_disabled_fg
            return t.btn_disabled_bg, t.border_subtle, t.btn_disabled_fg

        if self._variant == "primary":
            bg = t.accent_pressed if self._pressed else (t.accent_hover if self._hovered else t.accent)
            return bg, "", t.on_accent
        if self._variant == "hero":
            bg = t.bg_header_btn_hover if (self._hovered or self._pressed) else t.bg_header_btn
            return bg, t.bg_header_btn_border, t.text_on_header
        if self._variant == "danger":
            bg = t.danger_hover if (self._hovered or self._pressed) else t.danger_soft
            fg = "#FFFFFF" if (self._hovered or self._pressed) else t.danger_fg
            border = "" if (self._hovered or self._pressed) else t.danger_soft
            return bg, border, fg
        if self._variant == "danger_ghost":
            bg = t.danger_soft if (self._hovered or self._pressed) else getattr(t, self._outer_bg_token)
            return bg, "", t.danger_fg
        if self._variant == "subtle":
            bg = t.accent_soft if (self._hovered or self._pressed) else t.bg_surface_subtle
            fg = t.accent_soft_fg if (self._hovered or self._pressed) else t.text_primary
            return bg, t.border_subtle, fg
        if self._variant == "ghost":
            bg = t.bg_surface_subtle if (self._hovered or self._pressed) else getattr(t, self._outer_bg_token)
            return bg, "", t.text_secondary
        # secondary
        bg = t.btn_secondary_hover if (self._hovered or self._pressed) else t.btn_secondary_bg
        return bg, t.btn_secondary_border, t.btn_secondary_fg

    def _redraw(self) -> None:
        if not self.winfo_exists():
            return
        self.delete("all")
        w = max(self.winfo_width(), int(float(super().cget("width"))))
        h = max(self.winfo_height(), int(float(super().cget("height"))))
        bg, border, fg = self._colors()
        if self._focused and self._state != "disabled":
            draw_rounded_rect(
                self, 1, 1, w - 1, h - 1, self._radius + 1,
                fill="", outline=self._theme.border_focus, width=2,
            )
        offset = 1 if self._pressed and self._state != "disabled" else 0
        draw_rounded_rect(
            self, 2, 2 + offset, w - 2, h - 2 + offset, self._radius,
            fill=bg, outline=border, width=1 if border else 0,
        )
        self.create_text(w / 2, h / 2 + offset, text=self._text, fill=fg, font=self._font)

    def apply_theme(self, theme: ThemeTokens) -> None:
        self._theme = theme
        super().configure(background=getattr(theme, self._outer_bg_token))
        self._redraw()

    def instate(self, statespec: tuple[str, ...]) -> bool:
        return self._state in statespec

    def configure(self, cnf=None, **kw):  # type: ignore[override]
        if cnf:
            kw.update(cnf)
        resize = False
        if "text" in kw:
            self._text = str(kw.pop("text"))
            resize = True
        if "command" in kw:
            self._command = kw.pop("command")
        if "variant" in kw:
            self._variant = str(kw.pop("variant"))
        if "state" in kw:
            self._state = str(kw.pop("state"))
            if self._state == "disabled":
                self._hovered = False
                self._pressed = False
            super().configure(
                takefocus=1 if self._state != "disabled" else 0,
                cursor="hand2" if self._state != "disabled" else "",
            )
        if kw:
            super().configure(**kw)
        if resize:
            w, h = self._measure()
            super().configure(width=w, height=h)
        self._redraw()

    config = configure

    def cget(self, key: str):  # type: ignore[override]
        if key == "text":
            return self._text
        if key == "state":
            return self._state
        return super().cget(key)

    def __getitem__(self, key: str):
        return self.cget(key)

    def __setitem__(self, key: str, value) -> None:
        self.configure(**{key: value})

    def _on_enter(self, _e: tk.Event) -> None:
        if self._state != "disabled":
            self._hovered = True
            self._redraw()

    def _on_leave(self, _e: tk.Event) -> None:
        self._hovered = False
        self._pressed = False
        self._redraw()

    def _on_press(self, _e: tk.Event) -> None:
        if self._state != "disabled":
            self._pressed = True
            self.focus_set()
            self._redraw()

    def _on_release(self, event: tk.Event) -> None:
        was_pressed = self._pressed
        self._pressed = False
        self._redraw()
        if was_pressed and self._state != "disabled":
            if 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height():
                if self._command:
                    self._command()

    def _on_focus_in(self, _e: tk.Event) -> None:
        self._focused = True
        self._redraw()

    def _on_focus_out(self, _e: tk.Event) -> None:
        self._focused = False
        self._redraw()

    def _on_key_activate(self, _e: tk.Event) -> None:
        if self._state != "disabled" and self._command:
            self._command()


class SegmentedControl(tk.Canvas):
    """One-click segmented pill selector for discrete numeric/string options."""

    def __init__(
        self,
        master: tk.Misc,
        *,
        options: tuple[str, ...],
        variable: tk.StringVar,
        command: Callable[[str], None] | None = None,
        theme: ThemeTokens = LIGHT_THEME,
        outer_bg_token: str = "bg_surface",
        segment_width: int = 34,
        height: int = 34,
    ) -> None:
        self._items = options
        self._variable = variable
        self._command = command
        self._theme = theme
        self._outer_bg_token = outer_bg_token
        self._seg_w = segment_width
        self._height = height
        self._state = "normal"
        self._hover_index: int | None = None
        self._focused = False
        self._font = tkfont.Font(family=FONT, size=9, weight="bold")

        total_w = len(options) * segment_width + 6
        super().__init__(
            master,
            width=total_w,
            height=height,
            highlightthickness=0,
            bd=0,
            takefocus=1,
            background=getattr(theme, outer_bg_token),
            cursor="hand2",
        )
        self._trace = self._variable.trace_add("write", lambda *_: self._redraw())
        self.bind("<Destroy>", self._on_destroy)
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)
        self.bind("<FocusIn>", lambda _e: self._set_focus(True))
        self.bind("<FocusOut>", lambda _e: self._set_focus(False))
        self.bind("<Left>", lambda _e: self._step(-1))
        self.bind("<Right>", lambda _e: self._step(1))
        self._redraw()

    def _on_destroy(self, event: tk.Event) -> None:
        if event.widget is self:
            try:
                self._variable.trace_remove("write", self._trace)
            except tk.TclError:
                pass

    def _set_focus(self, focused: bool) -> None:
        self._focused = focused
        self._redraw()

    def _step(self, delta: int) -> None:
        if self._state == "disabled":
            return
        current = self._variable.get()
        idx = self._items.index(current) if current in self._items else 0
        nxt = self._items[max(0, min(len(self._items) - 1, idx + delta))]
        if nxt != current:
            self._variable.set(nxt)
            if self._command:
                self._command(nxt)

    def _index_at(self, x: int) -> int | None:
        idx = (x - 3) // self._seg_w
        return idx if 0 <= idx < len(self._items) else None

    def _on_motion(self, event: tk.Event) -> None:
        if self._state == "disabled":
            return
        idx = self._index_at(event.x)
        if idx != self._hover_index:
            self._hover_index = idx
            self._redraw()

    def _on_leave(self, _e: tk.Event) -> None:
        self._hover_index = None
        self._redraw()

    def _on_click(self, event: tk.Event) -> None:
        if self._state == "disabled":
            return
        self.focus_set()
        idx = self._index_at(event.x)
        if idx is None:
            return
        chosen = self._items[idx]
        if chosen != self._variable.get():
            self._variable.set(chosen)
            if self._command:
                self._command(chosen)

    def apply_theme(self, theme: ThemeTokens) -> None:
        self._theme = theme
        super().configure(background=getattr(theme, self._outer_bg_token))
        self._redraw()

    def configure(self, cnf=None, **kw):  # type: ignore[override]
        if cnf:
            kw.update(cnf)
        if "state" in kw:
            raw = str(kw.pop("state"))
            self._state = "disabled" if raw == "disabled" else "normal"
            if self._state == "disabled":
                self._hover_index = None
            super().configure(
                takefocus=1 if self._state != "disabled" else 0,
                cursor="hand2" if self._state != "disabled" else "",
            )
        if kw:
            super().configure(**kw)
        self._redraw()

    config = configure

    def _redraw(self) -> None:
        if not self.winfo_exists():
            return
        self.delete("all")
        t = self._theme
        w = len(self._items) * self._seg_w + 6
        h = self._height
        draw_rounded_rect(
            self, 1, 1, w - 1, h - 1, 9,
            fill=t.bg_surface_subtle,
            outline=t.border_focus if self._focused and self._state != "disabled" else t.border_subtle,
            width=2 if self._focused and self._state != "disabled" else 1,
        )
        selected = self._variable.get()
        for idx, opt in enumerate(self._items):
            x1 = 3 + idx * self._seg_w
            x2 = x1 + self._seg_w
            is_sel = opt == selected
            if is_sel:
                pill_bg = t.accent_disabled_bg if self._state == "disabled" else t.accent
                pill_fg = t.accent_disabled_fg if self._state == "disabled" else t.on_accent
                draw_rounded_rect(self, x1 + 1, 4, x2 - 1, h - 4, 7, fill=pill_bg)
            elif self._hover_index == idx and self._state != "disabled":
                draw_rounded_rect(self, x1 + 1, 4, x2 - 1, h - 4, 7, fill=t.btn_secondary_bg)
                pill_fg = t.text_primary
            else:
                pill_fg = t.btn_disabled_fg if self._state == "disabled" else t.text_secondary
            self.create_text((x1 + x2) / 2, h / 2, text=opt, fill=pill_fg, font=self._font)


class StatusPill(tk.Canvas):
    """Semantic status pill with colored dot indicator."""

    def __init__(
        self,
        master: tk.Misc,
        *,
        text: str = "Sẵn sàng",
        tone: str = "neutral",
        theme: ThemeTokens = LIGHT_THEME,
        outer_bg_token: str = "bg_surface",
    ) -> None:
        self._text = text
        self._tone = tone
        self._theme = theme
        self._outer_bg_token = outer_bg_token
        self._pulse_on = True
        self._pulse_job: str | None = None
        self._font = tkfont.Font(family=FONT, size=9, weight="bold")
        super().__init__(
            master,
            width=120,
            height=28,
            highlightthickness=0,
            bd=0,
            background=getattr(theme, outer_bg_token),
        )
        self.bind("<Destroy>", self._on_destroy)
        self._resize_and_draw()

    def _on_destroy(self, event: tk.Event) -> None:
        if event.widget is self and self._pulse_job is not None:
            try:
                self.after_cancel(self._pulse_job)
            except tk.TclError:
                pass
            self._pulse_job = None

    def set_status(self, text: str, tone: str = "neutral") -> None:
        changed = (text != self._text) or (tone != self._tone)
        self._text = text
        self._tone = tone
        if changed:
            self._resize_and_draw()
            self._sync_pulse()

    def _sync_pulse(self) -> None:
        if self._tone == "running":
            if self._pulse_job is None and self.winfo_exists():
                self._pulse_job = self.after(700, self._tick_pulse)
        elif self._pulse_job is not None:
            try:
                self.after_cancel(self._pulse_job)
            except tk.TclError:
                pass
            self._pulse_job = None
            self._pulse_on = True

    def _tick_pulse(self) -> None:
        self._pulse_job = None
        if not self.winfo_exists() or self._tone != "running":
            return
        self._pulse_on = not self._pulse_on
        self._draw_only()
        self._pulse_job = self.after(700, self._tick_pulse)

    def apply_theme(self, theme: ThemeTokens) -> None:
        self._theme = theme
        super().configure(background=getattr(theme, self._outer_bg_token))
        self._draw_only()

    def _tone_colors(self) -> tuple[str, str, str]:
        t = self._theme
        mapping = {
            "running": (t.success_soft, t.success_fg, t.success),
            "paused": (t.warning_soft, t.warning_fg, t.warning),
            "warning": (t.warning_soft, t.warning_fg, t.warning),
            "danger": (t.danger_soft, t.danger_fg, t.danger),
            "accent": (t.accent_soft, t.accent_soft_fg, t.accent),
        }
        return mapping.get(self._tone, (t.neutral_soft, t.neutral_fg, t.text_muted))

    def _resize_and_draw(self) -> None:
        if not self.winfo_exists():
            return
        text_w = self._font.measure(self._text)
        w = max(84, text_w + 34)
        super().configure(width=w, height=28)
        self._draw_only()

    def _draw_only(self) -> None:
        if not self.winfo_exists():
            return
        self.delete("all")
        w = int(float(super().cget("width")))
        h = 28
        bg, fg, dot = self._tone_colors()
        draw_rounded_rect(self, 1, 1, w - 1, h - 1, 13, fill=bg)
        dot_color = dot if (self._tone != "running" or self._pulse_on) else fg
        self.create_oval(11, h / 2 - 4, 19, h / 2 + 4, fill=dot_color, outline="")
        self.create_text(26, h / 2, text=self._text, fill=fg, font=self._font, anchor="w")


class SmoothProgressBar(tk.Canvas):
    """Smoothly animated rounded progress bar with semantic threshold colors."""

    def __init__(
        self,
        master: tk.Misc,
        *,
        maximum: int = 100,
        theme: ThemeTokens = LIGHT_THEME,
        outer_bg_token: str = "bg_surface",
        height: int = 10,
    ) -> None:
        self._maximum = max(1, maximum)
        self._target = 0.0
        self._displayed = 0.0
        self._theme = theme
        self._outer_bg_token = outer_bg_token
        self._bar_h = height
        self._anim_job: str | None = None
        super().__init__(
            master,
            height=height,
            highlightthickness=0,
            bd=0,
            background=getattr(theme, outer_bg_token),
        )
        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Destroy>", self._on_destroy)

    def _on_destroy(self, event: tk.Event) -> None:
        if event.widget is self and self._anim_job is not None:
            try:
                self.after_cancel(self._anim_job)
            except tk.TclError:
                pass
            self._anim_job = None

    def set(self, value: float) -> None:
        clamped = max(0.0, min(float(self._maximum), float(value)))
        if clamped == self._target:
            return
        self._target = clamped
        if self._anim_job is None and self.winfo_exists():
            self._animate()

    def _animate(self) -> None:
        self._anim_job = None
        if not self.winfo_exists():
            return
        diff = self._target - self._displayed
        if abs(diff) <= self._maximum * 0.005:
            self._displayed = self._target
            self._redraw()
            return
        self._displayed += diff * 0.28
        self._redraw()
        self._anim_job = self.after(16, self._animate)

    def apply_theme(self, theme: ThemeTokens) -> None:
        self._theme = theme
        super().configure(background=getattr(theme, self._outer_bg_token))
        self._redraw()

    def _redraw(self) -> None:
        if not self.winfo_exists():
            return
        w = self.winfo_width()
        h = self._bar_h
        if w < 8:
            return
        self.delete("all")
        t = self._theme
        radius = h / 2.0
        draw_rounded_rect(self, 0, 0, w, h, radius, fill=t.progress_track)
        ratio = self._displayed / self._maximum
        if ratio > 0:
            fill_w = max(h, w * ratio)
            if ratio >= 1.0:
                bar_color = t.success
            elif ratio >= 0.85:
                bar_color = t.warning
            else:
                bar_color = t.accent
            draw_rounded_rect(self, 0, 0, min(w, fill_w), h, radius, fill=bar_color)


class ModernEntry(tk.Canvas):
    """Rounded input container with focus highlight and optional password visibility toggle."""

    def __init__(
        self,
        master: tk.Misc,
        *,
        is_password: bool = False,
        theme: ThemeTokens = LIGHT_THEME,
        outer_bg_token: str = "bg_surface",
        height: int = 38,
    ) -> None:
        self._theme = theme
        self._outer_bg_token = outer_bg_token
        self._height = height
        self._is_password = is_password
        self._revealed = False
        self._focused = False
        self._disabled = False

        super().__init__(
            master,
            height=height,
            highlightthickness=0,
            bd=0,
            background=getattr(theme, outer_bg_token),
        )
        self._inner = tk.Frame(self, background=theme.entry_bg, bd=0, highlightthickness=0)
        self._text = tk.StringVar(master=self)
        self.entry = tk.Entry(
            self._inner,
            textvariable=self._text,
            font=(FONT, 10),
            bd=0,
            highlightthickness=0,
            relief="flat",
            background=theme.entry_bg,
            foreground=theme.text_primary,
            insertbackground=theme.text_primary,
            disabledbackground=theme.entry_disabled_bg,
            disabledforeground=theme.text_muted,
            show="•" if is_password else "",
        )
        self.entry.pack(side="left", fill="both", expand=True, padx=(2, 4))

        self._toggle_btn: tk.Label | None = None
        if is_password:
            self._toggle_btn = tk.Label(
                self._inner,
                text="Hiện",
                font=(FONT, 8, "bold"),
                foreground=theme.text_muted,
                background=theme.entry_bg,
                cursor="hand2",
                padx=6,
                pady=2,
            )
            self._toggle_btn.pack(side="right")
            self._toggle_btn.bind("<Button-1>", self._toggle_password)
            self._toggle_btn.bind("<Enter>", lambda _e: self._on_toggle_hover(True))
            self._toggle_btn.bind("<Leave>", lambda _e: self._on_toggle_hover(False))

        self._window_id = self.create_window(10, height / 2, window=self._inner, anchor="w")
        self.bind("<Configure>", self._on_configure)
        self.bind("<Button-1>", lambda _e: self.entry.focus_set())
        self.entry.bind("<FocusIn>", lambda _e: self._set_focus(True))
        self.entry.bind("<FocusOut>", lambda _e: self._set_focus(False))

    def _on_toggle_hover(self, hovering: bool) -> None:
        if self._toggle_btn is not None:
            self._toggle_btn.configure(
                foreground=self._theme.accent if hovering else self._theme.text_muted
            )

    def _toggle_password(self, _e: tk.Event | None = None) -> None:
        self._revealed = not self._revealed
        self.entry.configure(show="" if self._revealed else "•")
        if self._toggle_btn is not None:
            self._toggle_btn.configure(text="Ẩn" if self._revealed else "Hiện")

    def _set_focus(self, focused: bool) -> None:
        self._focused = focused
        self._redraw()

    def _on_configure(self, event: tk.Event) -> None:
        if event.width < 24:
            return
        self.itemconfigure(self._window_id, width=max(1, event.width - 20))
        self.coords(self._window_id, 10, event.height / 2)
        self._redraw()

    def _redraw(self) -> None:
        if not self.winfo_exists():
            return
        w = self.winfo_width()
        h = self.winfo_height()
        if w < 8 or h < 8:
            return
        super().delete("bg")
        t = self._theme
        fill = t.entry_disabled_bg if self._disabled else (t.bg_surface if self._focused else t.entry_bg)
        outline = t.border_focus if (self._focused and not self._disabled) else t.border_subtle
        width = 2 if (self._focused and not self._disabled) else 1
        draw_rounded_rect(self, 1, 1, w - 1, h - 1, 9, fill=fill, outline=outline, width=width, tags="bg")
        self.tag_lower("bg")
        self._inner.configure(background=fill)
        self.entry.configure(background=fill)
        if self._toggle_btn is not None:
            self._toggle_btn.configure(background=fill)

    def apply_theme(self, theme: ThemeTokens) -> None:
        self._theme = theme
        super().configure(background=getattr(theme, self._outer_bg_token))
        self.entry.configure(
            foreground=theme.text_primary,
            insertbackground=theme.text_primary,
            disabledbackground=theme.entry_disabled_bg,
            disabledforeground=theme.text_muted,
        )
        if self._toggle_btn is not None:
            self._toggle_btn.configure(foreground=theme.text_muted)
        self._redraw()

    def set_disabled(self, disabled: bool) -> None:
        self._disabled = disabled
        self.entry.configure(state="disabled" if disabled else "normal")
        self._redraw()

    def get(self) -> str:
        return self.entry.get()

    def insert(self, index: int | str, string: str) -> None:
        self.entry.insert(index, string)

    def clear(self) -> None:
        self._text.set("")
        if self._revealed:
            self._toggle_password()


class NumberBadge(tk.Canvas):
    """Compact rounded index badge matching the card radius language."""

    def __init__(
        self,
        master: tk.Misc,
        *,
        number: int,
        theme: ThemeTokens = LIGHT_THEME,
        outer_bg_token: str = "bg_surface",
        size: int = 26,
    ) -> None:
        self._number = str(number)
        self._theme = theme
        self._outer_bg_token = outer_bg_token
        self._size = size
        self._font = tkfont.Font(family=FONT, size=9, weight="bold")
        super().__init__(
            master,
            width=size,
            height=size,
            highlightthickness=0,
            bd=0,
            background=getattr(theme, outer_bg_token),
        )
        self._redraw()

    def apply_theme(self, theme: ThemeTokens) -> None:
        self._theme = theme
        super().configure(background=getattr(theme, self._outer_bg_token))
        self._redraw()

    def _redraw(self) -> None:
        if not self.winfo_exists():
            return
        self.delete("all")
        s = self._size
        draw_rounded_rect(self, 1, 1, s - 1, s - 1, 8, fill=self._theme.accent_soft)
        self.create_text(s / 2, s / 2, text=self._number, fill=self._theme.accent_soft_fg, font=self._font)


class ToastBanner(tk.Canvas):
    """Floating non-blocking notification pill for transient user feedback."""

    def __init__(self, master: tk.Misc, *, theme: ThemeTokens = LIGHT_THEME) -> None:
        self._theme = theme
        self._message = ""
        self._tone = "accent"
        self._hide_job: str | None = None
        self._font = tkfont.Font(family=FONT, size=9, weight="bold")
        super().__init__(
            master,
            width=260,
            height=38,
            highlightthickness=0,
            bd=0,
            background=theme.bg_app,
        )
        self.bind("<Button-1>", lambda _e: self.hide())
        self.bind("<Destroy>", self._on_destroy)

    def _on_destroy(self, event: tk.Event) -> None:
        if event.widget is self and self._hide_job is not None:
            try:
                self.after_cancel(self._hide_job)
            except tk.TclError:
                pass
            self._hide_job = None

    def show(self, message: str, *, tone: str = "accent", duration_ms: int = 3200) -> None:
        if not message:
            return
        self._message = message
        self._tone = tone
        w = max(200, min(560, self._font.measure(message) + 52))
        super().configure(width=w, height=38, background=self._theme.bg_app)
        self._redraw()
        self.place(relx=0.5, rely=1.0, y=-18, anchor="s")
        tk.Widget.lift(self)
        if self._hide_job is not None:
            try:
                self.after_cancel(self._hide_job)
            except tk.TclError:
                pass
        self._hide_job = self.after(duration_ms, self.hide)

    def hide(self) -> None:
        self._hide_job = None
        if self.winfo_exists():
            self.place_forget()

    def apply_theme(self, theme: ThemeTokens) -> None:
        self._theme = theme
        super().configure(background=theme.bg_app)
        if self.winfo_ismapped():
            self._redraw()

    def _redraw(self) -> None:
        if not self.winfo_exists():
            return
        self.delete("all")
        w = int(float(super().cget("width")))
        h = 38
        t = self._theme
        dot = {
            "success": t.success,
            "warning": t.warning,
            "danger": t.danger,
        }.get(self._tone, t.timer_fg)
        draw_rounded_rect(
            self, 1, 1, w - 1, h - 1, 18,
            fill=t.bg_activity, outline=t.border_strong, width=1,
        )
        self.create_oval(16, h / 2 - 4, 24, h / 2 + 4, fill=dot, outline="")
        self.create_text(34, h / 2, text=self._message, fill=t.text_on_activity, font=self._font, anchor="w")
