"""2차 독립 검토(2026-12-18, REVIEW-2.md)에서 재현된 문제의 회귀 시험.

삭제·저장 길이 한 곳(main.py `_confirm_clear_slot` · `_change_slot`)으로 모였는지도 함께 본다.
실제 창·모니터·마우스를 건드리지 않는다 (offscreen Qt + 모의 Win32 + 임시 설정 파일).
"""

from __future__ import annotations

import os
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QDialog

from app.models import AppConfig, MonitorInfo, PixelRect
from app.monitor import monitor_signature
from app.storage import load_config, save_config

from test_split_v2 import (  # noqa: E402
    _cleanup_widgets,  # noqa: F401  (autouse 정리 도구)
    _dialog,
    _mons,
    _Session,
)
from test_split_v2_fix1 import (  # noqa: E402
    _config_1_and_2,
    _confirm,
    _failing_save,
    _FakeCapture,
    _rule,
    _set_monitors,
)


def _toasts(ctrl) -> list:
    got: list = []
    ctrl._notify_toast = lambda m, is_warning=False: got.append((m, is_warning))  # type: ignore[method-assign]
    return got


def _clear_dialog_kwargs(confirm_patch) -> dict:
    return confirm_patch.call_args_list[0].kwargs


# ───────── 높음 · 설정 창의 '비우기'가 모니터를 막 연결한 직후 이전 구성을 지우던 문제 ─────────


def test_settings_window_clear_uses_the_current_topology_after_connecting_a_monitor(tmp_path) -> None:
    path = tmp_path / "c.json"
    save_config(_config_1_and_2(), path)
    with _Session(path) as ctrl:
        win = ctrl._ensure_settings()
        win.select_slot(1)
        assert win._topo == "1모니터" and ctrl._topo == "1모니터"  # 설정 창도 1대로 알고 있다
        _set_monitors(ctrl, 2)  # 모니터를 막 연결 (신호 150ms 전)
        with _confirm(True) as confirm:
            win._confirm_clear_slot()
        assert "2모니터" in _clear_dialog_kwargs(confirm)["message"]  # 묻는 글도 지금 구성 기준
        slot = ctrl._config.get_slot(1)
        assert "1모니터" in slot.layouts_by_topology and "2모니터" not in slot.layouts_by_topology
    assert "1모니터" in load_config(path).config.get_slot(1).layouts_by_topology  # 디스크의 1대용도 살아 있다


def test_settings_window_and_pad_ask_the_same_question_and_clear_the_same_way(tmp_path) -> None:
    """같은 상황에서 패드와 설정 창이 같은 확인 글·같은 버튼·같은 결과를 낸다 (삭제 경로는 한 곳)."""
    asked: list[dict] = []
    results: list[set] = []
    for origin in ("pad", "settings"):
        path = tmp_path / f"{origin}.json"
        save_config(_config_1_and_2(), path)
        with _Session(path) as ctrl:
            _set_monitors(ctrl, 3)  # 3대용은 없고 2대용이 대신 쓰이는 상황
            win = ctrl._ensure_settings()
            win.select_slot(1)
            with _confirm(True) as confirm:
                if origin == "pad":
                    ctrl._pad.slot_clear_requested.emit(1)
                else:
                    win._confirm_clear_slot()
            asked.append({k: v for k, v in _clear_dialog_kwargs(confirm).items() if k not in ("theme", "parent")})
            results.append(set(ctrl._config.get_slot(1).layouts_by_topology))
    assert asked[0] == asked[1]
    assert results[0] == results[1] == {"1모니터"}


def test_settings_window_has_no_deletion_logic_of_its_own() -> None:
    """설정 창은 요청만 내보낸다: 배치를 지우는 코드가 두 군데로 갈라지지 않게 한다."""
    import inspect

    from app.ui.settings import SettingsWindow

    src = inspect.getsource(SettingsWindow._confirm_clear_slot)
    assert "layouts_by_topology" not in src and "ConfirmDialog" not in src
    assert "slot_clear_requested" in src


def test_clear_with_nothing_to_delete_does_not_ask(tmp_path) -> None:
    path = tmp_path / "c.json"
    cfg = AppConfig()
    cfg.ensure_nine_slots()
    save_config(cfg, path)
    with _Session(path) as ctrl:
        toasts = _toasts(ctrl)
        with _confirm(True) as confirm:
            ctrl._confirm_clear_slot(1)
        assert not confirm.called and any("지울 배치가 없습니다" in m for m, _ in toasts)


# ───────── 높음 · 저장에 실패한 삭제가 다음 자동 저장에 실려 디스크에서도 사라지던 문제 ─────────


def test_failed_clear_is_rolled_back_and_not_saved_by_a_later_autosave(tmp_path) -> None:
    path = tmp_path / "c.json"
    save_config(_config_1_and_2(), path)
    with _Session(path) as ctrl:
        toasts = _toasts(ctrl)
        p1, p2 = _failing_save(ctrl)
        with p1, p2, _confirm(True):
            ctrl._confirm_clear_slot(1)
        slot = ctrl._config.get_slot(1)
        assert "1모니터" in slot.layouts_by_topology  # 메모리도 원래대로
        assert any(w and "되돌렸습니다" in m for m, w in toasts)
        assert not any("비웠습니다" in m for m, _ in toasts)
        ctrl._save_pad_collapsed(True)  # 쓰기가 되살아난 뒤 첫 자동 저장 (패드 접기)
        ctrl._save_pad_collapsed(False)
    assert "1모니터" in load_config(path).config.get_slot(1).layouts_by_topology  # 디스크에서도 그대로


def test_failed_clear_all_and_failed_rename_and_failed_capture_save_all_roll_back(tmp_path) -> None:
    path = tmp_path / "c.json"
    cfg = _config_1_and_2()
    cfg.get_slot(1).name = "편집"
    save_config(cfg, path)
    with _Session(path) as ctrl:
        slot = ctrl._config.get_slot(1)
        p1, p2 = _failing_save(ctrl)
        with p1, p2:
            with _confirm(True, alternative=True):
                ctrl._confirm_clear_slot(1)
            assert set(slot.layouts_by_topology) == {"1모니터", "2모니터"} and slot.name == "편집"
            with patch("main.TextPromptDialog") as prompt:
                prompt.return_value.exec.return_value = QDialog.DialogCode.Accepted
                prompt.return_value.text.return_value = "바뀐 이름"
                ctrl._rename_slot(1)
            assert slot.name == "편집"
            fake = _FakeCapture("1모니터", [_rule("new.exe")])
            with patch("main.CaptureDialog", return_value=fake):
                ctrl.open_capture_dialog(1)
            assert [r.exe_name for r in slot.layouts_by_topology["1모니터"]] == ["one.exe"] and slot.name == "편집"
        assert ctrl._config.get_slot(1) is slot  # 같은 객체를 되돌렸다 (다른 곳이 쥔 참조가 유효)
        ctrl._save_pad_collapsed(True)
    back = load_config(path).config.get_slot(1)
    assert back.name == "편집" and set(back.layouts_by_topology) == {"1모니터", "2모니터"}
    assert [r.exe_name for r in back.layouts_by_topology["1모니터"]] == ["one.exe"]


def test_locked_save_also_rolls_the_change_back(tmp_path) -> None:
    """읽기 잠금(깨진 설정을 지키는 상태)에서도 같은 규칙: 저장 못 하면 되돌린다."""
    path = tmp_path / "c.json"
    save_config(_config_1_and_2(), path)
    with _Session(path) as ctrl:
        ctrl._save_locked = True
        with _confirm(True):
            ctrl._confirm_clear_slot(1)
        assert "1모니터" in ctrl._config.get_slot(1).layouts_by_topology


def test_successful_clear_still_saves_and_reports(tmp_path) -> None:
    path = tmp_path / "c.json"
    save_config(_config_1_and_2(), path)
    with _Session(path) as ctrl:
        toasts = _toasts(ctrl)
        with _confirm(True):
            ctrl._confirm_clear_slot(1)
        assert any("비웠습니다" in m and not w for m, w in toasts)
    assert "1모니터" not in load_config(path).config.get_slot(1).layouts_by_topology


# ───────── 주의 · '현재 구성만 비우기' 버튼이 실제로 지워지는 구성과 달랐던 문제 ─────────


def test_button_names_the_layout_that_will_actually_be_removed(tmp_path) -> None:
    path = tmp_path / "c.json"
    cfg = AppConfig()
    cfg.ensure_nine_slots()
    cfg.get_slot(1).set_rules_for_topology("1모니터", [_rule("one.exe")])
    save_config(cfg, path)
    with _Session(path) as ctrl:
        _set_monitors(ctrl, 2)  # 2대용은 없고 1대용이 대신 쓰인다
        with _confirm(False) as confirm:
            ctrl._confirm_clear_slot(1)
        label = _clear_dialog_kwargs(confirm)["confirm_label"]
        assert "1모니터" in label and "2모니터" not in label
        _set_monitors(ctrl, 1)  # 자기 구성의 배치가 있으면 그 구성을 적는다
        with _confirm(False) as confirm:
            ctrl._confirm_clear_slot(1)
        assert "1모니터" in _clear_dialog_kwargs(confirm)["confirm_label"]


def test_clearing_the_only_fallback_layout_deletes_exactly_what_the_button_said(tmp_path) -> None:
    path = tmp_path / "c.json"
    cfg = AppConfig()
    cfg.ensure_nine_slots()
    cfg.get_slot(1).set_rules_for_topology("1모니터", [_rule("one.exe")])
    save_config(cfg, path)
    with _Session(path) as ctrl:
        _set_monitors(ctrl, 2)
        with _confirm(True) as confirm:
            ctrl._confirm_clear_slot(1)
        said = _clear_dialog_kwargs(confirm)["confirm_label"]
        assert "1모니터" in said
        assert ctrl._config.get_slot(1).layouts_by_topology == {}  # 말한 대로 1대용이 지워졌다


# ───────── 주의 · 같은 대수로 모니터를 바꿔 끼우면 옛 장치 기준으로 저장하던 문제 ─────────


def _swapped_mons(n: int = 3) -> list[MonitorInfo]:
    mons = _mons(n)
    last = mons[-1]
    mons[-1] = MonitorInfo(last.index, "\\\\.\\DISPLAY4", last.is_primary, last.work_rect, last.monitor_rect)
    return mons


def test_replacing_a_monitor_with_another_device_while_saving_stops_the_save(tmp_path) -> None:
    path = tmp_path / "c.json"
    cfg = AppConfig()
    cfg.ensure_nine_slots()
    cfg.get_slot(1).set_rules_for_topology("3모니터", [_rule("keep.exe")])
    save_config(cfg, path)
    with _Session(path) as ctrl:
        _set_monitors(ctrl, 3)
        ctrl._refresh_monitors()
        toasts = _toasts(ctrl)
        fake = _FakeCapture(
            "3모니터",
            [_rule("new.exe")],
            during=lambda: ctrl._backend.enumerate_monitors.__setattr__("return_value", _swapped_mons(3)),
        )
        with patch("main.CaptureDialog", return_value=fake):
            ctrl.open_capture_dialog(1)
        assert [r.exe_name for r in ctrl._config.get_slot(1).layouts_by_topology["3모니터"]] == ["keep.exe"]
        assert any(w and "다른 장치" in m for m, w in toasts)
    assert [r.exe_name for r in load_config(path).config.get_slot(1).layouts_by_topology["3모니터"]] == ["keep.exe"]


def test_save_still_works_when_the_same_devices_are_connected(tmp_path) -> None:
    path = tmp_path / "c.json"
    cfg = AppConfig()
    cfg.ensure_nine_slots()
    save_config(cfg, path)
    with _Session(path) as ctrl:
        _set_monitors(ctrl, 3)
        ctrl._refresh_monitors()
        fake = _FakeCapture("3모니터", [_rule("new.exe")], monitors=_mons(3))
        with patch("main.CaptureDialog", return_value=fake):
            ctrl.open_capture_dialog(1)
    assert [r.exe_name for r in load_config(path).config.get_slot(1).layouts_by_topology["3모니터"]] == ["new.exe"]


def test_monitor_signature_tells_devices_apart_even_with_the_same_count() -> None:
    assert monitor_signature(_mons(3)) == monitor_signature(_mons(3))
    assert monitor_signature(_mons(3)) != monitor_signature(_swapped_mons(3))
    moved = _mons(2)
    moved[1] = MonitorInfo(1, moved[1].device_name, False, PixelRect(0, 1080, 1920, 2120), PixelRect(0, 1080, 1920, 2160))
    assert monitor_signature(_mons(2)) != monitor_signature(moved)  # 같은 장치라도 배치가 옮겨지면 다르다


def test_real_capture_dialog_records_its_monitor_signature() -> None:
    dlg = _dialog(monitors=_mons(3))
    assert dlg.monitor_signature == monitor_signature(_mons(3))
