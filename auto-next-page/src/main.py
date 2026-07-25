from __future__ import annotations

import argparse
import logging
from pathlib import Path

import pytesseract

from calibration import run_calibration
from config import DEFAULT_CONFIG_PATH, config_exists, load_config, save_config
from controller import AutoNextController
from gui_app import run_gui
from screen_capture import enable_windows_dpi_awareness


PROJECT_ROOT = Path(__file__).resolve().parents[1]
LOGS_DIR = PROJECT_ROOT / "logs"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Tu dong click Trang sau khi bo dem 3 vong tron ve 0."
    )
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH, help="Duong dan file JSON cau hinh.")
    parser.add_argument("--calibrate", action="store_true", help="Chay hieu chinh lai vung bo dem va nut Trang sau.")
    parser.add_argument("--debug", action="store_true", help="Luu anh da tien xu ly va log chi tiet.")
    parser.add_argument("--dry-run", action="store_true", help="Nhan dang binh thuong nhung khong click.")
    parser.add_argument("--cli", action="store_true", help="Chay che do terminal cu, khong mo GUI.")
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


def main() -> int:
    args = parse_args()
    setup_logging(args.debug)
    enable_windows_dpi_awareness()

    if not args.cli and not args.calibrate:
        run_gui(
            config_path=args.config,
            logs_dir=LOGS_DIR,
            debug=args.debug,
            dry_run=args.dry_run,
            tesseract_cmd=args.tesseract_cmd,
        )
        return 0

    if args.calibrate or not config_exists(args.config):
        config = run_calibration(args.config, logs_dir=LOGS_DIR)
    else:
        config = load_config(args.config)

    if args.tesseract_cmd:
        config.tesseract_cmd = args.tesseract_cmd
        save_config(config, args.config)

    if config.tesseract_cmd:
        pytesseract.pytesseract.tesseract_cmd = config.tesseract_cmd

    print(f"Config: {args.config}")
    print(f"Logs: {LOGS_DIR}")
    print(f"Debug: {'ON' if args.debug else 'OFF'}")
    print(f"Dry-run: {'ON' if args.dry_run else 'OFF'}")

    controller = AutoNextController(config, logs_dir=LOGS_DIR, debug=args.debug, dry_run=args.dry_run)
    controller.run_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
