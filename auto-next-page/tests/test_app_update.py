import hashlib
import io
import json
import sys
from pathlib import Path
from threading import Event
from urllib.error import HTTPError

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import app_update


INSTALLER = b"MZ simulated Windows installer"
INSTALLER_URL = app_update.OTA_ORIGIN + "/api/installers/download/AutoNextPage/windows/stable/2.10.0/setup.exe/"
SHA256 = hashlib.sha256(INSTALLER).hexdigest()


@pytest.fixture
def metadata(monkeypatch):
    release = {
        "tag_name": "v2.10.0",
        "body": "Ghi chú phiên bản\n- Tự cập nhật",
        "prerelease": False,
        "draft": False,
        "assets": [{
            "name": "setup.exe",
            "size": len(INSTALLER),
            "digest": "sha256:" + SHA256,
            "browser_download_url": INSTALLER_URL,
        }],
    }

    def open_ota(url, api_key):
        assert api_key == "test-key"
        if url == app_update.LATEST_URL:
            return io.BytesIO(json.dumps(release).encode())
        assert url == INSTALLER_URL
        return io.BytesIO(INSTALLER)

    monkeypatch.setattr(app_update, "APP_VERSION", "2.9.0")
    monkeypatch.setattr(app_update, "open_ota", open_ota)
    return release


def test_downloads_newer_windows_installer(metadata, monkeypatch, tmp_path):
    monkeypatch.setattr(app_update, "local_data_root", lambda: tmp_path)
    release = app_update.find_update("test-key")
    assert release.version == "2.10.0"
    assert release.notes == metadata["body"]
    progress = []
    installer = app_update.download_update(release, "test-key", Event(), progress.append)
    assert installer.suffix == ".exe"
    assert installer.read_bytes() == INSTALLER
    assert progress == [len(INSTALLER)]
    app_update.cleanup_update(installer)
    assert not installer.exists()


@pytest.mark.parametrize("tag", ["v2.8.9", "v2.9.0", "v2.9.0.0"])
def test_ignores_older_or_installed_version(metadata, tag):
    metadata["tag_name"] = tag
    assert app_update.find_update("test-key") is None


def test_upgrades_an_http_download_link_on_the_ota_host_to_https(metadata):
    metadata["assets"][0]["browser_download_url"] = INSTALLER_URL.replace("https:", "http:", 1)
    release = app_update.find_update("test-key")
    assert release.url == INSTALLER_URL


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("digest", ""),
        ("size", True),
        ("browser_download_url", "http://other.example/api/installers/download/setup.exe"),
        ("browser_download_url", INSTALLER_URL + "?api_key=unexpected"),
    ],
)
def test_refuses_invalid_or_untrusted_metadata(metadata, key, value):
    metadata["assets"][0][key] = value
    with pytest.raises(app_update.UpdateError):
        app_update.find_update("test-key")


def test_bad_digest_removes_partial_download(metadata, monkeypatch, tmp_path):
    monkeypatch.setattr(app_update, "local_data_root", lambda: tmp_path)
    metadata["assets"][0]["digest"] = "sha256:" + "0" * 64
    release = app_update.find_update("test-key")
    with pytest.raises(app_update.UpdateError, match="SHA-256"):
        app_update.download_update(release, "test-key", Event())
    assert not list((tmp_path / "updates").iterdir())


def test_cleanup_keeps_files_outside_the_update_directory(monkeypatch, tmp_path):
    monkeypatch.setattr(app_update, "local_data_root", lambda: tmp_path)
    unrelated = tmp_path / "AutoNextPageSetup-other.exe"
    unrelated.touch()
    app_update.cleanup_update(unrelated)
    assert unrelated.exists()


@pytest.mark.skipif(sys.platform != "win32", reason="The desktop app uses Windows Tk features")
def test_details_button_shows_and_hides_the_release_notes(metadata, monkeypatch, tmp_path):
    from tkinter import Text, ttk
    from student_login import StudentLogin

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(StudentLogin, "check_for_update", lambda self: None)
    release = app_update.find_update("test-key")
    app = StudentLogin()
    try:
        app.attributes("-alpha", 0.0)
        app.update()
        app.show_update_download(release)
        dialog = app.update_dialog
        dialog.attributes("-alpha", 0.0)
        app.update()
        content = dialog.winfo_children()[0]
        panel = next(widget for widget in content.winfo_children() if isinstance(widget, ttk.Frame))
        button = next(widget for widget in content.winfo_children() if isinstance(widget, ttk.Button))
        notes = next(widget for widget in panel.winfo_children()[0].winfo_children() if isinstance(widget, Text))
        assert not notes.winfo_ismapped()

        button.invoke()
        app.update()
        assert notes.winfo_ismapped()
        assert notes.get("1.0", "end-1c") == metadata["body"]
        assert str(button["text"]) == "Ẩn chi tiết phiên bản"

        button.invoke()
        app.update()
        assert not notes.winfo_ismapped()
    finally:
        app.destroy()


@pytest.mark.parametrize("status", [401, 403])
def test_rejected_keys_show_a_clear_error(monkeypatch, status):
    def reject(url, _api_key):
        raise HTTPError(url, status, "denied", {}, None)

    monkeypatch.setattr(app_update, "open_ota", reject)
    with pytest.raises(app_update.UpdateError, match="API"):
        app_update.find_update("bad-key")
