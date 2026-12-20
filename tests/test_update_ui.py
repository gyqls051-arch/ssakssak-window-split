"""앱 안 업데이트 화면·연결 시험 (오프스크린, 사용자 설정 폴더는 임시 폴더로 바꿔 쓴다)."""

from __future__ import annotations

import os
import sys
from unittest.mock import patch

import pytest

pytest.importorskip("cryptography")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from app import APP_VERSION, publisher_update as pu  # noqa: E402
from app.models import AppConfig, MonitorInfo, PixelRect  # noqa: E402
from app.win32_api import WindowOpResult  # noqa: E402
from app.ui.dialogs import UpdateDialog  # noqa: E402
from app.ui.theme import build_stylesheet, get_theme, init_app_font  # noqa: E402

NEW = {"kind": "new_version", "latest": "1.2.0", "message": "새 버전 v1.2.0이 있습니다.", "release_tag": "v1.2.0"}


def _app() -> QApplication:
    app = QApplication.instance() or QApplication(sys.argv[:1])
    init_app_font(app)
    app.setStyleSheet(build_stylesheet(get_theme("light")))
    return app


class FakeFlow(QObject):
    state_changed = Signal(str, dict)

    def __init__(self):
        super().__init__()
        self.state = "idle"
        self.calls = []

    @property
    def busy(self):
        return self.state in ("checking", "downloading", "installing")

    def start(self):
        self.calls.append("start")
        self.state = "checking"
        return True

    def cancel(self):
        self.calls.append("cancel")
        if self.state == "ready":
            self.state = "cancelled"
            self.state_changed.emit("cancelled", {})

    def confirm_install(self, minimized=False):
        self.calls.append(("confirm", minimized))
        self.state = "installing"
        return True


def _buttons(dlg):
    return {b.text().strip(): b for b in dlg.findChildren(QPushButton) if not b.isHidden()}


def _dialog(flow=None, decision=None, **kw):
    _app()
    return UpdateDialog(dict(decision or NEW), APP_VERSION, get_theme("light"), flow=flow, **kw)


def test_without_flow_the_button_opens_the_page_as_before():
    dlg = _dialog()
    names = _buttons(dlg)
    assert "GitHub에서 받기" in names and "지금 업데이트" not in names
    assert "7일 동안 안 보기" in names and "이 버전 건너뛰기" in names and "닫기" in names


def test_with_flow_the_main_button_is_update_now_and_keeps_the_other_choices():
    dlg = _dialog(FakeFlow())
    names = _buttons(dlg)
    assert "지금 업데이트" in names and "GitHub에서 받기" not in names
    assert {"닫기", "7일 동안 안 보기", "이 버전 건너뛰기"} <= set(names)


@pytest.mark.parametrize("decision", [{"kind": "killswitch", "message": "중지"}, {"kind": "manual_update", "latest": "1.2.0"}])
def test_other_kinds_never_offer_in_app_update(decision):
    names = _buttons(_dialog(FakeFlow(), decision))
    assert "지금 업데이트" not in names


def test_progress_ready_and_install_flow_on_screen():
    flow = FakeFlow()
    dlg = _dialog(flow)
    _buttons(dlg)["지금 업데이트"].click()
    assert flow.calls == ["start"]
    flow.state_changed.emit("checking", {})
    flow.state_changed.emit("downloading", {"done": 12 * 1024 * 1024, "total": 28 * 1024 * 1024})
    assert dlg._bar.isHidden() is False and dlg._bar.value() == 42
    names = _buttons(dlg)
    assert "취소" in names and "지금 업데이트" not in names and "7일 동안 안 보기" not in names
    assert "12MB / 28MB" in dlg._status.text()
    flow.state = "ready"
    flow.state_changed.emit("ready", {"version": "1.2.0"})
    names = _buttons(dlg)
    assert "설치하고 다시 켜기" in names and "나중에 하기" in names
    assert "그대로" in dlg._status.text() and "다시 켜져요" in dlg._status.text()
    names["설치하고 다시 켜기"].click()
    assert flow.calls[-1] == ("confirm", False)
    assert dlg._install_btn.isEnabled() is False  # 두 번 눌러도 한 번만


def test_duplicate_click_on_update_now_is_ignored_while_busy():
    flow = FakeFlow()
    dlg = _dialog(flow)
    button = _buttons(dlg)["지금 업데이트"]
    button.click()
    button.click()
    button.click()
    assert flow.calls == ["start"]


def test_cancel_goes_back_to_the_first_view_and_closing_while_downloading_cancels():
    flow = FakeFlow()
    dlg = _dialog(flow)
    _buttons(dlg)["지금 업데이트"].click()
    flow.state_changed.emit("downloading", {"done": 1, "total": 100})
    flow.state = "downloading"
    _buttons(dlg)["취소"].click()
    assert flow.calls[-1] == "cancel" and dlg._cancel_btn.isEnabled() is False
    flow.state = "cancelled"
    flow.state_changed.emit("cancelled", {})
    assert "지금 업데이트" in _buttons(dlg)
    flow.calls.clear()
    flow.state = "downloading"
    dlg.reject()
    assert flow.calls == ["cancel"]


def test_failure_keeps_the_running_version_and_offers_the_page():
    flow = FakeFlow()
    dlg = _dialog(flow)
    flow.state_changed.emit("failed", {"code": "bad_digest", "message": pu.FRIENDLY["bad_digest"]})
    names = _buttons(dlg)
    assert "다운로드 페이지 열기" in names and "다시 시도" not in names  # 파일이 다르면 다시 눌러도 같다
    text = dlg._status.text()
    assert pu.FRIENDLY["bad_digest"] in text and f"({APP_VERSION})은 그대로 켜져 있어요" in text
    flow.state_changed.emit("failed", {"code": "offline", "message": pu.FRIENDLY["offline"]})
    assert "다시 시도" in _buttons(dlg)


def test_page_button_after_failure_opens_only_the_official_release_page():
    opened = []
    flow = FakeFlow()
    dlg = _dialog(flow)
    flow.state_changed.emit("failed", {"code": "offline", "message": "x"})
    with patch("app.ui.dialogs.QDesktopServices.openUrl", side_effect=lambda url: opened.append(url.toString()) or True):
        _buttons(dlg)["다운로드 페이지 열기"].click()
    assert opened == ["https://github.com/gyqls051-arch/ssakssak-window-split/releases/latest"]


def test_closing_is_refused_while_the_install_is_being_handed_off():
    flow = FakeFlow()
    dlg = _dialog(flow)
    flow.state = "installing"
    dlg.show()
    dlg.reject()
    assert dlg.isVisible()
    dlg.hide()


# ---------------------------------------------------------------- 컨트롤러 연결

class _NoopBackend:
    def get_own_pid(self):
        return 9999

    def enumerate_monitors(self):
        return [MonitorInfo(0, r"\\.\DISPLAY1", True, PixelRect(0, 0, 1920, 1040), PixelRect(0, 0, 1920, 1080))]

    def enumerate_windows(self, include_tool_windows=False):
        return []

    def get_window_rects(self, hwnd):
        return None

    def is_window_alive(self, hwnd):
        return False

    def is_window_hung(self, hwnd):
        return False

    def restore_window(self, hwnd):
        return WindowOpResult(ok=True)

    def move_and_show_window(self, *a, **k):
        return WindowOpResult(ok=True)

    def minimize_window(self, hwnd):
        return WindowOpResult(ok=True)


@pytest.fixture()
def controller(tmp_path, monkeypatch):
    from app.storage import LoadResult
    from main import SsakWindowSplitController

    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    app = _app()
    cfg = AppConfig(promo_mode="off")
    cfg.ensure_nine_slots()
    with patch("main.Win32Backend", return_value=_NoopBackend()), \
         patch("main.load_config", return_value=LoadResult(config=cfg)), \
         patch("main.check_for_update") as check, \
         patch("app.hotkeys.GlobalHotkeyManager.reload", return_value=[]):
        ctrl = SsakWindowSplitController(app, start_minimized=True)
        ctrl.start()
        ctrl._check_mock = check
        yield ctrl
        ctrl._quitting = True
        ctrl._daily_timer.stop()


def test_no_flow_without_key_or_install(controller, monkeypatch):
    monkeypatch.setattr(pu, "PUBLIC_KEY", "")
    assert controller._update_flow_for_dialog() is None
    monkeypatch.setattr(pu, "PUBLIC_KEY", "ab" * 32)
    assert controller._update_flow_for_dialog() is None  # 개발 실행은 설치판이 아니다
    monkeypatch.setattr(pu, "installed_executable", lambda: "C:/x/SsakKimchiWindowSplit.exe")
    assert controller._update_flow_for_dialog() is not None


def test_daily_check_runs_once_a_day_and_quietly(controller):
    controller._check_mock.reset_mock()
    t0 = controller._last_auto_check
    controller._daily_update_tick(now=t0 + 3600)
    controller._daily_update_tick(now=t0 + 23 * 3600)
    assert controller._check_mock.call_count == 0
    controller._daily_update_tick(now=t0 + 24 * 3600 + 1)
    assert controller._check_mock.call_count == 1
    controller._daily_update_tick(now=t0 + 25 * 3600)
    assert controller._check_mock.call_count == 1  # 마지막 확인에서 다시 하루가 지나기 전에는 안 한다


def test_daily_check_respects_the_auto_check_switch(controller):
    from ssak_update import UpdateAlertPrefs

    controller._update_prefs = UpdateAlertPrefs(auto_check_enabled=False)
    controller._check_mock.reset_mock()
    controller._daily_update_tick(now=controller._last_auto_check + 25 * 3600)
    assert controller._check_mock.call_count == 1
    assert controller._check_mock.call_args.kwargs.get("prefs") is None  # 끈 사람은 사용 중지 안내만 본다


def test_new_version_in_tray_mode_shows_a_balloon_and_a_menu_item(controller):
    balloons = []
    controller._tray.show_balloon = lambda *a, **k: balloons.append((a, k))
    controller._on_update_result(dict(NEW), manual=False, safety_only=False)
    assert len(balloons) == 1 and balloons[0][1].get("is_update") is True and "v1.2.0" in balloons[0][0][1]
    labels = [a.text() for a in controller._tray._menu.actions()]
    assert any("v1.2.0" in t and "업데이트" in t or "받기" in t for t in labels)
    assert controller._tray._menu.actions()[0].text().endswith("(v1.2.0)")
    controller._tray.rebuild_menu(controller._config, controller._topo)  # 메뉴를 다시 만들어도 남는다
    assert controller._tray._menu.actions()[0].text().endswith("(v1.2.0)")


def test_daily_check_announces_each_version_once_without_a_window(controller):
    balloons, shown = [], []
    controller._tray.show_balloon = lambda *a, **k: balloons.append(k)
    with patch.object(UpdateDialog, "exec", lambda self: shown.append(1) or 0):
        for _ in range(3):
            controller._on_update_result(dict(NEW), manual=False, safety_only=False, scheduled=True)
        controller._on_update_result({**NEW, "latest": "1.3.0"}, manual=False, safety_only=False, scheduled=True)
    assert shown == [] and len(balloons) == 2


def test_offline_daily_check_stays_silent(controller):
    balloons, shown = [], []
    controller._tray.show_balloon = lambda *a, **k: balloons.append(k)
    with patch.object(UpdateDialog, "exec", lambda self: shown.append(1) or 0):
        controller._on_update_result({"kind": "error", "message": "인터넷"}, manual=False, safety_only=False, scheduled=True)
    assert balloons == [] and shown == [] and controller._tray._menu.actions()[0].text() != ""


def test_skipped_version_leaves_no_menu_item(controller):
    from ssak_update import UpdateAlertPrefs

    controller._update_prefs = UpdateAlertPrefs(skipped_version="1.2.0")
    controller._on_update_result(dict(NEW), manual=False, safety_only=False)
    assert controller._pending_update is None
    assert not any("v1.2.0" in a.text() for a in controller._tray._menu.actions())


def test_snoozed_version_keeps_the_menu_item_but_shows_no_window(controller):
    import time as _t
    from ssak_update import UpdateAlertPrefs

    shown = []
    controller._update_prefs = UpdateAlertPrefs(snooze_until=_t.time() + 86400)
    with patch.object(UpdateDialog, "exec", lambda self: shown.append(1) or 0):
        controller._on_update_result(dict(NEW), manual=False, safety_only=False)
    assert shown == [] and controller._pending_update is not None
    assert any("v1.2.0" in a.text() for a in controller._tray._menu.actions())


def test_balloon_click_and_menu_item_open_the_update_window(controller):
    shown = []
    controller._on_update_result(dict(NEW), manual=False, safety_only=False)
    with patch.object(UpdateDialog, "exec", lambda self: shown.append(1) or 0):
        controller._tray._last_balloon_is_update = True
        controller._tray._on_message_clicked()
        assert shown == [1]
        controller._tray._on_message_clicked()  # 업데이트가 아닌 말풍선 뒤에는 열지 않는다
        assert shown == [1]
        controller._tray._menu.actions()[0].trigger()
        assert shown == [1, 1]


def test_hand_off_saves_everything_and_quits_without_the_exit_promo(controller):
    saved, promo = [], []
    controller._safe_save_config = lambda manual=False: saved.append(1) or True
    controller._show_promo_dialog = lambda: promo.append(1)
    controller._quit_for_update()
    assert saved and promo == [] and controller._quitting is True


def test_hand_off_does_not_write_while_saving_is_locked(controller):
    saved = []
    controller._save_locked = True
    controller._safe_save_config = lambda manual=False: saved.append(1) or True
    controller._quit_for_update()
    assert saved == [] and controller._quitting is True


def test_result_note_after_update_is_shown_once_and_cleared(controller, tmp_path, monkeypatch):
    toasts = []
    controller._notify_toast = lambda m, is_warning=False: toasts.append((m, is_warning))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    from app.update_flow import update_cache_dir

    root = update_cache_dir()
    assert str(root).startswith(str(tmp_path))
    (root / "verified-x" / "previous").mkdir(parents=True)
    pu.atomic_json(root / "state.json", {"highest": APP_VERSION, "installed": APP_VERSION, "notice": "installed"})
    controller._announce_update_outcome()
    assert len(toasts) == 1 and APP_VERSION in toasts[0][0] and "그대로" in toasts[0][0]
    assert "notice" not in pu.read_state(root) and not (root / "verified-x" / "previous").exists()
    controller._announce_update_outcome()
    assert len(toasts) == 1
    pu.atomic_json(root / "state.json", {"highest": "9.9.9", "failed": "9.9.9", "notice": "failed"})
    controller._announce_update_outcome()
    assert toasts[-1][1] is True and "이전 버전" in toasts[-1][0]
    assert pu.read_state(root)["failed"] == "9.9.9"  # 실패 기록은 남겨 같은 버전을 되풀이하지 않는다
