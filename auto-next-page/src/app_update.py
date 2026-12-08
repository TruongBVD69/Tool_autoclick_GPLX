from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path
from threading import Event
from typing import Callable
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from app_version import APP_VERSION
from runtime_paths import app_root, local_data_root


OTA_ORIGIN = "https://www.truongbvd-embedded.io.vn"
LATEST_URL = OTA_ORIGIN + "/api/releases/AutoNextPage/latest.json?platform=windows&channel=stable"
MAX_METADATA_BYTES = 256 * 1024
MAX_INSTALLER_BYTES = 1024 ** 3


class UpdateError(Exception):
    pass


class UpdateAuthError(UpdateError):
    pass


@dataclass(frozen=True)
class UpdateRelease:
    version: str
    url: str
    size: int
    sha256: str
    notes: str = ""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise UpdateError("Máy chủ OTA trả về đường dẫn chuyển hướng.")


def version_key(value: str) -> tuple[int, ...]:
    if not re.fullmatch(r"v?[0-9]{1,9}(?:\.[0-9]{1,9}){1,3}", value):
        raise UpdateError("Phiên bản OTA không đúng định dạng.")
    parts = tuple(int(part) for part in value.removeprefix("v").split("."))
    return parts + (0,) * (4 - len(parts))


def open_ota(url: str, api_key: str):
    request = Request(url, headers={"X-API-Key": api_key, "User-Agent": f"AutoNextPage/{APP_VERSION}"})
    return build_opener(NoRedirect()).open(request, timeout=20)


def find_update(api_key: str) -> UpdateRelease | None:
    try:
        with open_ota(LATEST_URL, api_key) as response:
            raw = response.read(MAX_METADATA_BYTES + 1)
        if len(raw) > MAX_METADATA_BYTES:
            raise UpdateError("Thông tin bản cập nhật vượt kích thước cho phép.")
        metadata = json.loads(raw)
        if not isinstance(metadata, dict):
            raise ValueError("Expected a release object")
        tag = metadata["tag_name"]
        if not isinstance(tag, str):
            raise ValueError("Expected a version string")
        if metadata.get("draft") or metadata.get("prerelease") or version_key(tag) <= version_key(APP_VERSION):
            return None

        assets = metadata["assets"]
        if not isinstance(assets, list):
            raise ValueError("Expected a release assets list")
        installers = [asset for asset in assets
                      if isinstance(asset, dict) and str(asset.get("name", "")).lower().endswith(".exe")]
        if len(installers) != 1:
            raise UpdateError("Bản cập nhật cần có đúng một file cài đặt .exe.")
        asset = installers[0]
        digest = asset["digest"]
        size = asset["size"]
        url = asset["browser_download_url"]
        if not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-fA-F]{64}", digest):
            raise UpdateError("Máy chủ chưa cung cấp mã SHA-256 hợp lệ.")
        if type(size) is not int or not 0 < size <= MAX_INSTALLER_BYTES:
            raise UpdateError("Kích thước bộ cài OTA không hợp lệ.")
        if not isinstance(url, str):
            raise ValueError("Expected a download URL")
        parsed = urlsplit(url)
        origin = urlsplit(OTA_ORIGIN)
        if (parsed.scheme not in ("http", "https") or parsed.netloc != origin.netloc
                or not parsed.path.startswith("/api/installers/download/") or parsed.query or parsed.fragment):
            raise UpdateError("Đường dẫn tải bộ cài không thuộc máy chủ OTA.")
        # The reverse proxy can make the server advertise HTTP for an HTTPS endpoint.
        download_url = origin.geturl() + parsed.path
        notes = metadata.get("body")
        return UpdateRelease(
            tag.removeprefix("v"), download_url, size, digest[7:].lower(), notes if isinstance(notes, str) else ""
        )
    except HTTPError as exc:
        if exc.code == 404:
            return None
        raise http_error(exc) from None
    except (OSError, HTTPException, ValueError, KeyError):
        raise UpdateError("Không đọc được thông tin bản cập nhật. Hãy kiểm tra kết nối và thử lại.") from None


def http_error(exc: HTTPError) -> UpdateError:
    if exc.code in (401, 403):
        return UpdateAuthError("Máy chủ OTA từ chối khóa API. Hãy kiểm tra khóa và quyền truy cập.")
    return UpdateError(f"Máy chủ OTA trả về lỗi HTTP {exc.code}.")


def download_update(
    release: UpdateRelease, api_key: str, stop: Event, progress: Callable[[int], None] | None = None,
) -> Path:
    output = None
    verified = False
    try:
        directory = local_data_root() / "updates"
        directory.mkdir(parents=True, exist_ok=True)
        with open_ota(release.url, api_key) as response, tempfile.NamedTemporaryFile(
            prefix="AutoNextPageSetup-", suffix=".exe", dir=directory, delete=False
        ) as installer:
            output = Path(installer.name)
            digest = hashlib.sha256()
            received = 0
            while not stop.is_set() and (chunk := response.read(1024 * 1024)):
                if received == 0 and not chunk.startswith(b"MZ"):
                    raise UpdateError("File tải về không phải bộ cài Windows.")
                received += len(chunk)
                if received > release.size:
                    raise UpdateError("File tải về lớn hơn kích thước đã công bố.")
                digest.update(chunk)
                installer.write(chunk)
                if progress:
                    progress(received)
        if stop.is_set():
            raise UpdateError("Đã hủy tải bộ cài.")
        if received != release.size or digest.hexdigest() != release.sha256:
            raise UpdateError("Bộ cài tải về không khớp kích thước hoặc mã SHA-256.")
        verified = True
        return output
    except HTTPError as exc:
        raise http_error(exc) from None
    except (OSError, HTTPException, ValueError):
        raise UpdateError("Không tải được bộ cài. Hãy kiểm tra kết nối và dung lượng trống.") from None
    finally:
        if output is not None and not verified:
            output.unlink(missing_ok=True)


def launch_update(installer: Path) -> None:
    arguments = ["/SILENT", "/SP-", "/NORESTART", "/NORESTARTAPPLICATIONS", "/OTAUPDATE=1"]
    if getattr(sys, "frozen", False) and any(app_root().glob("unins*.exe")):
        arguments.append(f"/DIR={app_root()}")
    os.startfile(installer, arguments=subprocess.list2cmdline(arguments))


def cleanup_update(installer: Path) -> None:
    directory = local_data_root() / "updates"
    if (re.fullmatch(r"AutoNextPageSetup-[a-z0-9_]+\.exe", installer.name, re.IGNORECASE)
            and installer.parent.resolve() == directory.resolve()):
        installer.unlink(missing_ok=True)
