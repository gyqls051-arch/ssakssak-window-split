"""4차 독립 검토(2026-12-18, REVIEW-4.md) 회귀 시험: 쓰기가 계속 실패할 때의 알림 방식.

- 자동 저장(창 이동·접기·펼치기)의 실패는 오류창 없이 한 번만 알리고, 같은 실패가 이어지면 조용히, 성공하면 초기화.
- 사용자가 직접 누른 저장·삭제의 실패는 그때마다 오류창.
- 펼치기·접기는 저장 한 번.
실제 창·모니터·마우스를 건드리지 않는다 (offscreen Qt + 모의 Win32 + 임시 설정 파일).
"""

from __future__ import annotations

import errno
import os
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtTest import QTest

import main as main_module
from app.storage import load_config, save_config as real_save_config

from test_split_v2 import TOPO, _cfg, _cleanup_widgets, _Session  # noqa: E402,F401
from test_split_v2_fix1 import _confirm  # noqa: E402
from test_split_v2_fix3 import _Disk, _session_with_disk  # noqa: E402


def _toasts(ctrl) -> list:
    got: list = []
    ctrl._notify_toast = lambda m, is_warning=False: got.append((m, is_warning))  # type: ignore[method-assign]
    return got


# ───────── 자동 저장 실패: 오류창 대신 한 번만 ─────────


def test_window_moves_with_a_failing_disk_show_no_error_dialog_and_one_notice(tmp_path) -> None:
    path = tmp_path / "c.json"
    real_save_config(_cfg(), path)
    disk = _Disk(path, fail=lambda: True)
    with _session_with_disk(path, disk) as ctrl:
        toasts = _toasts(ctrl)
        win = ctrl._ensure_settings()
        win.show()
        QTest.qWait(650)
        with patch("main.ErrorReportDialog") as err:
            for x in (12, 32, 52):  # 설정 창을 세 번 옮긴다 (450ms 위치 저장 타이머)
                win.move(x, 40 + x)
                QTest.qWait(650)
            assert disk.failures >= 3  # 쓰기는 실제로 세 번 이상 실패했다
            assert not err.called  # 오류창은 한 번도 안 뜬다
        warnings = [m for m, w in toasts if w and "설정 파일에 쓰지 못했습니다" in m]
        assert len(warnings) == 1


def test_auto_save_notice_resets_after_a_success_and_fires_again(tmp_path) -> None:
    path = tmp_path / "c.json"
    real_save_config(_cfg(), path)
    state = {"fail": True}
    disk = _Disk(path, fail=lambda: state["fail"])
    with _session_with_disk(path, disk) as ctrl:
        toasts = _toasts(ctrl)
        with patch("main.ErrorReportDialog") as err:
            ctrl._save_pad_position(1, 1)
            ctrl._save_pad_position(2, 2)
            assert len(toasts) == 1  # 같은 실패는 조용히
            state["fail"] = False
            ctrl._save_pad_position(3, 3)  # 성공하면 초기화
            state["fail"] = True
            ctrl._save_pad_position(4, 4)
            assert len(toasts) == 2
            assert not err.called


def test_a_different_write_error_is_announced_again(tmp_path) -> None:
    path = tmp_path / "c.json"
    real_save_config(_cfg(), path)
    errors = [OSError(errno.ENOSPC, "full"), OSError(errno.ENOSPC, "full"), OSError(errno.EACCES, "denied")]

    def failing(_config):
        raise errors.pop(0)

    with _session_with_disk(path, _Disk(path)) as ctrl:
        toasts = _toasts(ctrl)
        with patch("main.save_config", side_effect=failing), patch("main.ErrorReportDialog"):
            ctrl._save_pad_position(1, 1)
            ctrl._save_pad_position(2, 2)
            ctrl._save_pad_position(3, 3)
        assert len(toasts) == 2  # 용량 부족은 한 번, 권한 오류는 새 문제라 한 번 더


def test_manual_save_failures_keep_showing_the_error_dialog_every_time(tmp_path) -> None:
    path = tmp_path / "c.json"
    real_save_config(_cfg(), path)
    disk = _Disk(path, fail=lambda: True)
    with _session_with_disk(path, disk) as ctrl:
        _toasts(ctrl)
        with patch("main.ErrorReportDialog") as err:
            ctrl._save_pad_position(1, 1)  # 자동 저장 실패가 먼저 있었어도
            with _confirm(True):
                ctrl._confirm_clear_slot(1)
            with _confirm(True):
                ctrl._confirm_clear_slot(1)
            assert err.call_count == 2  # 직접 누른 삭제는 그때마다 오류창


# ───────── 펼치기·접기는 저장 한 번 ─────────


def _chip_session(tmp_path):
    path = tmp_path / "c.json"
    cfg = _cfg()
    cfg.pad_size = [420, 460]
    real_save_config(cfg, path)
    disk = _Disk(path)
    return path, disk, _session_with_disk(path, disk)


def test_expand_saves_once_and_collapse_saves_once(tmp_path) -> None:
    path, disk, session = _chip_session(tmp_path)
    with session as ctrl:
        ctrl._pad.show()
        ctrl._pad.resize(420, 460)
        before = disk.writes
        ctrl._pad.collapse()
        assert disk.writes - before == 1
        before = disk.writes
        ctrl._pad.expand()
        assert disk.writes - before == 1
        saved = load_config(path).config
        assert saved.pad_collapsed is False and saved.pad_size == [ctrl._pad.width(), ctrl._pad.height()]
        assert saved.pad_position == [ctrl._pad.x(), ctrl._pad.y()]  # 세 값이 한 번의 쓰기에 모두 담겼다


def test_expand_with_a_failing_disk_shows_at_most_one_notice(tmp_path) -> None:
    path, disk, session = _chip_session(tmp_path)
    with session as ctrl:
        ctrl._pad.show()
        ctrl._pad.collapse()
        toasts = _toasts(ctrl)
        disk.fail = lambda: True
        with patch("main.ErrorReportDialog") as err:
            ctrl._pad.expand()
            ctrl._pad.collapse()
            ctrl._pad.expand()
        assert not err.called and disk.failures == 3  # 동작 한 번에 쓰기 한 번
        assert len([m for m, _ in toasts if "쓰지 못했습니다" in m]) == 1


# ───────── 읽기 잠금 안내 ─────────


def test_locked_notice_says_what_why_and_how_in_plain_words() -> None:
    text = main_module.SAVE_LOCKED_NOTICE
    assert "저장을 막아" in text  # 무엇이 안 됐는지
    assert "원본을 지키려고" in text  # 왜
    assert "다시 실행" in text  # 어떻게
    assert "되돌렸습니다" in text and "이번 실행에만" in text  # 변경은 되돌렸고, 위치·접기는 이번 실행에만


def test_locked_rename_gives_one_complete_notice_that_is_not_overwritten(tmp_path) -> None:
    path = tmp_path / "c.json"
    real_save_config(_cfg(), path)
    with _Session(path) as ctrl:
        ctrl._save_locked = True
        toasts = _toasts(ctrl)
        with patch("main.TextPromptDialog") as prompt:
            prompt.return_value.exec.return_value = 1
            prompt.return_value.text.return_value = "바뀐 이름"
            ctrl._rename_slot(1)
        assert ctrl._config.get_slot(1).name == "편집"
        assert toasts and toasts[-1][0] == main_module.SAVE_LOCKED_NOTICE  # 일반 권한·용량 안내가 덮지 않는다
        assert not any("폴더 권한과 남은 용량" in m for m, _ in toasts)


def test_locked_auto_saves_announce_once_and_pad_state_stays_this_run_only(tmp_path) -> None:
    path = tmp_path / "c.json"
    cfg = _cfg()
    cfg.pad_size = [420, 460]
    real_save_config(cfg, path)
    with _Session(path) as ctrl:
        ctrl._save_locked = True
        toasts = _toasts(ctrl)
        ctrl._pad.show()
        ctrl._pad.collapse()
        ctrl._pad.expand()
        ctrl._pad.collapse()
        assert len([1 for m, _ in toasts if m == main_module.SAVE_LOCKED_NOTICE]) == 1
        assert ctrl._config.pad_collapsed is True  # 화면은 접혔고 설정도 같은 상태 (어긋나지 않는다)
    assert load_config(path).config.pad_collapsed is False  # 잠금 중이라 파일에는 쓰지 않았다


def test_failed_write_reverts_edits_but_keeps_the_window_state(tmp_path) -> None:
    path = tmp_path / "c.json"
    real_save_config(_cfg(), path)
    disk = _Disk(path)
    with _session_with_disk(path, disk) as ctrl:
        _toasts(ctrl)
        ctrl._pad.show()
        disk.fail = lambda: True
        ctrl._pad.collapse()  # 접힘은 사실이므로 저장 실패에도 설정에 남는다
        assert ctrl._config.pad_collapsed is True
        with patch("main.ErrorReportDialog"), _confirm(True):
            ctrl._confirm_clear_slot(1)  # 삭제는 되돌려진다
        assert ctrl._config.get_slot(1).active_rule_count(TOPO) == 1
        assert ctrl._config.pad_collapsed is True


# ───────── 트레이 자석 스냅: 저장에 성공했을 때만 알림 ─────────


def test_tray_snap_toggle_does_not_announce_a_change_that_was_not_saved(tmp_path) -> None:
    path = tmp_path / "c.json"
    real_save_config(_cfg(), path)
    disk = _Disk(path, fail=lambda: True)
    with _session_with_disk(path, disk) as ctrl:
        toasts = _toasts(ctrl)
        was = ctrl._config.snap_enabled
        with patch("main.ErrorReportDialog"):
            ctrl._toggle_snap_from_tray(not was)
        assert ctrl._config.snap_enabled is was
        assert not any("껐습니다" in m or "켰습니다" in m for m, _ in toasts)
        disk.fail = lambda: False
        ctrl._toggle_snap_from_tray(not was)
        assert ctrl._config.snap_enabled is (not was)
        assert any("자석 스냅을" in m for m, _ in toasts)
