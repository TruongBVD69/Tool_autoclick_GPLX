import tkinter as tk
from tkinter import ttk


NAVY = "#0B1950"
HERO_BUTTON = "#172A63"
INK = "#142344"
MUTED = "#50617C"
TEAL = "#12D9BC"
TEAL_DARK = "#007B70"
CANVAS = "#F2F5FA"
WHITE = "#FFFFFF"
BORDER = "#D6E0ED"
SOFT_BLUE = "#EDF3FC"
FIELD = "#F8FAFE"
FONT = "Segoe UI"


def apply_style(root: tk.Tk) -> None:
    root.configure(background=CANVAS)
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", font=(FONT, 10), background=CANVAS, foreground=INK)
    style.configure("TFrame", background=CANVAS, borderwidth=0)
    style.configure("TLabel", background=CANVAS, foreground=INK)
    style.configure("Muted.TLabel", foreground=MUTED)
    style.configure("Hero.TFrame", background=NAVY)
    style.configure("HeroTitle.TLabel", background=NAVY, foreground=WHITE, font=(FONT, 21, "bold"))
    style.configure("HeroSub.TLabel", background=NAVY, foreground="#CFDBF8")
    style.configure("Toolbar.TFrame", background=WHITE, bordercolor=BORDER, borderwidth=1, relief="solid")
    style.configure("Card.TFrame", background=WHITE, bordercolor=BORDER, borderwidth=1, relief="solid")
    style.configure("Surface.TFrame", background=WHITE)
    style.configure("Surface.TLabel", background=WHITE, foreground=INK)
    style.configure("Field.TLabel", background=WHITE, foreground=MUTED, font=(FONT, 9, "bold"))
    style.configure("CardTitle.TLabel", background=WHITE, foreground=NAVY, font=(FONT, 15, "bold"))
    style.configure("SectionTitle.TLabel", background=WHITE, foreground=NAVY, font=(FONT, 11, "bold"))
    style.configure("Activity.TFrame", background=SOFT_BLUE)
    style.configure("Activity.TLabel", background=SOFT_BLUE, foreground=INK)
    style.configure("ActivityKey.TLabel", background=SOFT_BLUE, foreground=MUTED, font=(FONT, 9))
    style.configure("Timer.TLabel", background=NAVY, foreground=TEAL, font=("Consolas", 22, "bold"))
    style.configure("TimerKey.TLabel", background=NAVY, foreground="#E0E7FC", font=(FONT, 9, "bold"))
    style.configure("Status.TLabel", background="#E2F7F3", foreground="#00665D", padding=(10, 5))

    style.configure("TButton", background=WHITE, foreground=NAVY, bordercolor=BORDER,
                    lightcolor=WHITE, darkcolor=WHITE, focuscolor=TEAL_DARK, padding=(13, 7), relief="flat")
    style.map("TButton", background=[("disabled", FIELD), ("pressed", "#DDE8F9"), ("active", SOFT_BLUE)],
              foreground=[("disabled", "#62718A")], bordercolor=[("focus", TEAL_DARK)])
    style.configure("Hero.TButton", background=HERO_BUTTON, foreground=WHITE, bordercolor="#405492",
                    lightcolor=HERO_BUTTON, darkcolor=HERO_BUTTON)
    style.map("Hero.TButton", background=[("pressed", "#243C7B"), ("active", "#2B4384")],
              bordercolor=[("focus", TEAL)])
    style.configure("Primary.TButton", background=TEAL, foreground=NAVY, bordercolor=TEAL,
                    lightcolor=TEAL, darkcolor=TEAL, font=(FONT, 10, "bold"))
    style.map("Primary.TButton",
              background=[("disabled", "#E5EDF5"), ("pressed", "#08B49D"), ("active", "#3AE6CF")],
              bordercolor=[("disabled", "#D5E1EE"), ("focus", TEAL_DARK)])
    style.configure("Small.TButton", padding=(9, 5), font=(FONT, 9))
    style.configure("Danger.TButton", padding=(9, 5), font=(FONT, 9), foreground="#8C3449")
    style.map("Danger.TButton", background=[("pressed", "#FADDE3"), ("active", "#FDEEF1")])

    style.configure("TEntry", fieldbackground=FIELD, padding=(9, 6), bordercolor=BORDER,
                    lightcolor=FIELD, darkcolor=FIELD, insertcolor=INK)
    style.map("TEntry", bordercolor=[("focus", TEAL_DARK)])
    style.configure("TCombobox", fieldbackground=WHITE, background=SOFT_BLUE, foreground=NAVY,
                    arrowcolor=NAVY, bordercolor=BORDER, padding=(7, 5))
    style.map("TCombobox", fieldbackground=[("disabled", FIELD), ("readonly", WHITE)],
              selectbackground=[("readonly", WHITE)], selectforeground=[("readonly", NAVY)],
              bordercolor=[("focus", TEAL_DARK)])
    root.option_add("*TCombobox*Listbox.font", (FONT, 10))
    root.option_add("*TCombobox*Listbox.selectBackground", "#CFF5EF")
    root.option_add("*TCombobox*Listbox.selectForeground", NAVY)

    style.configure("Treeview", background=WHITE, fieldbackground=WHITE, foreground=INK,
                    bordercolor=BORDER, lightcolor=WHITE, darkcolor=WHITE,
                    rowheight=max(25, round(root.winfo_fpixels("19p"))))
    style.configure("Treeview.Heading", background=SOFT_BLUE, foreground=NAVY, padding=(8, 6),
                    font=(FONT, 9, "bold"), bordercolor=BORDER, relief="flat")
    style.map("Treeview.Heading", background=[("active", "#DCE8FA")])
    style.map("Treeview", background=[("selected", "#CCF5EE")], foreground=[("selected", NAVY)])
    style.configure("Horizontal.TProgressbar", background=TEAL_DARK, troughcolor="#E1EAF5",
                    bordercolor="#E1EAF5", lightcolor=TEAL_DARK, darkcolor=TEAL_DARK, thickness=8)
    style.configure("Vertical.TScrollbar", background="#CFDAEB", troughcolor=CANVAS,
                    bordercolor=CANVAS, lightcolor="#CFDAEB", darkcolor="#CFDAEB", arrowcolor=MUTED)
