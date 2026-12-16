"""다시 켠 뒤에도 저장한 그 문서의 창만 옮기는지, 그리고 쉬는 동안 가벼운지 (2026-12-16 검토)."""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest
from PySide6.QtCore import QPoint, QTimer
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QMenu

from app.matcher import match_rules
from app.models import LAUNCH_POLICY_AUTO_LAUNCH, AppConfig, AutoPlaceRule, WindowRule, WorkspaceSlot
from app.snap import AutoPlaceWatcher
from app.switcher import WorkspaceSwitcher, capture_windows_to_rules
from app.ui.pad import PAD_HINT, VirtualPadWindow
from app.ui.settings import SettingsWindow
from app.ui.theme import _font_with_used_weights, get_theme
from test_review_fixes import TOPO, _app, _Backend, _controller, _win

WORD = "WINWORD.EXE"


def _word(hwnd: int, doc: str, left: int = 0, pid: int = 10):
    return _win(hwnd, WORD, f"{doc} - Word", left=left, pid=pid)


def _saved(selected, opened=None) -> list[WindowRule]:
    """저장하고 앱을 껐다 켠 것처럼 파일을 거쳐 다시 읽는다 (그 창의 번호는 잊는다)."""
    rules = capture_windows_to_rules(selected, _Backend([]).enumerate_monitors(), all_windows=opened or selected)
    return [WindowRule.from_dict(json.loads(json.dumps(r.to_dict()))) for r in rules]


def _result(rules, live) -> tuple[dict[str, int], int, int]:
    found = match_rules(rules, live, own_pid=9999)
    return {r.title_hint.split(" - ")[0]: w.hwnd for r, w in found.matched}, len(found.ambiguous), len(found.unmatched)


# ── 어느 창인가 ──────────────────────────────────────


def test_saved_document_wins_even_if_another_opened_first() -> None:
    rules = _saved([_word(1, "A")])
    assert _result(rules, [_word(21, "B", left=0), _word(22, "A", left=600)]) == ({"A": 22}, 0, 0)


def test_unrelated_document_never_takes_a_place() -> None:
    """A 와 B 를 저장하고 B 와 C 를 열면 B 만 놓는다. A 자리는 비워 둔다."""
    rules = _saved([_word(1, "A"), _word(2, "B", left=600)])
    assert _result(rules, [_word(22, "B"), _word(23, "C", left=600)]) == ({"B": 22}, 1, 0)


def test_single_window_app_is_used_even_if_title_changed() -> None:
    """A 하나만 저장했고 B 하나만 열려 있으면 B 를 쓴다. 크롬처럼 제목이 늘 바뀌는 앱 때문에 정한 동작이다."""
    assert _result(_saved([_word(1, "A")]), [_word(22, "B")]) == ({"A": 22}, 0, 0)


def test_single_leftover_is_not_guessed_when_several_were_open() -> None:
    """저장할 때 B 도 열려 있었으면, A 만 골라 저장했어도 남은 창을 A 로 보지 않는다."""
    a, b = _word(1, "A"), _word(2, "B", left=600)
    assert _result(_saved([a], [a, b]), [_word(22, "B")]) == ({}, 1, 0)


def test_several_candidates_are_skipped() -> None:
    assert _result(_saved([_word(1, "A")]), [_word(22, "B"), _word(23, "C", left=600)]) == ({}, 1, 0)


@pytest.mark.parametrize(
    ("exe", "saved", "opened", "other"),
    [
        (WORD, "보고서 - Word", "보고서 [호환 모드] - Word", "견적 [호환 모드] - Word"),
        (WORD, "보고서 - 호환 모드 - Word", "보고서 - Word", "견적 - 호환 모드 - Word"),
        ("Adobe Premiere Pro.exe", r"Adobe Premiere Pro 2026 - C:\일\A.prproj", r"Adobe Premiere Pro 2026 - C:\일\A.prproj *",
         r"Adobe Premiere Pro 2026 - C:\일\B.prproj"),
        ("App.exe", "한글 이름 앱 - A", "한글 이름 앱 - A - 수정됨", "한글 이름 앱 - B"),
        ("chrome.exe", "받은편지함 - Chrome", "(3) 받은편지함 - Chrome", "chrome 사용법 - Chrome"),
        ("notepad.exe", "A.txt - 메모장", "*A.txt - 메모장", "B.txt - 메모장"),
    ],
)
def test_titles_are_compared_by_document(exe, saved, opened, other) -> None:
    rules = _saved([_win(1, exe, saved)], [_win(1, exe, saved), _win(2, exe, "다른 창", left=600)])
    found = match_rules(rules, [_win(21, exe, other), _win(22, exe, opened, left=600)], 9999)
    assert [w.hwnd for _r, w in found.matched] == [22]
    assert match_rules(rules, [_win(21, exe, other)], 9999).matched == []


def test_long_paths_still_tell_documents_apart() -> None:
    base = "Adobe Premiere Pro 2026 - D:\\" + "아주 긴 폴더 이름\\" * 10
    exe = "Adobe Premiere Pro.exe"
    rules = _saved([_win(1, exe, base + "A.prproj"), _win(2, exe, base + "B.prproj", left=600)])
    live = [_win(21, exe, base + "B.prproj"), _win(22, exe, base + "A.prproj", left=600)]
    found = match_rules(rules, live, 9999)
    assert {r.title_hint[-8:]: w.hwnd for r, w in found.matched} == {"A.prproj": 22, "B.prproj": 21}


def test_old_files_without_count_are_read_safely() -> None:
    """예전 파일은 같은 앱이 둘 이상일 때만 제목을 적었다. 제목이 있으면 여럿이었다고 본다."""
    old = WindowRule.from_dict({"app_label": "Word", "exe_name": WORD, "title_hint": "A - Word"})
    assert match_rules([old], [_word(22, "B")], 9999).matched == []
    plain = WindowRule.from_dict({"app_label": "Word", "exe_name": WORD})
    assert len(match_rules([plain], [_word(22, "B")], 9999).matched) == 1


# ── 전환과 안내 ────────────────────────────────────────


def test_skipped_app_is_named_not_moved_and_not_launched_again(tmp_path) -> None:
    exe = tmp_path / WORD
    exe.write_bytes(b"MZ")
    rules = _saved([_word(1, "A"), _word(2, "B", left=600)])
    rules.append(WindowRule(app_label="Word", exe_name=WORD, title_contains="회의록"))
    for rule in rules:
        rule.launch_policy, rule.exe_path = LAUNCH_POLICY_AUTO_LAUNCH, str(exe)
    slot = WorkspaceSlot(1, name="문서")
    slot.set_rules_for_topology(TOPO, rules)
    backend, launched = _Backend([_word(22, "B"), _word(23, "C", left=600)]), []
    sw = WorkspaceSwitcher(backend, popen_factory=lambda *a, **k: launched.append(a), sleep_fn=lambda _s: None,
                           is_elevated_fn=lambda: False)
    report = sw.switch_slot(slot, AppConfig())
    assert backend.moved == [22] and launched == []
    assert report.skipped_labels == ["WINWORD"] and all(i.toast_only for i in report.issues)
    with _controller(AppConfig()) as ctrl, patch.object(ctrl, "_notify_toast") as toast, patch("main.ErrorReportDialog") as box:
        ctrl._on_switch_finished(report)
        assert "WINWORD" in toast.call_args[0][0] and "골라 주세요" in toast.call_args[0][0]
        box.assert_not_called()


def test_window_picked_in_settings_is_remembered_after_restart() -> None:
    _app()
    cfg = AppConfig()
    cfg.ensure_nine_slots()
    cfg.get_slot(1).set_rules_for_topology(TOPO, _saved([_word(1, "A")]))
    win = SettingsWindow(cfg, _Backend([]).enumerate_monitors(), get_theme("light"))
    win.windows_provider = lambda: [_word(22, "B"), _word(23, "C", left=600), _win(30, "chrome.exe", "뉴스")]
    saved = []
    win.config_changed.connect(lambda: saved.append(json.loads(json.dumps(cfg.to_dict()))))
    menu = QMenu()
    win._rows[0].window_menu_requested.emit(menu)
    assert [a.text() for a in menu.actions()] == ["B - Word", "C - Word"]
    menu.actions()[1].trigger()
    again = AppConfig.from_dict(saved[-1]).get_slot(1).rules_for_topology(TOPO)
    assert again[0].session_hwnd == 0
    found = match_rules(again, [_word(41, "B"), _word(42, "C", left=600)], 9999)
    assert [w.hwnd for _r, w in found.matched] == [42]
    win._geometry_save_timer.stop()
    win.deleteLater()


# ── 쉬는 동안 ─────────────────────────────────────────


def test_settings_window_is_made_on_first_open() -> None:
    cfg = AppConfig()
    cfg.ensure_nine_slots()
    with _controller(cfg) as ctrl:
        assert ctrl._settings is None
        ctrl._apply_theme("dark")
        ctrl._persist_and_refresh()
        assert ctrl._settings is None
        first = ctrl._ensure_settings()
        assert ctrl._ensure_settings() is first
        first.config_changed.emit()
        assert ctrl.test_saved


def test_no_window_scan_without_auto_place_rules() -> None:
    _app()
    backend, scans = _Backend([_win(1, "a.exe", "전부터 있던 창")]), []
    real = backend.enumerate_windows
    backend.enumerate_windows = lambda *a, **k: scans.append(1) or real(*a, **k)
    cfg = AppConfig(auto_place_enabled=True)
    watcher = AutoPlaceWatcher(backend, lambda: cfg)
    watcher.start()
    assert watcher.poll_once() == 0 and not scans and not watcher._timer.isActive()
    cfg.auto_place_rules.append(AutoPlaceRule("r", "A", "a.exe"))
    watcher.sync_rules()
    assert scans and watcher._timer.isActive()
    assert watcher.poll_once() == 0 and backend.moved == []  # 규칙보다 먼저 있던 창은 그대로
    backend.windows.append(_win(2, "a.exe", "새 창"))
    assert watcher.poll_once() == 1 and backend.moved == [2]
    cfg.auto_place_enabled = False
    watcher.sync_rules()
    assert not watcher._timer.isActive()
    watcher.stop()


def test_pad_menus_do_not_pile_up_and_hint_is_shown() -> None:
    app = _app()
    cfg = AppConfig()
    cfg.ensure_nine_slots()
    pad = VirtualPadWindow(cfg, get_theme("light"), TOPO)
    for _ in range(5):
        QTimer.singleShot(0, lambda: [m.close() for m in pad.findChildren(QMenu)])
        pad._buttons[0]._open_context_menu(QPoint(1, 1))
    app.sendPostedEvents(None, 52)  # QEvent.DeferredDelete
    assert pad.findChildren(QMenu) == []
    assert PAD_HINT in pad._buttons[0].toolTip()
    pad.deleteLater()


def test_font_keeps_family_with_only_used_weights() -> None:
    _app()
    fid = QFontDatabase.addApplicationFontFromData(_font_with_used_weights())
    assert QFontDatabase.applicationFontFamilies(fid)[0] == "Pretendard Variable"
    QFontDatabase.removeApplicationFont(fid)
