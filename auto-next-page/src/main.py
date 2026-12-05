from __future__ import annotations

import argparse
import logging
from pathlib import Path

from config import DEFAULT_CONFIG_PATH
from runtime_paths import local_data_root, settings_root
from windows_display import enable_windows_dpi_awareness

LOGS_DIR = local_data_root() / "logs"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Tu dong click Trang sau khi bo dem 3 vong tron ve 0."
    )
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH, help="Duong dan file JSON cau hinh.")
    parser.add_argument("--calibrate", action="store_true", help="Chay hieu chinh lai vung bo dem va nut Trang sau.")
    parser.add_argument("--debug", action="store_true", help="Luu anh da tien xu ly va log chi tiet.")
    parser.add_argument("--dry-run", action="store_true", help="Nhan dang binh thuong nhung khong click.")
    parser.add_argument("--cli", action="store_true", help="Chay che do terminal cu, khong mo GUI.")
    parser.add_argument("--legacy-gui", action="store_true", help="Mo giao dien theo doi bai hoc cu.")
    parser.add_argument(
        "--mode",
        choices=("screen", "browser"),
        default="screen",
        help="screen: OCR man hinh; browser: Playwright doc DOM va click locator.",
    )
    parser.add_argument("--url", type=str, default=None, help="URL trang hoc khi dung --mode browser.")
    parser.add_argument(
        "--manual",
        action="store_true",
        help="Browser mode: mo Chromium de ban tu vao trang hoc, khong can truyen --url.",
    )
    parser.add_argument(
        "--browser-profile-dir",
        type=Path,
        default=settings_root() / ".browser-profile",
        help="Thu muc profile Chromium rieng cho --mode browser.",
    )
    parser.add_argument("--headless", action="store_true", help="Chay browser an cua Playwright neu trang hoc ho tro.")
    parser.add_argument(
        "--next-button-selector",
        type=str,
        default="#next-slide-button",
        help="CSS selector nut chuyen trang trong browser mode.",
    )
    parser.add_argument("--next-button-text", type=str, default="Trang sau", help="Text nut chuyen trang trong browser mode.")
    parser.add_argument("--poll-interval", type=float, default=0.5, help="Chu ky kiem tra timer, tinh bang giay.")
    parser.add_argument("--tesseract-cmd", type=str, default=None, help="Duong dan tesseract.exe neu chua co trong PATH.")
    return parser.parse_args()


def setup_logging(debug: bool) -> None:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    level = logging.DEBUG if debug else logging.INFO
    logging.basicConfig(
        filename=LOGS_DIR / "auto-next-page.log",
        level=level,
        format="%(asctime)s %(levelname)s %(message)s",
        encoding="utf-8",
    )


def configure_tesseract(tesseract_cmd: str | None) -> str | None:
    import pytesseract

    if tesseract_cmd:
        pytesseract.pytesseract.tesseract_cmd = tesseract_cmd
        return tesseract_cmd

    common_path = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
    if common_path.exists():
        detected = str(common_path)
        pytesseract.pytesseract.tesseract_cmd = detected
        return detected
    return None


def main() -> int:
    args = parse_args()
    if args.mode == "screen" and not (args.cli or args.calibrate or args.legacy_gui or args.dry_run or args.debug):
        from student_app import main as run_student_app

        return run_student_app()

    setup_logging(args.debug)
    enable_windows_dpi_awareness()

    if args.mode == "browser":
        from browser_controller import BrowserAutoNextController, BrowserRunOptions

        if not args.url and not args.manual:
            raise SystemExit("Can truyen --url hoac --manual khi dung --mode browser.")
        options = BrowserRunOptions(
            url=args.url,
            profile_dir=args.browser_profile_dir,
            logs_dir=LOGS_DIR,
            manual=args.manual,
            headless=args.headless,
            dry_run=args.dry_run,
            debug=args.debug,
            poll_interval_seconds=args.poll_interval,
            next_button_selector=args.next_button_selector,
            next_button_text=args.next_button_text,
        )
        print("Mode: browser/Playwright")
        print(f"URL: {options.url or '(manual)'}")
        print(f"Profile: {options.profile_dir}")
        print(f"Manual: {'ON' if args.manual else 'OFF'}")
        print(f"Headless: {'ON' if options.headless else 'OFF'}")
        print(f"Dry-run: {'ON' if args.dry_run else 'OFF'}")
        BrowserAutoNextController(options).run_forever()
        return 0

    if not args.cli and not args.calibrate:
        from gui_app import run_gui

        run_gui(
            config_path=args.config,
            logs_dir=LOGS_DIR,
            debug=args.debug,
            dry_run=args.dry_run,
            tesseract_cmd=args.tesseract_cmd,
        )
        return 0

    from calibration import run_calibration
    from config import config_exists, load_config, save_config
    from controller import AutoNextController

    if args.calibrate or not config_exists(args.config):
        config = run_calibration(args.config, logs_dir=LOGS_DIR)
    else:
        config = load_config(args.config)

    configured_tesseract = configure_tesseract(args.tesseract_cmd or config.tesseract_cmd)
    if configured_tesseract:
        config.tesseract_cmd = configured_tesseract
        save_config(config, args.config)

    print(f"Config: {args.config}")
    print(f"Logs: {LOGS_DIR}")
    print(f"Debug: {'ON' if args.debug else 'OFF'}")
    print(f"Dry-run: {'ON' if args.dry_run else 'OFF'}")

    controller = AutoNextController(config, logs_dir=LOGS_DIR, debug=args.debug, dry_run=args.dry_run)
    controller.run_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
