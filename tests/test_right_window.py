"""다시 켠 뒤에도 저장한 그 문서의 창만 옮기는지, 그리고 쉬는 동안 가벼운지 (2026-12-16 검토)."""

from __future__ import annotations

import json
from itertools import combinations_with_replacement, product
from unittest.mock import patch

import pytest
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QMenu

from app.matcher import match_rules
from app.models import LAUNCH_POLICY_AUTO_LAUNCH, AppConfig, AutoPlaceRule, WindowRule, WorkspaceSlot
from app.snap import AutoPlaceWatcher
from app.switcher import WorkspaceSwitcher, capture_windows_to_rules
from app.ui.dialogs import SwitchProgressDialog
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
        (WORD, "회의 - 고객A - Word", "회의 - 고객A - Word", "회의 - 고객C - Word"),
        (WORD, "(2025) 예산 - Word", "(2025) 예산 - Word", "(2026) 예산 - Word"),
        ("Adobe Premiere Pro.exe", r"Adobe Premiere Pro 2026 - C:\일\A.prproj", r"Adobe Premiere Pro 2026 - C:\일\A.prproj *",
         r"Adobe Premiere Pro 2026 - C:\일\B.prproj"),
        ("Code.exe", "a.py - 일 - VS Code", "● a.py - 일 - VS Code", "a.py - 다른 일 - VS Code"),
        ("chrome.exe", "받은편지함 - Chrome", "(3) 받은편지함 - Chrome", "chrome 사용법 - Chrome"),
        ("notepad.exe", "A.txt - 메모장", "*A.txt - 메모장", "B.txt - 메모장"),
    ],
)
def test_whole_title_must_match(exe, saved, opened, other) -> None:
    rules = _saved([_win(1, exe, saved)], [_win(1, exe, saved), _win(2, exe, "다른 창", left=600)])
    found = match_rules(rules, [_win(21, exe, other), _win(22, exe, opened, left=600)], 9999)
    assert [w.hwnd for _r, w in found.matched] == [22]
    assert match_rules(rules, [_win(21, exe, other)], 9999).matched == []


def test_similar_titles_are_not_the_same_document() -> None:
    """검토 재현: 회의 C 를 회의 A 자리에 옮기지 않는다."""
    old = [_word(1, "회의 - 고객A"), _word(2, "회의 - 고객B", left=300), _word(3, "기타", left=600)]
    found = match_rules(_saved(old), [_word(21, "회의 - 고객C"), _word(22, "기타", left=600)], 9999)
    assert [(r.title_hint, w.hwnd) for r, w in found.matched] == [("기타 - Word", 22)]
    assert len(found.ambiguous) == 2 and not found.unmatched  # 켜져 있으므로 또 실행하지 않는다


@pytest.mark.parametrize("pinned", [False, True])
def test_number_in_a_file_name_is_not_a_notification(pinned) -> None:
    """검토 재현: 워드의 (1) 견적서 자리에 (2) 견적서를 옮기지 않는다. 직접 지정했어도 같다."""
    old = [_word(1, "(1) 견적서.docx"), _word(2, "기타.docx", left=600)]
    rules = _saved(old[:1], old)
    rules[0].pinned = pinned
    found = match_rules(rules, [_word(21, "(2) 견적서.docx")], 9999)
    assert found.matched == [] and len(found.ambiguous) == 1 and not found.unmatched


# 앱마다 시험에 쓰는 제목과, 사람이 보기에 같은 문서인지 (제품 코드로 계산하지 않는다)
PREMIERE = "Adobe Premiere Pro 2026 - C:\\일\\"
DOCS = {
    WORD: {
        "(1) 견적서.docx - Word": 1, "(2) 견적서.docx - Word": 2, "견적서.docx - Word": 3, "● 견적서.docx - Word": 4,
        "(3) 회의 - 고객A - Word": 5, "회의 - 고객A - Word": 6, "회의 - 고객C - Word": 7,
    },
    "chrome.exe": {
        "받은편지함 - Chrome": 1, "(3) 받은편지함 - Chrome": 1, "(1) 견적서.docx - Chrome": 2, "(2) 견적서.docx - Chrome": 3,
        "A - 위키백과 - Chrome": 4, "A* - 위키백과 - Chrome": 5,
    },
    "Notepad.exe": {
        "회의.txt - 메모장": 1, "*회의.txt - 메모장": 1, "(1) 회의.txt - 메모장": 2, "● 회의.txt - 메모장": 3,
        "제목 없음 - 메모장": 4, "*제목 없음 - 메모장": 5,
    },
    "Code.exe": {"a.py - 일 - VS Code": 1, "● a.py - 일 - VS Code": 1, "(1) a.py - 일 - VS Code": 2, "* a.py - 일 - VS Code": 3},
    "Adobe Premiere Pro.exe": {
        PREMIERE + "A.prproj": 1, PREMIERE + "A.prproj *": 1, PREMIERE + "(1) A.prproj": 2, PREMIERE + "A ●.prproj": 3,
    },
    "Everything.exe": {"*.mp4 - Everything": 1, ".mp4 - Everything": 2, "a.txt* - Everything": 3, "a.txt - Everything": 4},
}


@pytest.mark.parametrize("exe", DOCS)
def test_no_combination_moves_an_uncertain_window(exe) -> None:
    """제목, 창 개수, 순서, 직접 지정을 섞은 모든 조합에서 확실하지 않은데 옮긴 경우가 0 이어야 한다."""
    docs_of = DOCS[exe]
    titles = list(docs_of)
    opened_sets = [c for n in (1, 2, 3) for c in combinations_with_replacement(titles, n)]
    live_sets = [c for n in (1, 2, 3) for c in product(titles, repeat=n)]
    tried = moved = 0
    for opened in opened_sets:
        saved_wins = [_win(i + 1, exe, t, left=i * 300) for i, t in enumerate(opened)]
        for count in range(1, len(opened) + 1):  # 열린 창 가운데 앞의 몇 개만 저장
            rules = _saved(saved_wins[:count], saved_wins)
            for pinned, one_by_one in product((None, count - 1), (False, True)):
                for i, rule in enumerate(rules):
                    rule.pinned = i == pinned
                    # 창을 하나씩만 열어 두고 따로 저장하면 칸마다 '그때 창은 하나였다' 고 남는다
                    rule.same_app_count = 1 if one_by_one else len(opened)
                for live in live_sets:
                    tried += 1
                    wins = [_win(50 + i, exe, t, left=i * 300) for i, t in enumerate(live)]
                    docs = [docs_of[t] for t in live]
                    want = [docs_of[r.title_hint] for r in rules]
                    expected = {}
                    for r, doc in enumerate(want):
                        alone = want.count(doc) == 1 or r == pinned
                        taken = pinned is not None and r != pinned and want[pinned] == doc
                        if docs.count(doc) == 1 and alone and not taken:
                            expected[r] = 50 + docs.index(doc)
                    if not expected and count == 1 and len(live) == 1 and not rules[0].saved_among_many:
                        expected[0] = 50  # 창 하나뿐인 앱은 제목이 바뀌어도 그 창이다
                    found = match_rules(rules, wins, 9999)
                    got = {next(i for i, r in enumerate(rules) if r is rule): w.hwnd for rule, w in found.matched}
                    assert got == expected, (opened, count, pinned, live)
                    moved += len(got)
    assert tried > 20_000 and moved > 10_000


def test_skipped_when_two_windows_have_the_same_title() -> None:
    """제목이 같은 창 둘은 내용이 다를 수 있어 자리를 짐작하지 않는다. 끄지 않은 동안에는 창 번호로 안다."""
    wins = [_win(1, "notepad.exe", "제목 없음"), _win(2, "notepad.exe", "제목 없음", left=600)]
    fresh = capture_windows_to_rules(wins, _Backend([]).enumerate_monitors())
    assert {r.order_index: w.hwnd for r, w in match_rules(fresh, wins[::-1], 9999).matched} == {0: 1, 1: 2}
    found = match_rules(_saved(wins), wins, 9999)
    assert found.matched == [] and len(found.ambiguous) == 2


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


def _settings_with(rules, windows) -> SettingsWindow:
    _app()
    cfg = AppConfig()
    cfg.ensure_nine_slots()
    cfg.get_slot(1).set_rules_for_topology(TOPO, rules)
    win = SettingsWindow(cfg, _Backend([]).enumerate_monitors(), get_theme("light"))
    win.windows_provider = lambda: list(windows)
    win._geometry_save_timer.stop()
    return win


def _pick(win: SettingsWindow, row: int, text: str) -> str:
    menu = QMenu()
    win._rows[row].window_menu_requested.emit(menu)
    next(a for a in menu.actions() if a.text() == text).trigger()
    win._geometry_save_timer.stop()
    return win._toast.accessibleName()


def _reread(rules) -> list[WindowRule]:
    return [WindowRule.from_dict(json.loads(json.dumps(r.to_dict()))) for r in rules]


def test_window_assigned_by_hand_comes_first_even_after_restart() -> None:
    """검토 재현: 둘째 칸에 A 를 지정하면 다시 켜도 첫째 칸이 가져가지 않는다."""
    live = [_word(1, "A"), _word(2, "B", left=600)]
    rules = capture_windows_to_rules(live, _Backend([]).enumerate_monitors())
    win = _settings_with(rules, live)
    assert "1번째 줄도" in _pick(win, 1, "A - Word")
    for now, opened in ((rules, live), (_reread(rules), [_word(31, "B"), _word(32, "A", left=600)])):
        found = match_rules(now, opened, 9999)
        place = {next(i for i, r in enumerate(now) if r is rule): w.title for rule, w in found.matched}
        assert place == {1: "A - Word"} and len(found.ambiguous) == 1 and not found.unmatched
    # A 만 열려 있어도 첫째 칸 때문에 앱을 또 켜지 않는다
    assert match_rules(_reread(rules), [_word(32, "A")], 9999).unmatched == []
    win.deleteLater()


def test_same_window_cannot_be_assigned_twice() -> None:
    live = [_word(1, "A"), _word(2, "B", left=600)]
    rules = _saved(live)
    win = _settings_with(rules, live)
    _pick(win, 0, "B - Word")
    before = rules[1].to_dict()
    assert "1번째 줄에 이미 지정" in _pick(win, 1, "B - Word") and rules[1].to_dict() == before
    _pick(win, 0, "직접 고른 창 풀기")
    assert not rules[0].pinned
    _pick(win, 1, "B - Word")
    assert rules[1].pinned
    # 다시 켠 뒤(창 번호를 잊은 뒤)에도 제목으로 알아본다
    again = _reread(rules)
    win2 = _settings_with(again, [_word(41, "A"), _word(42, "B", left=600)])
    assert "2번째 줄에 이미 지정" in _pick(win2, 0, "B - Word") and not again[0].pinned
    win.deleteLater()
    win2.deleteLater()


def test_progress_window_does_not_take_focus() -> None:
    _app()
    dlg = SwitchProgressDialog("편집", get_theme("light"))
    assert dlg.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating) and not dlg.isModal()
    dlg.finish_and_close()
    dlg.deleteLater()


@pytest.mark.parametrize("stop", ["off", "off_on", "rule_removed", "paused"])
@pytest.mark.parametrize("moment", ["move_and_show_window", "restore_window"])
def test_turning_auto_place_off_cancels_the_rest(stop, moment) -> None:
    """검토 재현: 첫 창을 옮긴 직후 끄면 둘째 창은 건드리지 않는다. 복원한 직후 꺼도 옮기지 않는다."""
    _app()
    backend, clock = _Backend([]), [0.0]
    cfg = AppConfig(auto_place_enabled=True, auto_place_rules=[AutoPlaceRule("r", "A", "a.exe")])
    watcher = AutoPlaceWatcher(backend, lambda: cfg, stability_sec=0.8, monotonic_fn=lambda: clock[0])
    watcher.start()
    backend.windows += [_win(1, "a.exe", "첫째"), _win(2, "a.exe", "둘째", left=600)]
    assert watcher.poll_once() == 0
    real = getattr(backend, moment)

    def act(*args, **kwargs):
        result = real(*args, **kwargs)
        if stop == "rule_removed":
            cfg.auto_place_rules.clear()
        elif stop == "paused":
            watcher.set_paused(True)
            return result
        else:
            cfg.auto_place_enabled = False
        watcher.sync_rules()
        if stop == "off_on":
            cfg.auto_place_enabled = True
            watcher.sync_rules()
        return result

    setattr(backend, moment, act)
    clock[0] = 1.0
    watcher.poll_once()
    assert backend.moved == ([1] if moment == "move_and_show_window" else [])
    clock[0] = 5.0
    if stop != "paused":
        watcher.poll_once()
        assert 2 not in backend.moved
    watcher.stop()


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
