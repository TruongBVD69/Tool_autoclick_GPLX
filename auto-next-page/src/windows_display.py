import ctypes


def enable_windows_dpi_awareness() -> None:
    """Use physical pixels where Windows allows it, improving scaling behavior."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
