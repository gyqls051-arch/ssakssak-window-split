"""3차 독립 검토(2026-12-18, REVIEW-3.md) 회귀 시험 + 쓰기 실패를 무작위로 끼워 넣는 시험.

원칙: 메모리의 설정은 '파일에 쓰기까지 성공한 상태'뿐이다. 쓰기에 실패하면 오류창을 열기 전에 되돌려서,
오류창 안에서 도는 어떤 타이머도 미확정 변경을 파일에 쓸 수 없다. 설정을 파일에 쓰는 함수는 하나다.
실제 창·모니터·마우스를 건드리지 않는다 (offscreen Qt + 모의 Win32 + 임시 설정 파일).
"""

from __future__ import annotations

import inspect
import json
import os
import random
import re
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog

import main as main_module
from app.models import AppConfig
from app.storage import load_config, save_config as real_save_config

from test_split_v2 import TOPO, _cfg, _cleanup_widgets, _Session  # noqa: E402,F401
from test_split_v2_fix1 import _config_1_and_2, _confirm, _FakeCapture, _rule, _set_monitors  # noqa: E402


def _file(path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _memory_as_file(ctrl, tmp_path) -> dict:
    probe = tmp_path / "memory-probe.json"
    real_save_config(ctrl._config, probe)
    return _file(probe)


def _without_session_state(data: dict) -> dict:
    """창 위치·접힘 같은 '지금 화면의 사실'은 저장 실패 때 되돌리지 않으므로 비교에서 뺀다 (FIX-4)."""
    return {k: v for k, v in data.items() if k not in main_module._SESSION_ONLY_FIELDS}


class _Disk:
    """쓰기를 가로채 실패를 끼워 넣고, 마지막으로 '성공한' 파일 내용을 기억한다."""

    def __init__(self, path, fail=lambda: False) -> None:
        self.path = path
        self.fail = fail
        self.writes = 0
        self.failures = 0

    def __call__(self, config):
        if self.fail():
            self.failures += 1
            raise OSError("disk full")
        self.writes += 1
        return real_save_config(config, self.path)


def _session_with_disk(path, disk: _Disk):
    session = _Session(path)

    class _Wrapped:
        def __enter__(self_inner):
            ctrl = session.__enter__()
            self_inner.patch = patch("main.save_config", side_effect=disk)
            self_inner.patch.start()
            return ctrl

        def __exit__(self_inner, *exc):
            self_inner.patch.stop()
            session.__exit__(*exc)

    return _Wrapped()


# ───────── 높음 · 저장 오류창이 떠 있는 동안 위치 저장 타이머가 되돌린 삭제를 파일에 확정하던 문제 ─────────


def test_timer_firing_inside_the_error_dialog_cannot_commit_a_rolled_back_clear(tmp_path) -> None:
    path = tmp_path / "c.json"
    save_config_file = _cfg()
    real_save_config(save_config_file, path)
    state = {"first": True}
    disk = _Disk(path, fail=lambda: state.pop("first", False))  # 첫 쓰기만 실패
    with _session_with_disk(path, disk) as ctrl:
        win = ctrl._ensure_settings()
        win.show()
        seen: list = []

        def during_error_dialog() -> None:
            # 설정 창 위치 저장 타이머와 패드 위치 저장이 오류창이 열린 채로 돈다
            win._config.settings_geometry = [1, 2, 3, 4]
            win.window_state_changed.emit()
            ctrl._save_pad_position(5, 6)
            seen.append(ctrl._config.get_slot(1).active_rule_count(TOPO))

        err = MagicMock()
        err.exec.side_effect = during_error_dialog
        with patch("main.ErrorReportDialog", return_value=err), _confirm(True):
            ctrl._confirm_clear_slot(1)
        assert seen == [1]  # 오류창이 뜬 시점에 메모리는 이미 확정 상태(A 있음)
        assert ctrl._config.get_slot(1).active_rule_count(TOPO) == 1
        assert [r.exe_name for r in load_config(path).config.get_slot(1).layouts_by_topology[TOPO]] == ["A.exe"]
        assert _without_session_state(_memory_as_file(ctrl, tmp_path)) == _without_session_state(_file(path))


# ───────── 높음 · 설정 창의 개별 규칙 삭제가 쓰기 실패 뒤 패드 접기로 확정되던 문제 ─────────


def test_failed_rule_delete_in_settings_is_reverted_and_not_announced(tmp_path) -> None:
    path = tmp_path / "c.json"
    real_save_config(_cfg(), path)
    disk = _Disk(path, fail=lambda: True)
    with _session_with_disk(path, disk) as ctrl:
        win = ctrl._ensure_settings()
        win.show()
        win.select_slot(1)
        toasts: list = []
        win.show_toast = lambda m, is_warning=False, undo_callback=None: toasts.append(m)  # type: ignore[method-assign]
        with patch("main.ErrorReportDialog") as err:
            win._delete_rule(0)
        assert err.called
        assert ctrl._config.get_slot(1).active_rule_count(TOPO) == 1  # 메모리 원상 복구
        assert not any("제거했습니다" in m for m in toasts)
        disk.fail = lambda: False  # 디스크가 되살아난 뒤 첫 자동 저장 (패드 접기)
        ctrl._pad.show()
        ctrl._pad.collapse()
    assert [r.exe_name for r in load_config(path).config.get_slot(1).layouts_by_topology[TOPO]] == ["A.exe"]


def test_successful_rule_delete_in_settings_still_saves_and_offers_undo(tmp_path) -> None:
    path = tmp_path / "c.json"
    real_save_config(_cfg(), path)
    disk = _Disk(path)
    with _session_with_disk(path, disk) as ctrl:
        win = ctrl._ensure_settings()
        win.show()
        win.select_slot(1)
        toasts: list = []
        undo: list = []
        win.show_toast = lambda m, is_warning=False, undo_callback=None: (toasts.append(m), undo.append(undo_callback))  # type: ignore[method-assign]
        win._delete_rule(0)
        assert any("제거했습니다" in m for m in toasts)
        assert load_config(path).config.get_slot(1).active_rule_count(TOPO) == 0
        undo[-1]()
        assert load_config(path).config.get_slot(1).active_rule_count(TOPO) == 1


@pytest.mark.parametrize(
    "edit",
    [
        lambda win: win._chk_snap_enabled.setChecked(not win._chk_snap_enabled.isChecked()),
        lambda win: win._save_slot_meta(),
    ],
)
def test_other_settings_edits_are_also_rolled_back_when_the_write_fails(tmp_path, edit) -> None:
    path = tmp_path / "c.json"
    real_save_config(_cfg(), path)
    disk = _Disk(path, fail=lambda: True)
    with _session_with_disk(path, disk) as ctrl:
        win = ctrl._ensure_settings()
        win.show()
        win.select_slot(1)
        win._slot_name_edit.setText("새 이름")
        before = _memory_as_file(ctrl, tmp_path)
        with patch("main.ErrorReportDialog"):
            edit(win)
        assert _memory_as_file(ctrl, tmp_path) == before
        assert ctrl._config.get_slot(1).name == "편집"


# ───────── 주의 · 설정 창이 옛 모니터 구성의 규칙을 계속 보여 주고 지우던 문제 ─────────


def test_settings_window_follows_a_monitor_change_and_edits_the_shown_topology(tmp_path) -> None:
    path = tmp_path / "c.json"
    real_save_config(_config_1_and_2(), path)
    disk = _Disk(path)
    with _session_with_disk(path, disk) as ctrl:
        win = ctrl._ensure_settings()
        win.show()
        win.select_slot(1)
        assert win._topo == "1모니터"
        _set_monitors(ctrl, 2)
        ctrl._on_screens_changed()
        QTest.qWait(300)
        assert win._topo == "2모니터"  # 신호만으로 설정 창이 새 구성을 보여 준다
        win._delete_rule(0)
        slot = ctrl._config.get_slot(1)
        assert "1모니터" in slot.layouts_by_topology and not slot.layouts_by_topology.get("2모니터")
    assert [r.exe_name for r in load_config(path).config.get_slot(1).layouts_by_topology["1모니터"]] == ["one.exe"]


def test_rule_edit_inside_the_signal_gap_does_not_touch_the_old_topology(tmp_path) -> None:
    """모니터를 막 연결해 아직 신호가 오기 전에 눌러도, 옛 구성의 규칙을 지우지 않고 창을 새 구성으로 갱신한다."""
    path = tmp_path / "c.json"
    real_save_config(_config_1_and_2(), path)
    disk = _Disk(path)
    with _session_with_disk(path, disk) as ctrl:
        win = ctrl._ensure_settings()
        win.show()
        win.select_slot(1)
        _set_monitors(ctrl, 2)  # 신호 없음
        toasts: list = []
        ctrl._notify_toast = lambda m, is_warning=False: toasts.append(m)  # type: ignore[method-assign]
        win._delete_rule(0)
        assert win._topo == "2모니터" and any("다시 눌러" in m for m in toasts)
        assert [r.exe_name for r in ctrl._config.get_slot(1).layouts_by_topology["1모니터"]] == ["one.exe"]
    assert "1모니터" in load_config(path).config.get_slot(1).layouts_by_topology


# ───────── 구조: 설정을 파일에 쓰는 곳은 하나 ─────────


def test_only_one_function_writes_the_settings_file() -> None:
    src = inspect.getsource(main_module)
    calls = re.findall(r"(?<![\w.])save_config\(", src)
    assert len(calls) == 1, "설정은 _safe_save_config 한 곳에서만 파일에 쓴다"
    assert "save_config(self._config)" in inspect.getsource(main_module.SsakWindowSplitController._safe_save_config)


def test_unconfirmed_changes_never_stay_in_memory_after_a_failed_write(tmp_path) -> None:
    path = tmp_path / "c.json"
    real_save_config(_cfg(), path)
    disk = _Disk(path, fail=lambda: True)
    with _session_with_disk(path, disk) as ctrl:
        before = _memory_as_file(ctrl, tmp_path)
        ctrl._config.snap_enabled = not ctrl._config.snap_enabled
        ctrl._config.get_slot(1).name = "미확정"
        with patch("main.ErrorReportDialog"):
            assert ctrl._safe_save_config() is False
        assert _memory_as_file(ctrl, tmp_path) == before


# ───────── 쓰기 실패를 무작위로 끼워 넣는 시험: 어떤 순서로 눌러도 파일 = 마지막으로 성공한 상태 ─────────


def _ops(ctrl, win, tmp_path, rng: random.Random):
    def rename():
        with patch("main.TextPromptDialog") as prompt:
            prompt.return_value.exec.return_value = QDialog.DialogCode.Accepted
            prompt.return_value.text.return_value = rng.choice(["", "편집", "영상", "회의"])
            ctrl._rename_slot(rng.randint(1, 3))

    def clear_current():
        with _confirm(True):
            ctrl._confirm_clear_slot(rng.randint(1, 3))

    def clear_all():
        with _confirm(True, alternative=True):
            ctrl._confirm_clear_slot(rng.randint(1, 3))

    def capture_save():
        fake = _FakeCapture(ctrl._topo, [_rule(rng.choice(["x.exe", "y.exe"]))])
        fake.result_slot_id = rng.randint(1, 3)
        with patch("main.CaptureDialog", return_value=fake):
            ctrl.open_capture_dialog(fake.result_slot_id)

    def delete_rule():
        win.select_slot(rng.randint(1, 3))
        win._delete_rule(0)

    def toggle_snap():
        win._chk_snap_enabled.setChecked(not win._chk_snap_enabled.isChecked())

    def slot_name_edit():
        win.select_slot(rng.randint(1, 3))
        win._slot_name_edit.setText(rng.choice(["가", "나", ""]))
        win._save_slot_meta()

    def pad_move():
        ctrl._save_pad_position(rng.randint(0, 500), rng.randint(0, 500))

    def pad_fold():
        ctrl._save_pad_collapsed(rng.random() < 0.5)

    def settings_geometry():
        win._config.settings_geometry = [rng.randint(0, 99) for _ in range(4)]
        win.window_state_changed.emit()

    def toggle_pad_mode():
        ctrl._toggle_pad_mode()

    return [rename, clear_current, clear_all, capture_save, delete_rule, toggle_snap, slot_name_edit,
            pad_move, pad_fold, settings_geometry, toggle_pad_mode]


@pytest.mark.parametrize("seed", range(12))
def test_random_write_failures_never_leave_unconfirmed_state(tmp_path, seed) -> None:
    rng = random.Random(seed)
    path = tmp_path / "c.json"
    cfg = _config_1_and_2()
    cfg.get_slot(2).set_rules_for_topology(TOPO, [_rule("two.exe")])
    cfg.get_slot(1).name = "편집"
    cfg.get_slot(1).set_rules_for_topology(TOPO, [_rule("A.exe")])
    real_save_config(cfg, path)
    # 쓰기마다 40% 실패. 실패 오류창이 열려 있는 동안에도 자동 저장(타이머)이 끼어든다.
    disk = _Disk(path, fail=lambda: rng.random() < 0.4)
    with _session_with_disk(path, disk) as ctrl:
        win = ctrl._ensure_settings()
        win.show()
        win.select_slot(1)
        ops = _ops(ctrl, win, tmp_path, rng)

        def error_dialog_with_timers():
            for _ in range(rng.randint(0, 2)):
                rng.choice(
                    [
                        lambda: ctrl._save_pad_position(rng.randint(0, 99), rng.randint(0, 99)),
                        lambda: (setattr(win._config, "settings_page", rng.randint(0, 3)), win.window_state_changed.emit()),
                        lambda: ctrl._save_pad_collapsed(rng.random() < 0.5),
                    ]
                )()

        err = MagicMock()
        err.exec.side_effect = error_dialog_with_timers
        with patch("main.ErrorReportDialog", return_value=err):
            for step in range(40):
                op = rng.choice(ops)
                op()
                on_disk = _file(path)
                assert _without_session_state(_memory_as_file(ctrl, tmp_path)) == _without_session_state(on_disk), f"seed {seed} step {step} {op.__name__}: 메모리가 파일과 다르다"
        assert disk.failures > 0 and disk.writes > 0  # 실제로 실패와 성공이 섞였다
    final = load_config(path).config  # 파일은 항상 읽을 수 있는 상태
    assert isinstance(final, AppConfig)
