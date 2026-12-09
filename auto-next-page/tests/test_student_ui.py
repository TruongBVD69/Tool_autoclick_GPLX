import subprocess
import sys
from contextlib import contextmanager, suppress
from datetime import date, timedelta
from pathlib import Path
from tkinter import TclError
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="The desktop app uses Windows Tk and DPAPI")


@contextmanager
def student_app(monkeypatch, tmp_path):
    import student_login

    monkeypatch.setattr(student_login, "local_data_root", lambda: tmp_path)
    monkeypatch.setattr(student_login.StudentLogin, "check_for_update", lambda self: None)
    original_refresh = student_login.StudentLogin.refresh
    monkeypatch.setattr(student_login.StudentLogin, "refresh", lambda self: None)
    apply_style = student_login.apply_style

    def style_at_high_dpi(root, theme):
        root.tk.call("tk", "scaling", 2.0)
        apply_style(root, theme)

    monkeypatch.setattr(student_login, "apply_style", style_at_high_dpi)
    window = student_login.StudentLogin()
    window.attributes("-alpha", 0.0)
    window.state("normal")
    window.geometry("900x640")
    window.count.set("2")
    window.show_students()
    window.update()
    monkeypatch.setattr(student_login.StudentLogin, "refresh", original_refresh)
    try:
        yield window
    finally:
        with suppress(TclError):
            window.destroy()


def start_two_students(app, monkeypatch):
    import student_login

    monkeypatch.setattr(student_login, "Thread", Mock())
    for index, (_, account, password, _) in enumerate(app.students[:2]):
        account.insert(0, f"demo-{index}")
        password.insert(0, "demo-password")
    app.start()


def test_student_controls_at_150_percent_throughout_a_session(tmp_path):
    # Run with a fresh Tcl interpreter to isolate Tk from other GUI tests.
    subprocess.run([sys.executable, str(Path(__file__).resolve()), str(tmp_path)], check=True, timeout=30)


def test_study_time_survives_both_exit_actions_and_resets_next_day(tmp_path):
    for phase in ("first-close", "resume-close", "next-day"):
        subprocess.run([sys.executable, str(Path(__file__).resolve()), str(tmp_path), phase], check=True, timeout=30)


def check_student_controls(app, monkeypatch):
    import student_login

    app.students[0][3].set("Nhập đủ tài khoản và mật khẩu.")
    app.update()
    tools = app.scan_buttons[0].master
    assert tools.grid_info()["row"] == 1
    for action in tools.winfo_children():
        assert action.winfo_ismapped()
        assert action.winfo_width() == action.winfo_reqwidth()
    empty_label = app.card_empty_labels[0]
    assert int(empty_label.cget("wraplength")) == empty_label.winfo_width()

    start_two_students(app, monkeypatch)
    assert app.running.is_set()
    app.students[0][3].set("Đã đăng nhập")
    assert app.card_badges[0]._text == "Đang học"
    app.toggle_monitor()
    assert app.card_badges[0]._text == "Tạm dừng"
    assert not app.running.is_set()
    app.toggle_monitor()
    assert app.card_badges[0]._text == "Đang học"
    assert app.running.is_set()

    account, password = app.students[0][1:3]
    assert str(account.entry.cget("state")) == "disabled"
    assert str(password.entry.cget("state")) == "disabled"
    monkeypatch.setattr(student_login.messagebox, "askyesno", lambda *args, **kwargs: True)
    app.clear_student(0)
    assert account.get() == password.get() == ""
    assert str(password.entry.cget("state")) == "disabled"
    assert app.card_badges[0]._text == "Sẵn sàng"
    app.save_settings()
    _, saved, _, _ = student_login.load_student_state(app.settings_path)
    assert saved[:2] == [("", ""), ("demo-1", "demo-password")]


def check_study_time(monkeypatch, path, phase):
    import student_login
    import student_navigation
    from student_settings import StudyDay

    first_day = date(2026, 12, 9)
    current_day = first_day + timedelta(days=1) if phase == "next-day" else first_day

    class SessionDate(date):
        @classmethod
        def today(cls):
            return current_day

    monkeypatch.setattr(student_login, "date", SessionDate)
    monkeypatch.setattr(student_navigation, "date", SessionDate)
    thread = Mock()
    monkeypatch.setattr(student_login, "Thread", thread)

    with student_app(monkeypatch, path) as app:
        app.count.set("1")
        app.show_students()
        if phase == "first-close":
            app.students[0][1].insert(0, "demo-0")
            app.students[0][2].insert(0, "demo-password")
        expected = 34 if phase == "resume-close" else 0
        assert app.study_views[0][2].get() == expected
        if expected:
            assert "34 giây" in app.study_views[0][1].get()
        app.start()
        saved_day = thread.call_args.kwargs["args"][1].get("demo-0")
        assert student_navigation.CountdownStudy(saved_day).day.seconds == expected
        if phase == "next-day":
            return

        seconds = expected + 34

        def finish_worker():
            app.updates.put((0, student_login.StudyUpdate("demo-0", StudyDay(current_day, seconds))))
            return False

        # Put the final sample into the queue after refresh has already drained it once.
        app.worker.is_alive.side_effect = finish_worker
        if phase == "first-close":
            app.exit_button._command()
        else:
            app.tk.call(app.protocol("WM_DELETE_WINDOW"))
        if phase == "resume-close":
            with monkeypatch.context() as failure:
                failure.setattr(student_login, "save_students", Mock(side_effect=OSError))
                app.refresh()
            assert app.winfo_exists()
            assert app.study_dirty
            assert not app.stop.is_set()
            app.tk.call(app.protocol("WM_DELETE_WINDOW"))
        app.refresh()
        _, _, _, study_days = student_login.load_student_state(app.settings_path)
        assert study_days["demo-0"] == StudyDay(first_day, seconds)


if __name__ == "__main__":
    with pytest.MonkeyPatch.context() as patch:
        path = Path(sys.argv[1])
        if len(sys.argv) == 3:
            check_study_time(patch, path, sys.argv[2])
        else:
            with student_app(patch, path) as app:
                check_student_controls(app, patch)
