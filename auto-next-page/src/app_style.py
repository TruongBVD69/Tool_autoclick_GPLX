from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass
from tkinter import ttk


FONT = "Segoe UI"
MONO_FONT = "Consolas"

# Legacy aliases retained for compatibility
NAVY = "#0B194D"
HERO_BUTTON = "#16296B"
INK = "#0F172A"
MUTED = "#475569"
TEAL = "#0F766E"
TEAL_DARK = "#115E59"
CANVAS = "#F1F5F9"
WHITE = "#FFFFFF"
BORDER = "#DCE4F0"
SOFT_BLUE = "#EEF3FA"
FIELD = "#F8FAFC"


@dataclass(frozen=True)
class ThemeTokens:
    """Three-layer semantic UI tokens for light and dark desktop themes."""

    name: str
    is_dark: bool

    # Canvas & surfaces
    bg_app: str
    bg_header: str
    bg_header_btn: str
    bg_header_btn_hover: str
    bg_header_btn_border: str
    bg_surface: str
    bg_surface_alt: str
    bg_surface_subtle: str
    bg_activity: str
    bg_timer: str

    # Borders & elevation
    border_subtle: str
    border_strong: str
    border_focus: str
    shadow_color: str

    # Typography
    text_primary: str
    text_secondary: str
    text_muted: str
    text_on_header: str
    text_on_header_muted: str
    text_on_activity: str
    text_on_activity_muted: str
    timer_fg: str
    timer_urgent_fg: str

    # Brand & semantic accents
    accent: str
    accent_hover: str
    accent_pressed: str
    on_accent: str
    accent_disabled_bg: str
    accent_disabled_fg: str
    accent_soft: str
    accent_soft_fg: str

    # Statuses
    success: str
    success_soft: str
    success_fg: str
    warning: str
    warning_soft: str
    warning_fg: str
    danger: str
    danger_hover: str
    danger_soft: str
    danger_fg: str
    neutral_soft: str
    neutral_fg: str

    # Controls
    btn_secondary_bg: str
    btn_secondary_hover: str
    btn_secondary_border: str
    btn_secondary_fg: str
    btn_disabled_bg: str
    btn_disabled_fg: str
    entry_bg: str
    entry_disabled_bg: str
    progress_track: str
    tree_selected: str
    tree_selected_fg: str
    scrollbar_thumb: str


LIGHT_THEME = ThemeTokens(
    name="light",
    is_dark=False,
    bg_app="#F1F5F9",
    bg_header="#0B194D",
    bg_header_btn="#16296B",
    bg_header_btn_hover="#1E378A",
    bg_header_btn_border="#364E9E",
    bg_surface="#FFFFFF",
    bg_surface_alt="#F8FAFC",
    bg_surface_subtle="#EEF3FA",
    bg_activity="#0F172A",
    bg_timer="#1E293B",
    border_subtle="#DCE4F0",
    border_strong="#CBD5E1",
    border_focus="#0F766E",
    shadow_color="#CBD5E1",
    text_primary="#0F172A",
    text_secondary="#334155",
    text_muted="#475569",
    text_on_header="#FFFFFF",
    text_on_header_muted="#CBD5E1",
    text_on_activity="#F8FAFC",
    text_on_activity_muted="#94A3B8",
    timer_fg="#2DD4BF",
    timer_urgent_fg="#FBBF24",
    accent="#0F766E",
    accent_hover="#0D9488",
    accent_pressed="#115E59",
    on_accent="#FFFFFF",
    accent_disabled_bg="#CBD5E1",
    accent_disabled_fg="#64748B",
    accent_soft="#CCFBF1",
    accent_soft_fg="#0F766E",
    success="#059669",
    success_soft="#DCFCE7",
    success_fg="#166534",
    warning="#D97706",
    warning_soft="#FEF3C7",
    warning_fg="#92400E",
    danger="#DC2626",
    danger_hover="#B91C1C",
    danger_soft="#FEE2E2",
    danger_fg="#991B1B",
    neutral_soft="#E2E8F0",
    neutral_fg="#334155",
    btn_secondary_bg="#FFFFFF",
    btn_secondary_hover="#F1F5F9",
    btn_secondary_border="#CBD5E1",
    btn_secondary_fg="#0F172A",
    btn_disabled_bg="#F1F5F9",
    btn_disabled_fg="#94A3B8",
    entry_bg="#F8FAFC",
    entry_disabled_bg="#EEF2F6",
    progress_track="#E2E8F0",
    tree_selected="#CCFBF1",
    tree_selected_fg="#0F172A",
    scrollbar_thumb="#CBD5E1",
)


DARK_THEME = ThemeTokens(
    name="dark",
    is_dark=True,
    bg_app="#0B1120",
    bg_header="#0F172A",
    bg_header_btn="#1E293B",
    bg_header_btn_hover="#334155",
    bg_header_btn_border="#334155",
    bg_surface="#111827",
    bg_surface_alt="#172033",
    bg_surface_subtle="#1E293B",
    bg_activity="#060B16",
    bg_timer="#0F172A",
    border_subtle="#24324A",
    border_strong="#334155",
    border_focus="#2DD4BF",
    shadow_color="#050811",
    text_primary="#F1F5F9",
    text_secondary="#CBD5E1",
    text_muted="#94A3B8",
    text_on_header="#F8FAFC",
    text_on_header_muted="#94A3B8",
    text_on_activity="#F8FAFC",
    text_on_activity_muted="#94A3B8",
    timer_fg="#2DD4BF",
    timer_urgent_fg="#FBBF24",
    accent="#14B8A6",
    accent_hover="#2DD4BF",
    accent_pressed="#0D9488",
    on_accent="#042F2E",
    accent_disabled_bg="#1E293B",
    accent_disabled_fg="#64748B",
    accent_soft="#134E4A",
    accent_soft_fg="#5EEAD4",
    success="#10B981",
    success_soft="#064E3B",
    success_fg="#6EE7B7",
    warning="#F59E0B",
    warning_soft="#451A03",
    warning_fg="#FCD34D",
    danger="#EF4444",
    danger_hover="#F87171",
    danger_soft="#450A0A",
    danger_fg="#FCA5A5",
    neutral_soft="#1E293B",
    neutral_fg="#CBD5E1",
    btn_secondary_bg="#1E293B",
    btn_secondary_hover="#2B394E",
    btn_secondary_border="#334155",
    btn_secondary_fg="#F1F5F9",
    btn_disabled_bg="#172033",
    btn_disabled_fg="#475569",
    entry_bg="#162033",
    entry_disabled_bg="#0F172A",
    progress_track="#1E293B",
    tree_selected="#134E4A",
    tree_selected_fg="#F0FDFA",
    scrollbar_thumb="#334155",
)


def apply_style(root: tk.Tk, theme: ThemeTokens = LIGHT_THEME) -> None:
    """Apply ttk and root styles for the active theme."""
    root.configure(background=theme.bg_app)
    style = ttk.Style(root)
    style.theme_use("clam")

    style.configure(".", font=(FONT, 10), background=theme.bg_app, foreground=theme.text_primary)
    style.configure("TFrame", background=theme.bg_app, borderwidth=0)
    style.configure("TLabel", background=theme.bg_app, foreground=theme.text_primary)
    style.configure("Muted.TLabel", background=theme.bg_app, foreground=theme.text_muted, font=(FONT, 9))

    # Top brand header
    style.configure("Hero.TFrame", background=theme.bg_header)
    style.configure("HeroTitle.TLabel", background=theme.bg_header, foreground=theme.text_on_header, font=(FONT, 16, "bold"))
    style.configure("HeroSub.TLabel", background=theme.bg_header, foreground=theme.text_on_header_muted, font=(FONT, 9))
    style.configure(
        "HeroBadge.TLabel",
        background=theme.bg_header_btn,
        foreground=theme.timer_fg,
        font=(FONT, 8, "bold"),
        padding=(8, 2),
    )

    # Elevated card & toolbar surfaces
    style.configure("Toolbar.TFrame", background=theme.bg_surface, bordercolor=theme.border_subtle, borderwidth=0)
    style.configure("Card.TFrame", background=theme.bg_surface, bordercolor=theme.border_subtle, borderwidth=0)
    style.configure("Surface.TFrame", background=theme.bg_surface)
    style.configure("Surface.TLabel", background=theme.bg_surface, foreground=theme.text_primary)
    style.configure("SurfaceMuted.TLabel", background=theme.bg_surface, foreground=theme.text_muted, font=(FONT, 9))
    style.configure("Field.TLabel", background=theme.bg_surface, foreground=theme.text_secondary, font=(FONT, 9, "bold"))
    style.configure("CardTitle.TLabel", background=theme.bg_surface, foreground=theme.text_primary, font=(FONT, 13, "bold"))
    style.configure("SectionTitle.TLabel", background=theme.bg_surface, foreground=theme.text_primary, font=(FONT, 10, "bold"))

    # Focal live activity pod inside each student card
    style.configure("Activity.TFrame", background=theme.bg_activity)
    style.configure("Activity.TLabel", background=theme.bg_activity, foreground=theme.text_on_activity, font=(FONT, 10, "bold"))
    style.configure("ActivitySub.TLabel", background=theme.bg_activity, foreground=theme.text_on_activity_muted, font=(FONT, 9))
    style.configure("ActivityKey.TLabel", background=theme.bg_activity, foreground=theme.text_on_activity_muted, font=(FONT, 8, "bold"))
    style.configure("TimerBox.TFrame", background=theme.bg_timer)
    style.configure("Timer.TLabel", background=theme.bg_timer, foreground=theme.timer_fg, font=(MONO_FONT, 22, "bold"))
    style.configure("TimerUrgent.TLabel", background=theme.bg_timer, foreground=theme.timer_urgent_fg, font=(MONO_FONT, 22, "bold"))
    style.configure("TimerKey.TLabel", background=theme.bg_timer, foreground=theme.text_on_activity_muted, font=(FONT, 8, "bold"))

    # Dialog & ttk button fallback (used in OTA dialog for test compatibility)
    style.configure("Dialog.TFrame", background=theme.bg_surface)
    style.configure("Dialog.TLabel", background=theme.bg_surface, foreground=theme.text_primary, font=(FONT, 10))
    style.configure(
        "TButton",
        background=theme.btn_secondary_bg,
        foreground=theme.btn_secondary_fg,
        bordercolor=theme.btn_secondary_border,
        lightcolor=theme.btn_secondary_bg,
        darkcolor=theme.btn_secondary_bg,
        focuscolor=theme.border_focus,
        padding=(12, 7),
        relief="flat",
        font=(FONT, 9, "bold"),
    )
    style.map(
        "TButton",
        background=[
            ("disabled", theme.btn_disabled_bg),
            ("pressed", theme.bg_surface_subtle),
            ("active", theme.btn_secondary_hover),
        ],
        foreground=[("disabled", theme.btn_disabled_fg)],
        bordercolor=[("focus", theme.border_focus)],
    )

    # Treeview
    style.configure(
        "Treeview",
        background=theme.bg_surface,
        fieldbackground=theme.bg_surface,
        foreground=theme.text_primary,
        bordercolor=theme.border_subtle,
        borderwidth=0,
        relief="flat",
        font=(FONT, 9),
        rowheight=max(28, round(root.winfo_fpixels("21p"))),
    )
    style.configure(
        "Treeview.Heading",
        background=theme.bg_surface_alt,
        foreground=theme.text_secondary,
        padding=(10, 7),
        font=(FONT, 9, "bold"),
        bordercolor=theme.border_subtle,
        relief="flat",
    )
    style.map("Treeview.Heading", background=[("active", theme.bg_surface_subtle)])
    style.map(
        "Treeview",
        background=[("selected", theme.tree_selected)],
        foreground=[("selected", theme.tree_selected_fg)],
    )

    style.configure(
        "Horizontal.TProgressbar",
        background=theme.accent,
        troughcolor=theme.progress_track,
        bordercolor=theme.progress_track,
        lightcolor=theme.accent,
        darkcolor=theme.accent,
        thickness=8,
    )
    style.configure(
        "Vertical.TScrollbar",
        background=theme.scrollbar_thumb,
        troughcolor=theme.bg_app,
        bordercolor=theme.bg_app,
        lightcolor=theme.scrollbar_thumb,
        darkcolor=theme.scrollbar_thumb,
        arrowcolor=theme.text_muted,
        width=10,
    )
    style.map(
        "Vertical.TScrollbar",
        background=[("active", theme.text_muted)],
    )
