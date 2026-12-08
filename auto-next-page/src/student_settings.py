from __future__ import annotations

import ctypes
import json
import os
import tempfile
from ctypes import wintypes
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from course_catalog import DEFAULT_DAILY_LIMIT_SECONDS, CourseCatalog, catalog_from_dict, catalog_to_dict

STUDENT_LIMIT = 4
CRYPTPROTECT_UI_FORBIDDEN = 1


@dataclass(frozen=True)
class StudyDay:
    day: date
    seconds: int = 0

    def seconds_on(self, day: date) -> int:
        return self.seconds if self.day == day else 0


class DataBlob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(wintypes.BYTE))]


def _dpapi(data: bytes, *, protect: bool) -> bytes:
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    operation = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    operation.argtypes = (
        ctypes.POINTER(DataBlob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
        ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DataBlob),
    )
    operation.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = (wintypes.HLOCAL,)
    kernel32.LocalFree.restype = wintypes.HLOCAL

    buffer = ctypes.create_string_buffer(data)
    source = DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(wintypes.BYTE)))
    result = DataBlob()
    if not operation(ctypes.byref(source), None, None, None, None, CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(result)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        kernel32.LocalFree(result.data)


def load_student_state(
    path: Path,
) -> tuple[int, list[tuple[str, str]], list[CourseCatalog | None], dict[str, StudyDay]]:
    try:
        encrypted = path.read_bytes()
    except FileNotFoundError:
        return 1, [("", "")] * STUDENT_LIMIT, [None] * STUDENT_LIMIT, {}

    data = json.loads(_dpapi(encrypted, protect=False))
    if not isinstance(data, dict):
        raise ValueError("Invalid student settings")
    count = data.get("count")
    students = data.get("students")
    if (type(count) is not int or not 1 <= count <= STUDENT_LIMIT
            or not isinstance(students, list) or len(students) != STUDENT_LIMIT
            or any(not isinstance(pair, list) or len(pair) != 2
                   or not all(isinstance(value, str) for value in pair) for pair in students)):
        raise ValueError("Invalid student settings")
    raw_catalogs = data.get("catalogs", [None] * STUDENT_LIMIT)
    if (not isinstance(raw_catalogs, list) or len(raw_catalogs) != STUDENT_LIMIT
            or any(item is not None and not isinstance(item, dict) for item in raw_catalogs)):
        raise ValueError("Invalid student catalogs")
    catalogs = [catalog_from_dict(item) if item is not None else None for item in raw_catalogs]
    days = {}
    raw_days = data.get("study_days", {})
    if isinstance(raw_days, dict):
        for account, _ in students:
            record = raw_days.get(account)
            if account and isinstance(record, dict) and type(record.get("seconds")) is int:
                try:
                    day = date.fromisoformat(record.get("date", ""))
                except (TypeError, ValueError):
                    continue
                days[account] = StudyDay(day, max(0, min(DEFAULT_DAILY_LIMIT_SECONDS, record["seconds"])))
    return count, [(account, password) for account, password in students], catalogs, days


def save_students(
    path: Path, count: int, students: list[tuple[str, str]], catalogs: list[CourseCatalog | None],
    study_days: dict[str, StudyDay] | None = None,
) -> None:
    if study_days is None:
        _, _, _, study_days = load_student_state(path)
    payload = {
        "count": count,
        "students": students,
        "catalogs": [catalog_to_dict(catalog) if catalog is not None else None for catalog in catalogs],
        "study_days": {
            account: {"date": study_days[account].day.isoformat(), "seconds": study_days[account].seconds}
            for account, _ in students if account and account in study_days
        },
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    save_protected_data(path, data)


def load_ota_key(path: Path) -> str:
    try:
        encrypted = path.read_bytes()
    except FileNotFoundError:
        return ""
    return _dpapi(encrypted, protect=False).decode("utf-8")


def save_ota_key(path: Path, key: str) -> None:
    save_protected_data(path, key.encode("utf-8"))


def save_protected_data(path: Path, data: bytes) -> None:
    encrypted = _dpapi(data, protect=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
    try:
        temporary.write_bytes(encrypted)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
