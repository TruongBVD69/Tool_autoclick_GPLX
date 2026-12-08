from __future__ import annotations

import asyncio
import logging
import sys
import traceback
from pathlib import Path

from runtime_paths import local_data_root
from student_login import run_student_login, student_chromium
from windows_display import enable_windows_dpi_awareness


async def verify_chromium() -> None:
    async with student_chromium() as browser:
        page = await browser.new_page()
        await page.goto("about:blank")


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--verify-runtime":
        report = Path(sys.argv[2])
        try:
            asyncio.run(verify_chromium())
        except Exception:
            report.write_text(traceback.format_exc(), encoding="utf-8")
            return 1
        report.write_text("Chromium opened about:blank\n", encoding="utf-8")
        return 0

    logs_dir = local_data_root() / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=logs_dir / "auto-next-page.log", level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s", encoding="utf-8",
    )
    enable_windows_dpi_awareness()
    installer_to_clean = Path(sys.argv[2]) if len(sys.argv) == 3 and sys.argv[1] == "--ota-cleanup" else None
    run_student_login(installer_to_clean)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
