"""독립 검토(2026-12-18, REVIEW.md)에서 재현된 문제의 회귀 시험. 항목마다 재현 순서를 그대로 시험으로 옮겼다.

실제 창·모니터·마우스를 건드리지 않는다 (offscreen Qt + 모의 Win32 + 임시 설정 파일).
"""

from __future__ import annotations

import json
import os
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog

from app.models import (
    PAD_CHIP_HEIGHT,
    PAD_CHIP_WIDTH,
    PAD_LAYOUT_STRIP,
    AppConfig,
    NormRect,
    PixelRect,
    WindowRule,
    default_snap_templates,
)
from app.monitor import monitor_signature, norm_to_pixel
from app.storage import load_config, save_config
from app.ui.pad import VirtualPadWindow
from app.ui.pad_layout import rect_fully_inside

# 같은 폴더의 기존 시험 도우미를 다시 쓴다
from test_split_v2 import (  # noqa: E402
    TOPO,
    _app,
    _cleanup_widgets,  # noqa: F401  (autouse 정리 도구)
    _cfg,
    _dialog,
    _mons,
    _pad,
    _Session,
    _win,
)


def _rule(exe: str) -> WindowRule:
    return WindowRule(app_label=exe, exe_name=exe, rect=NormRect(0, 0, 0.5, 1))


def _two_layouts_config() -> AppConfig:
    cfg = AppConfig()
    cfg.ensure_nine_slots()
    slot = cfg.get_slot(1)
    slot.name = "편집"
    slot.set_rules_for_topology("2모니터", [_rule("A.exe")])
    slot.set_rules_for_topology("3모니터", [_rule("B.exe")])
    return cfg


def _set_monitors(ctrl, n: int) -> None:
    ctrl._backend.enumerate_monitors.return_value = _mons(n)


class _FakeCapture:
    """저장 창 대역: exec 도중에 어떤 일(모니터 분리 등)이 일어나게 하고 '저장 승인'을 돌려준다."""

    def __init__(self, topology: str, rules: list[WindowRule], during=None, monitors=None) -> None:
        self.topology = topology
        # 저장 창이 열릴 때 보던 모니터의 지문 (기본: 그 대수의 표준 모니터)
        self.monitor_signature = monitor_signature(monitors if monitors is not None else _mons(int(topology[0])))
        self.result_slot_id = 1
        self.result_slot_name = "Chrome 배치"
        self.result_icon = "grid"
        self.result_accent = "#3b82f6"
        self.result_rules = rules
        self._during = during

    def exec(self):
        if self._during:
            self._during()
        return QDialog.DialogCode.Accepted

    def isVisible(self) -> bool:
        return False


# ─────────── 높음 · 저장 창을 연 뒤 모니터를 분리하면 다른 구성의 배치를 덮어쓰던 문제 ───────────


def test_detaching_a_monitor_while_save_dialog_is_open_stops_the_save(tmp_path) -> None:
    path = tmp_path / "c.json"
    save_config(_two_layouts_config(), path)
    with _Session(path) as ctrl:
        _set_monitors(ctrl, 3)
        ctrl._refresh_monitors()
        assert ctrl._topo == "3모니터"
        fake = _FakeCapture("3모니터", [_rule("chrome.exe")], during=lambda: _set_monitors(ctrl, 2))
        toasts: list = []
        with patch("main.CaptureDialog", return_value=fake), patch.object(
            ctrl, "_notify_toast", side_effect=lambda m, is_warning=False: toasts.append((m, is_warning))
        ):
            ctrl.open_capture_dialog(1)
        slot = ctrl._config.get_slot(1)
        assert [r.exe_name for r in slot.layouts_by_topology["2모니터"]] == ["A.exe"]  # 2대용 A가 그대로
        assert [r.exe_name for r in slot.layouts_by_topology["3모니터"]] == ["B.exe"]  # 3대용 B도 그대로
        assert toasts and toasts[-1][1] is True and "다시" in toasts[-1][0]  # 중단하고 다시 고르게 안내
    on_disk = load_config(path).config.get_slot(1)
    assert [r.exe_name for r in on_disk.layouts_by_topology["2모니터"]] == ["A.exe"]
    assert [r.exe_name for r in on_disk.layouts_by_topology["3모니터"]] == ["B.exe"]


def test_save_dialog_with_unchanged_monitors_still_saves_to_its_own_topology(tmp_path) -> None:
    path = tmp_path / "c.json"
    save_config(_two_layouts_config(), path)
    with _Session(path) as ctrl:
        _set_monitors(ctrl, 3)
        ctrl._refresh_monitors()
        fake = _FakeCapture("3모니터", [_rule("chrome.exe")])
        with patch("main.CaptureDialog", return_value=fake):
            ctrl.open_capture_dialog(1)
    back = load_config(path).config.get_slot(1)
    assert [r.exe_name for r in back.layouts_by_topology["3모니터"]] == ["chrome.exe"]
    assert [r.exe_name for r in back.layouts_by_topology["2모니터"]] == ["A.exe"]


def test_capture_dialog_remembers_the_topology_it_was_opened_with() -> None:
    dlg = _dialog(monitors=_mons(2))
    assert dlg.topology == "2모니터"


# ─────────── 높음 · 모니터를 막 연결한 직후 '현재 구성 비우기'가 이전 구성을 지우던 문제 ───────────


def _config_1_and_2() -> AppConfig:
    cfg = AppConfig()
    cfg.ensure_nine_slots()
    slot = cfg.get_slot(1)
    slot.set_rules_for_topology("1모니터", [_rule("one.exe")])
    slot.set_rules_for_topology("2모니터", [_rule("two.exe")])
    return cfg


def _confirm(accept: bool, alternative: bool = False, during=None):
    dlg = MagicMock()
    dlg.alternative_chosen = alternative

    def run():
        if during:
            during()
        return QDialog.DialogCode.Accepted if accept else QDialog.DialogCode.Rejected

    dlg.exec.side_effect = run
    return patch("main.ConfirmDialog", return_value=dlg)


def test_clearing_right_after_connecting_a_monitor_clears_the_new_topology_not_the_old(tmp_path) -> None:
    path = tmp_path / "c.json"
    save_config(_config_1_and_2(), path)
    with _Session(path) as ctrl:
        assert ctrl._topo == "1모니터"  # 앱은 아직 1대로 알고 있다
        _set_monitors(ctrl, 2)  # 모니터를 막 연결했다 (신호를 아직 못 받은 순간)
        with _confirm(True):
            ctrl._confirm_clear_slot(1)
        slot = ctrl._config.get_slot(1)
        assert "1모니터" in slot.layouts_by_topology  # 이전 1대용은 살아 있다
        assert "2모니터" not in slot.layouts_by_topology
    assert "1모니터" in load_config(path).config.get_slot(1).layouts_by_topology


def test_clear_is_cancelled_when_monitors_change_while_asking(tmp_path) -> None:
    path = tmp_path / "c.json"
    save_config(_config_1_and_2(), path)
    with _Session(path) as ctrl:
        _set_monitors(ctrl, 1)
        ctrl._refresh_monitors()
        with _confirm(True, during=lambda: _set_monitors(ctrl, 2)):
            ctrl._confirm_clear_slot(1)
        assert set(ctrl._config.get_slot(1).layouts_by_topology) == {"1모니터", "2모니터"}


def test_clearing_what_you_see_when_the_current_topology_has_no_own_layout(tmp_path) -> None:
    """3대인데 2대용만 저장돼 있으면 칸에는 2대용이 보인다. '현재 구성만 비우기'는 보이는 그 배치를 지운다."""
    path = tmp_path / "c.json"
    cfg = AppConfig()
    cfg.ensure_nine_slots()
    cfg.get_slot(1).name = "편집"
    cfg.get_slot(1).set_rules_for_topology("2모니터", [_rule("two.exe")])
    save_config(cfg, path)
    with _Session(path) as ctrl:
        _set_monitors(ctrl, 3)
        ctrl._refresh_monitors()
        slot = ctrl._config.get_slot(1)
        assert slot.active_rule_count("3모니터") == 1  # 폴백으로 차 있어 보인다
        with _confirm(True):
            ctrl._confirm_clear_slot(1)
        assert slot.active_rule_count("3모니터") == 0 and slot.name == ""


def test_clear_tells_when_another_topology_layout_is_still_filling_the_slot(tmp_path) -> None:
    path = tmp_path / "c.json"
    cfg = AppConfig()
    cfg.ensure_nine_slots()
    cfg.get_slot(1).set_rules_for_topology("2모니터", [_rule("two.exe")])
    cfg.get_slot(1).set_rules_for_topology("3모니터", [_rule("three.exe")])
    save_config(cfg, path)
    with _Session(path) as ctrl:
        _set_monitors(ctrl, 1)
        ctrl._refresh_monitors()
        toasts: list = []
        with _confirm(True), patch.object(ctrl, "_notify_toast", side_effect=lambda m, is_warning=False: toasts.append(m)):
            ctrl._confirm_clear_slot(1)  # 1대로 보이는 것은 가장 가까운 2대용
        assert set(ctrl._config.get_slot(1).layouts_by_topology) == {"3모니터"}
        assert any("남아" in t for t in toasts)


def test_effective_topology_key_matches_rules_fallback() -> None:
    cfg = _two_layouts_config()
    slot = cfg.get_slot(1)
    assert slot.effective_topology_key("3모니터") == "3모니터"
    assert slot.effective_topology_key("4모니터") == "3모니터"
    assert slot.effective_topology_key("1모니터") == "2모니터"
    assert AppConfig().get_slot(1).effective_topology_key("1모니터") is None


def test_screen_signals_refresh_topology_and_menu(tmp_path) -> None:
    path = tmp_path / "c.json"
    save_config(_config_1_and_2(), path)
    with _Session(path) as ctrl:
        assert ctrl._topo == "1모니터"
        _set_monitors(ctrl, 2)
        ctrl._on_screens_changed()  # 모니터 연결·배율 변화 신호가 오면
        QTest.qWait(300)  # 모아서 한 번 처리한다
        assert ctrl._topo == "2모니터"
        _set_monitors(ctrl, 1)
        QGuiApplication.primaryScreen().availableGeometryChanged.emit(QRect(0, 0, 800, 560))
        QTest.qWait(300)
        assert ctrl._topo == "1모니터"


# ─────────── 알약이 24×24만 보인 채 방치되던 문제 ───────────


def _work_areas(monkeypatch, areas):
    monkeypatch.setattr(VirtualPadWindow, "_work_areas", staticmethod(lambda: list(areas)))


@pytest.mark.parametrize("corner", [(776, 776), (790, 400), (400, 790), (-100, -100), (700, 700), (900, 900)])
def test_chip_partly_visible_is_pulled_fully_inside_the_work_area(monkeypatch, corner) -> None:
    _work_areas(monkeypatch, [(0, 0, 800, 800)])
    pad = _pad()
    pad.collapse()
    pad.move(*corner)
    pad.ensure_chip_visible()
    assert rect_fully_inside(pad.x(), pad.y(), PAD_CHIP_WIDTH, PAD_CHIP_HEIGHT, (0, 0, 800, 800)), (corner, pad.pos())


def test_chip_inside_is_left_alone(monkeypatch) -> None:
    _work_areas(monkeypatch, [(0, 0, 800, 800)])
    pad = _pad()
    pad.collapse()
    pad.move(300, 300)
    assert pad.ensure_chip_visible() is None and (pad.x(), pad.y()) == (300, 300)


def test_work_area_shrinking_after_a_scale_change_brings_the_chip_back(tmp_path, monkeypatch) -> None:
    """배율·작업 영역이 바뀌면(모니터 제거가 아니어도) 화면 변화 신호만으로 알약이 안으로 돌아온다."""
    with _Session(tmp_path / "c.json") as ctrl:
        areas = [(0, 0, 1600, 900)]
        _work_areas(monkeypatch, areas)
        ctrl._pad.show()
        ctrl._pad.collapse()
        ctrl._pad.move(1450, 800)  # 큰 작업 영역에서는 안쪽이던 자리
        areas[:] = [(0, 0, 1200, 700)]  # 배율을 올려 작업 영역이 줄었다
        QGuiApplication.primaryScreen().availableGeometryChanged.emit(QRect(0, 0, 1200, 700))
        QTest.qWait(300)
        assert rect_fully_inside(ctrl._pad.x(), ctrl._pad.y(), PAD_CHIP_WIDTH, PAD_CHIP_HEIGHT, (0, 0, 1200, 700))
        assert ctrl._config.pad_mini_position == [ctrl._pad.x(), ctrl._pad.y()]  # 새 자리가 저장됐다


# ─────────── 한 줄(640×120)로 보다가 접었다 펼치면 격자로 바뀌던 문제 ───────────


def test_strip_pad_collapses_and_expands_back_to_the_same_strip_size() -> None:
    pad = _pad()
    pad.resize(640, 120)
    QTest.qWait(10)
    sizes: list = []
    pad.size_changed.connect(lambda w, h: sizes.append((w, h)))
    pad.collapse()
    pad.expand()
    assert (pad.width(), pad.height()) == (640, 120)
    assert sizes[-1] == (640, 120)


@pytest.mark.parametrize("size", [(640, 120), (120, 640), (200, 130), (406, 441)])
def test_pad_of_any_non_icon_size_round_trips_through_collapse(size) -> None:
    pad = _pad()
    pad.resize(*size)
    QTest.qWait(10)
    pad.collapse()
    pad.expand()
    assert (pad.width(), pad.height()) == size


def test_icon_sized_pad_collapses_to_its_last_full_size_not_the_icon() -> None:
    pad = _pad()
    pad.resize(420, 460)
    QTest.qWait(10)
    pad.resize(64, 64)  # 아이콘 하나로 줄인 패드
    QTest.qWait(10)
    pad.collapse()
    pad.expand()
    assert (pad.width(), pad.height()) == (420, 460)


def test_strip_survives_restart_while_collapsed(tmp_path) -> None:
    path = tmp_path / "c.json"
    cfg = AppConfig()
    cfg.ensure_nine_slots()
    cfg.pad_layout = PAD_LAYOUT_STRIP
    cfg.pad_size = [640, 120]
    cfg.pad_collapsed = True
    save_config(cfg, path)
    with _Session(path) as ctrl:
        assert ctrl._pad.is_collapsed()
        ctrl.toggle_pad() if ctrl._pad.isVisible() else ctrl.show_pad()
        assert not ctrl._pad.is_collapsed() and (ctrl._pad.width(), ctrl._pad.height()) == (640, 120)
        assert ctrl._config.pad_size == [640, 120] and ctrl._config.pad_layout == PAD_LAYOUT_STRIP


# ─────────── 손상된 좌표로 시작이 실패하던 문제 ───────────


@pytest.mark.parametrize(
    "text",
    ["9999999999999", "1e400", "-1e400", "NaN", "Infinity", "1000001", "-1000001", "true", '"5"', "null"],
)
@pytest.mark.parametrize("key", ["pad_mini_position", "pad_position"])
def test_corrupt_coordinates_are_dropped_not_fatal(key, text) -> None:
    data = json.loads(f'{{"{key}": [{text}, 0], "pad_collapsed": true}}')  # json 은 1e400, NaN 도 읽는다
    cfg = AppConfig.from_dict(data)
    assert getattr(cfg, key) is None
    assert cfg.pad_collapsed is True


def test_valid_coordinates_including_negative_monitor_positions_are_kept() -> None:
    cfg = AppConfig.from_dict({"pad_mini_position": [-1920, -300], "pad_position": [12.0, 34]})
    assert cfg.pad_mini_position == [-1920, -300] and cfg.pad_position == [12, 34]


def test_corrupt_settings_geometry_and_size_are_dropped() -> None:
    cfg = AppConfig.from_dict(
        {"settings_geometry": [1e400, 0, 800, 600], "pad_size": [1e400, 400], "settings_page": 1e400}
    )
    assert cfg.settings_geometry is None and cfg.pad_size is None and cfg.settings_page == 0


def test_app_starts_with_corrupt_collapsed_coordinates_and_keeps_the_file(tmp_path) -> None:
    path = tmp_path / "config.json"
    path.write_text(
        '{"schema_version":1,"pad_collapsed":true,"pad_mini_position":[9999999999999,0],'
        '"pad_position":[1e400,5],"slots":[{"slot_id":1,"name":"지켜야 할 이름"}]}',
        encoding="utf-8",
    )
    with _Session(path) as ctrl:
        assert ctrl._pad.is_collapsed()  # 접힘은 유지하고, 위치만 안전한 곳으로
        ctrl._pad.show()
        assert ctrl._pad.isVisible()
        assert ctrl._config.get_slot(1).name == "지켜야 할 이름"  # 손상된 좌표 때문에 다른 설정을 잃지 않는다
    assert path.exists() and not list(tmp_path.glob("*.bak"))
    assert load_config(path).config.get_slot(1).name == "지켜야 할 이름"


# ─────────── 저장에 실패했는데 '저장했습니다' 알림이 뜨던 문제 ───────────


def _failing_save(ctrl):
    return (
        patch("main.save_config", side_effect=OSError("disk full")),
        patch("main.ErrorReportDialog"),  # 오류창은 실제로 띄우지 않는다 (띄우면 이벤트 루프가 멈춘다)
    )


def test_rename_reports_failure_instead_of_success_when_the_write_fails(tmp_path) -> None:
    path = tmp_path / "c.json"
    save_config(_cfg(), path)
    with _Session(path) as ctrl:
        toasts: list = []
        p1, p2 = _failing_save(ctrl)
        with p1, p2 as error_dialog, patch("main.TextPromptDialog") as prompt, patch.object(
            ctrl, "_notify_toast", side_effect=lambda m, is_warning=False: toasts.append((m, is_warning))
        ):
            prompt.return_value.exec.return_value = QDialog.DialogCode.Accepted
            prompt.return_value.text.return_value = "새 이름"
            ctrl._rename_slot(1)
        assert error_dialog.called  # 이유를 알려 주는 오류창은 뜬다
        assert not any("바꿨습니다" in m for m, _ in toasts)
        assert toasts[-1][1] is True and "저장하지 못해" in toasts[-1][0]


def test_capture_and_clear_report_failure_instead_of_success(tmp_path) -> None:
    path = tmp_path / "c.json"
    save_config(_cfg(), path)
    with _Session(path) as ctrl:
        toasts: list = []
        p1, p2 = _failing_save(ctrl)
        with p1, p2, patch.object(
            ctrl, "_notify_toast", side_effect=lambda m, is_warning=False: toasts.append((m, is_warning))
        ):
            fake = _FakeCapture(ctrl._topo, [_rule("chrome.exe")])
            with patch("main.CaptureDialog", return_value=fake):
                ctrl.open_capture_dialog(1)
            with _confirm(True):
                ctrl._confirm_clear_slot(1)
        assert toasts and not any(("저장했습니다" in m) or ("비웠습니다" in m) for m, _ in toasts)
        assert all(w for _, w in toasts)  # 전부 경고다


def test_successful_save_still_shows_the_success_toast(tmp_path) -> None:
    path = tmp_path / "c.json"
    save_config(_cfg(), path)
    with _Session(path) as ctrl:
        toasts: list = []
        with patch("main.TextPromptDialog") as prompt, patch.object(
            ctrl, "_notify_toast", side_effect=lambda m, is_warning=False: toasts.append((m, is_warning))
        ):
            prompt.return_value.exec.return_value = QDialog.DialogCode.Accepted
            prompt.return_value.text.return_value = "성공 이름"
            ctrl._rename_slot(1)
        assert toasts == [("1번 이름을 '성공 이름'(으)로 바꿨습니다.", False)]


# ─────────── 주의 · 같은 핸들 재사용과 중복 ───────────


def test_other_process_reusing_a_window_handle_does_not_inherit_the_old_placement() -> None:
    wins = [_win(1, "chrome.exe"), _win(2, "ego.exe", 500, 300)]
    dlg = _dialog(windows=wins)
    win = next(w for _c, w in dlg._row_checks if w.hwnd == 2)
    dlg._place_window(win, 1, NormRect(0, 0, 0.5, 1))
    assert 2 in dlg._placements
    reused = _win(2, "other.exe", 500, 300)  # 같은 핸들, 다른 프로세스
    reused.pid = 99999
    dlg._windows_provider = lambda _t: [wins[0], reused]
    dlg._reload_windows()
    assert 2 not in dlg._placements
    dlg._on_save()
    other = next(r for r in dlg.result_rules if r.exe_name == "other.exe")
    assert other.monitor_index == 0  # 처음 캡처한 자리


def test_same_window_is_kept_when_the_handle_and_process_are_unchanged() -> None:
    wins = [_win(1, "chrome.exe"), _win(2, "ego.exe", 500, 300)]
    dlg = _dialog(windows=wins)
    win = next(w for _c, w in dlg._row_checks if w.hwnd == 2)
    dlg._place_window(win, 1, NormRect(0, 0, 0.5, 1))
    dlg._reload_windows()
    assert dlg._placements[2].monitor_index == 1


def test_duplicate_handles_make_one_window_and_one_rule() -> None:
    wins = [_win(1, "chrome.exe"), _win(1, "chrome.exe")]
    dlg = _dialog(windows=wins)
    assert len(dlg._live_windows) == 1 and len(dlg._row_checks) == 1
    dlg._on_save()
    assert len(dlg.result_rules) == 1


# ─────────── 경미 · 3분할 가운데·오른쪽 사이 1px 빈틈 ───────────


@pytest.mark.parametrize("width", [1365, 1366, 1440, 1600, 1920, 2559, 2560, 3440, 3840])
@pytest.mark.parametrize("left", [-1366, 0, 1920])
def test_default_three_way_split_has_no_gap_or_overlap_at_any_width(width, left) -> None:
    work = PixelRect(left, -1080, left + width, -40)
    split3 = next(t for t in default_snap_templates() if t.template_id == "split_3")
    px = [norm_to_pixel(z.rect, work) for z in split3.zones]
    assert px[0].left == work.left and px[2].right == work.right
    assert px[0].right == px[1].left and px[1].right == px[2].left, [(p.left, p.right) for p in px]


@pytest.mark.parametrize("template_id", ["split_2", "split_3", "split_4", "split_70_30", "split_top_bottom"])
def test_every_default_template_tiles_the_work_area_exactly(template_id) -> None:
    work = PixelRect(-1366, -1080, 0, -40)
    tpl = next(t for t in default_snap_templates() if t.template_id == template_id)
    covered = [[0] * work.width for _ in range(1)]  # 한 행(맨 위 줄)만 세도 가로 빈틈을 알 수 있다
    for z in tpl.zones:
        p = norm_to_pixel(z.rect, work)
        if p.top == work.top:
            for x in range(p.left, p.right):
                covered[0][x - work.left] += 1
    assert set(covered[0]) == {1}  # 빈틈(0)도 겹침(2)도 없다
