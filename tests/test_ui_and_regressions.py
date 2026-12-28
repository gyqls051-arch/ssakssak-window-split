"""UI 보안(B1 PlainText), 라이선스·브랜딩(B2/B3), 스냅/오버레이(M2/m5/m6/M19), 캡처(M13), UI 상태(M17/M18/m4/m13/m16) 회귀 테스트."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QRect, QTimer, Qt
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from app.models import (
    PROMO_MODE_ON_EXIT,
    AppConfig,
    LiveWindow,
    MonitorInfo,
    PixelRect,
)
from app.promo import PROMO_BADGE
from app.snap import MagneticSnapController
from app.switcher import SwitchIssue
from app.ui.capture_dialog import CaptureDialog
from app.ui.dialogs import ConfirmDialog, ErrorReportDialog, ExitPromoDialog, SwitchProgressDialog
from app.ui.snap_overlay import SnapOverlayWindow, compute_logical_overlay_rect
from app.ui.theme import build_stylesheet, get_theme, plain_label
from app.win32_api import VK_ESCAPE, VK_LBUTTON, VK_SHIFT, WindowOpResult
from main import _is_rect_visible_on_screens

ROOT = Path(__file__).resolve().parent.parent


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_b1_plain_label_and_dialogs_block_html_unc_injection() -> None:
    """B1 회귀: <img src=//localhost/...> 창 제목이 HTML로 해석되지 않고 PlainText로 유지된다."""
    _app()
    theme = get_theme("dark")
    evil_title = "<img src=//localhost/C$/Users/Public/z.png>"

    lbl = plain_label(evil_title)
    assert lbl.textFormat() == Qt.TextFormat.PlainText
    assert lbl.text() == evil_title

    mon = MonitorInfo(
        index=0,
        device_name="\\\\.\\DISPLAY1",
        is_primary=True,
        work_rect=PixelRect(0, 0, 1920, 1040),
        monitor_rect=PixelRect(0, 0, 1920, 1080),
    )
    evil_win = LiveWindow(
        hwnd=100,
        pid=200,
        exe_name="chrome.exe",
        exe_path="C:\\Apps\\chrome.exe",
        class_name="Chrome_WidgetWin_1",
        title=evil_title,
        rect=PixelRect(0, 0, 960, 1040),
        extended_rect=PixelRect(0, 0, 960, 1040),
        monitor_index=0,
    )
    cfg = AppConfig()
    cfg.ensure_nine_slots()
    cap = CaptureDialog(cfg, [mon], lambda _t: [evil_win], theme, own_pid=9999)
    text_labels = [l for l in cap.findChildren(QLabel) if l.text()]
    assert any(evil_title in l.text() for l in text_labels)
    for l in text_labels:
        assert l.textFormat() == Qt.TextFormat.PlainText, f"Non-PlainText label: {l.text()!r}"

    err = ErrorReportDialog(
        title=evil_title,
        summary=evil_title,
        issues=[SwitchIssue(app_label=evil_title, reason_title=evil_title, cause=evil_title, action_hint=evil_title)],
        theme=theme,
    )
    for l in err.findChildren(QLabel):
        if l.text():
            assert l.textFormat() == Qt.TextFormat.PlainText


def test_b2_lgpl_onedir_and_full_license_texts() -> None:
    """B2 회귀: onedir(COLLECT) 스펙, LICENSES/ 4종 전문, THIRD_PARTY_NOTICES 정확성 검증."""
    spec = (ROOT / "build.spec").read_text(encoding="utf-8")
    assert "COLLECT(" in spec
    assert "exclude_binaries=True" in spec
    assert "LICENSES" in spec

    notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert "Qt Exception" not in notices
    assert "shiboken6" in notices
    assert "onedir" in notices
    # n11: OpenSSL 고지 포함 + 포터블 최상위 복사. GPL 전용 부품과 안 쓰는 Mesa 는 포장에서 뺀다.
    assert "OpenSSL" in notices
    assert "qt6virtualkeyboard" in spec and "opengl32sw" in spec
    assert "shutil.copytree" in spec

    release_yml = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "dist/SsakKimchiWindowSplit/THIRD_PARTY_NOTICES.md" in release_yml
    assert "dist/SsakKimchiWindowSplit/LICENSES/LGPL-3.0.txt" in release_yml

    # n13: 사용자 파일 보호 — 설치 중 알 수 없는 파일을 지우지 않는다. keep-list.txt 는 빌드 점검용이다.
    iss = (ROOT / "installer.iss").read_text(encoding="utf-8")
    assert "[InstallDelete]" not in iss
    assert "ssPostInstall" in iss and "keep-list.txt" in iss
    assert "SweepStale" not in iss and "DelTree" not in iss and "RemoveDir(" not in iss

    for fname in ("LGPL-3.0.txt", "GPL-3.0.txt", "PSF-2.0.txt", "PYINSTALLER-COPYING.txt"):
        p = ROOT / "LICENSES" / fname
        assert p.is_file() and p.stat().st_size > 5000, f"Missing or truncated license: {fname}"


def test_b3_and_m13_offcut_branding_isolation_and_start_exit_copy() -> None:
    """B3 & m13: README/팝업에 자매 브랜드 표현 제거, 시작/종료 팝업 문구 분리."""
    _app()
    theme = get_theme("dark")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "자매" not in readme

    exit_dlg = ExitPromoDialog(theme)
    exit_texts = [l.text() for l in exit_dlg.findChildren(QLabel) if l.text()]
    assert PROMO_BADGE == "추천 도구 · AD" and PROMO_BADGE in exit_texts
    assert all("자매" not in t for t in exit_texts)
    assert "종료" in exit_dlg.windowTitle()

    # 시작할 때 띄우는 팝업은 없앴다: 종류를 고르는 인자도, 전용 그림도 남지 않는다
    with pytest.raises(TypeError):
        ExitPromoDialog(theme, trigger="on_start")
    assert not (ROOT / "app" / "assets" / "popup_start.png").exists()


def test_promo_image_label_uses_signal_not_instance_monkeypatch() -> None:
    """회귀: 광고 이미지 라벨에 mousePressEvent를 인스턴스 monkeypatch로 할당하면
    PySide6 객체 수명이 깨져 이후 위젯 생성 시 access violation이 발생했다.
    서브클래스+Signal 방식이어야 하며, 반복 생성/파괴 후에도 위젯 생성이 안전해야 한다."""
    import gc

    _app()
    theme = get_theme("dark")
    dlg = ExitPromoDialog(theme)
    labels = [l for l in dlg.findChildren(QLabel) if l.objectName() == "AdImage"]
    assert labels, "embedded popup image label missing"
    label = labels[0]
    assert "mousePressEvent" not in label.__dict__, "instance monkeypatch regression"
    assert hasattr(type(label), "clicked"), "clickable label must expose a Qt Signal"

    for _ in range(10):
        d = ExitPromoDialog(theme)
        del d
    gc.collect()
    # 손상됐다면 이후 painting/위젯 생성에서 access violation으로 프로세스가 죽는다.
    probe = ExitPromoDialog(theme)
    assert probe is not None
    snap = SnapOverlayWindow(theme)
    snap.hide()


def test_m2_and_m19_snap_overlay_clickthrough_and_150_dpi_scaling() -> None:
    """M2 & M19(4): 스냅 오버레이 클릭 통과 플래그 및 150% DPI 논리 좌표 변환."""
    _app()
    theme = get_theme("dark")
    overlay = SnapOverlayWindow(theme)
    assert bool(overlay.windowFlags() & Qt.WindowType.WindowTransparentForInput)
    assert overlay.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    assert overlay.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

    mon_150 = MonitorInfo(
        index=0,
        device_name="\\\\.\\DISPLAY1",
        is_primary=True,
        work_rect=PixelRect(0, 0, 1920, 1032),
        monitor_rect=PixelRect(0, 0, 1920, 1080),
        dpi_x=144,  # 150%
        dpi_y=144,
    )
    with patch("app.ui.snap_overlay.QGuiApplication.screens", return_value=[]):
        logical = compute_logical_overlay_rect(mon_150)
    assert logical == QRect(0, 0, 1280, 688)


def test_r3_same_resolution_dual_monitors_mixed_dpi_and_wm_dpichanged_reapply() -> None:
    """R3 회귀: FHD 2대(1번 125% (0,0) + 2번 100% (1920,0))에서 2번 모니터가 (0,0)으로 오매핑되지 않고,
    WM_DPICHANGED로 물리 좌표가 어긋나면 GetWindowRect 확인 후 한 번 더 재적용한다."""
    _app()

    class _FakeScreen:
        def __init__(self, name: str, geom: QRect, dpr: float) -> None:
            self._name = name
            self._geom = geom
            self._dpr = dpr

        def name(self) -> str:
            return self._name

        def geometry(self) -> QRect:
            return self._geom

        def devicePixelRatio(self) -> float:
            return self._dpr

    mon1 = MonitorInfo(
        index=0,
        device_name=r"\\.\DISPLAY1",
        is_primary=True,
        work_rect=PixelRect(0, 0, 1920, 1032),
        monitor_rect=PixelRect(0, 0, 1920, 1080),
        dpi_x=120,  # 125%
        dpi_y=120,
    )
    mon2 = MonitorInfo(
        index=1,
        device_name=r"\\.\DISPLAY2",
        is_primary=False,
        work_rect=PixelRect(1920, 0, 3840, 1040),
        monitor_rect=PixelRect(1920, 0, 3840, 1080),
        dpi_x=96,  # 100%
        dpi_y=96,
    )

    # 1) 장치 이름으로 2번 모니터 정확 매칭
    screens_named = [
        _FakeScreen(r"\\.\DISPLAY1", QRect(0, 0, 1536, 864), 1.25),
        _FakeScreen(r"\\.\DISPLAY2", QRect(1920, 0, 1920, 1080), 1.0),
    ]
    with patch("app.ui.snap_overlay.QGuiApplication.screens", return_value=screens_named):
        r1 = compute_logical_overlay_rect(mon1)
        r2 = compute_logical_overlay_rect(mon2)
    assert r1 == QRect(0, 0, 1536, 826)
    assert r2 == QRect(1920, 0, 1920, 1040)
    assert r2.x() == 1920  # 1번 모니터 (0,0)으로 잘못 매핑되면 실패

    # 2) 장치 이름이 비어 있어도 물리 원점으로 2번 모니터 정확 매칭
    screens_unnamed = [
        _FakeScreen("", QRect(0, 0, 1536, 864), 1.25),
        _FakeScreen("", QRect(1920, 0, 1920, 1080), 1.0),
    ]
    with patch("app.ui.snap_overlay.QGuiApplication.screens", return_value=screens_unnamed):
        r2_by_origin = compute_logical_overlay_rect(mon2)
    assert r2_by_origin == QRect(1920, 0, 1920, 1040)

    # 3) 배치 후 GetWindowRect가 WM_DPICHANGED로 어긋난 크기(2400)를 돌려주면 set_window_physical_rect 2회 호출
    overlay = SnapOverlayWindow(get_theme("dark"))
    tpl = AppConfig().active_snap_template()
    applied_rects: list[PixelRect] = []
    with patch("app.ui.snap_overlay.IS_WINDOWS", True), \
         patch("app.ui.snap_overlay.QGuiApplication.platformName", return_value="windows"), \
         patch("app.ui.snap_overlay.QGuiApplication.screens", return_value=screens_named), \
         patch("app.ui.snap_overlay.set_window_physical_rect", side_effect=lambda _h, r, topmost=True: applied_rects.append(r) or True), \
         patch("app.ui.snap_overlay.get_window_physical_rect", return_value=PixelRect(1920, 0, 4320, 1300)):
        overlay.set_state(mon2, tpl, 0)
    assert len(applied_rects) == 2
    assert applied_rects[0] == PixelRect(1920, 0, 3840, 1040)
    assert applied_rects[1] == PixelRect(1920, 0, 3840, 1040)
    overlay.hide()


def test_m19_and_m5_m6_magnetic_snap_drag_drop_resize_esc_and_reject_cache() -> None:
    """M19(3) & m5/m6: Shift+드래그 스냅 동작, 부적격 창 캐시, 리사이즈 제외, Esc 취소 검증."""
    _app()
    mon = MonitorInfo(
        index=0,
        device_name="\\\\.\\DISPLAY1",
        is_primary=True,
        work_rect=PixelRect(0, 0, 1920, 1040),
        monitor_rect=PixelRect(0, 0, 1920, 1080),
    )

    class _SnapBackend:
        def __init__(self) -> None:
            self.enum_calls = 0
            self.rect = PixelRect(100, 100, 900, 700)
            self.moved: list[tuple[int, PixelRect]] = []
            self.windows = [
                LiveWindow(1, 9999, "WindowSplit.exe", "", "Qt6QWindowIcon", "Self", self.rect, self.rect, 0),
                LiveWindow(2, 200, "notepad.exe", "", "Notepad", "Note", self.rect, self.rect, 0),
            ]

        def get_own_pid(self) -> int:
            return 9999

        def is_window_alive(self, hwnd: int) -> bool:
            return True

        def is_window_hung(self, hwnd: int) -> bool:
            return False

        def restore_window(self, hwnd: int) -> WindowOpResult:
            return WindowOpResult(ok=True)

        def enumerate_monitors(self) -> list[MonitorInfo]:
            return [mon]

        def enumerate_windows(self, include_tool_windows: bool = False) -> list[LiveWindow]:
            self.enum_calls += 1
            return list(self.windows)

        def get_window_rects(self, hwnd: int):
            return (self.rect, self.rect)

        def move_and_show_window(self, hwnd: int, target_rect: PixelRect, show_state: str, bring_to_front: bool = True, raise_zorder: bool = True):
            self.moved.append((hwnd, target_rect))
            return WindowOpResult(ok=True)

        def minimize_window(self, hwnd: int):
            return WindowOpResult(ok=True)

    cfg = AppConfig(snap_enabled=True, snap_template_id="split_2")
    backend = _SnapBackend()
    ctrl = MagneticSnapController(backend, lambda: cfg)

    # m5: 자체 창(1) 위에서 Shift+LButton 유지 시 1회만 열거하고 캐시됨
    with patch("app.snap.is_key_down", side_effect=lambda vk: vk in (VK_LBUTTON, VK_SHIFT)), \
         patch("app.snap.get_foreground_hwnd", return_value=1):
        for _ in range(5):
            ctrl._tick()
    assert backend.enum_calls == 1

    # 버튼 해제 -> 상태 초기화
    with patch("app.snap.is_key_down", return_value=False):
        ctrl._tick()

    # m6: 일반 창(2) 리사이즈(width 변경) -> 오버레이가 뜨지 않음
    overlays: list[int] = []
    ctrl.overlay_update.connect(lambda _m, _t, idx: overlays.append(idx))
    with patch("app.snap.is_key_down", side_effect=lambda vk: vk in (VK_LBUTTON, VK_SHIFT)), \
         patch("app.snap.get_foreground_hwnd", return_value=2), \
         patch("app.snap.get_cursor_pos", return_value=(200, 200)):
        ctrl._tick()  # 시작 기록
        backend.rect = PixelRect(80, 100, 900, 700)  # 왼쪽 가장자리 리사이즈(폭 변화)
        ctrl._tick()
    assert overlays == []

    # 버튼 해제
    with patch("app.snap.is_key_down", return_value=False):
        ctrl._tick()

    # 정상 이동(폭·높이 동일, 위치 20px 이동) -> 오버레이 표시 -> Esc 취소 시 드롭해도 스냅 안 됨
    backend.rect = PixelRect(100, 100, 900, 700)
    backend.windows[1].rect = backend.rect
    with patch("app.snap.is_key_down", side_effect=lambda vk: vk in (VK_LBUTTON, VK_SHIFT)), \
         patch("app.snap.get_foreground_hwnd", return_value=2), \
         patch("app.snap.get_cursor_pos", return_value=(200, 200)):
        ctrl._tick()
        backend.rect = PixelRect(120, 120, 920, 720)
        ctrl._tick()
    assert overlays == [0]

    with patch("app.snap.is_key_down", side_effect=lambda vk: vk in (VK_LBUTTON, VK_SHIFT, VK_ESCAPE)):
        ctrl._tick()
    with patch("app.snap.is_key_down", return_value=False):
        ctrl._tick()
    assert backend.moved == []

    # 정상 이동 후 드롭 -> 실제로 스냅 이동 호출됨 (동기 테스트 위해 Thread.start 패치)
    overlays.clear()
    backend.rect = PixelRect(100, 100, 900, 700)
    backend.windows[1].rect = backend.rect
    with patch("app.snap.is_key_down", side_effect=lambda vk: vk in (VK_LBUTTON, VK_SHIFT)), \
         patch("app.snap.get_foreground_hwnd", return_value=2), \
         patch("app.snap.get_cursor_pos", return_value=(1400, 300)):
        ctrl._tick()
        backend.rect = PixelRect(130, 130, 930, 730)
        ctrl._tick()
    assert overlays == [1]

    with patch("app.snap.is_key_down", return_value=False), \
         patch("threading.Thread.start", lambda self: self.run()):
        ctrl._tick()
    assert len(backend.moved) == 1
    assert backend.moved[0] == (2, PixelRect(960, 0, 1920, 1040))


def test_r1_maximized_and_half_snapped_drag_allowed_while_edge_and_corner_resize_rejected() -> None:
    """R1 회귀: 최대화 창·Windows 반쪽 붙임 창 드래그(복원으로 크기 변경)는 스냅 허용, 한 변/모서리 리사이즈는 거부."""
    _app()
    mon = MonitorInfo(
        index=0,
        device_name=r"\\.\DISPLAY1",
        is_primary=True,
        work_rect=PixelRect(0, 0, 1920, 1040),
        monitor_rect=PixelRect(0, 0, 1920, 1080),
    )

    class _R1Backend:
        def __init__(self, start_rect: PixelRect) -> None:
            self.rect = start_rect
            self.moved: list[tuple[int, PixelRect]] = []
            self.windows = [
                LiveWindow(2, 200, "chrome.exe", "", "Chrome_WidgetWin_1", "Browser", start_rect, start_rect, 0),
            ]

        def get_own_pid(self) -> int:
            return 9999

        def is_window_alive(self, hwnd: int) -> bool:
            return True

        def is_window_hung(self, hwnd: int) -> bool:
            return False

        def restore_window(self, hwnd: int) -> WindowOpResult:
            return WindowOpResult(ok=True)

        def enumerate_monitors(self) -> list[MonitorInfo]:
            return [mon]

        def enumerate_windows(self, include_tool_windows: bool = False) -> list[LiveWindow]:
            return list(self.windows)

        def get_window_rects(self, hwnd: int):
            return (self.rect, self.rect)

        def move_and_show_window(
            self, hwnd: int, target_rect: PixelRect, show_state: str, bring_to_front: bool = True, raise_zorder: bool = True
        ):
            self.moved.append((hwnd, target_rect))
            return WindowOpResult(ok=True)

        def minimize_window(self, hwnd: int):
            return WindowOpResult(ok=True)

    def _run_drag(
        start_rect: PixelRect, next_rect: PixelRect, show_state: str = "normal"
    ) -> tuple[list[int], list[tuple[int, PixelRect]]]:
        cfg = AppConfig(snap_enabled=True, snap_template_id="split_2")
        backend = _R1Backend(start_rect)
        backend.windows[0].show_state = show_state
        ctrl = MagneticSnapController(backend, lambda: cfg)
        overlays: list[int] = []
        ctrl.overlay_update.connect(lambda _m, _t, idx: overlays.append(idx))
        with patch("app.snap.is_key_down", side_effect=lambda vk: vk in (VK_LBUTTON, VK_SHIFT)), \
             patch("app.snap.get_foreground_hwnd", return_value=2), \
             patch("app.snap.get_cursor_pos", return_value=(1400, 300)):
            ctrl._tick()
            backend.rect = next_rect
            ctrl._tick()
        with patch("app.snap.is_key_down", return_value=False), \
             patch("threading.Thread.start", lambda self: self.run()):
            ctrl._tick()
        return overlays, backend.moved

    # 1) 최대화 창 드래그 -> Windows가 원래 크기로 복원하며 네 변이 함께 이동 -> 스냅 허용
    ov_max, mv_max = _run_drag(PixelRect(-8, -8, 1928, 1048), PixelRect(260, 24, 1260, 724))
    assert ov_max == [1]
    assert mv_max == [(2, PixelRect(960, 0, 1920, 1040))]

    # 1-1) 제목 줄 왼쪽을 잡고 끌면 Windows 는 왼쪽 위 모서리를 그대로 두고 복원한다 -> 최대화였으므로 스냅 허용
    ov_left, mv_left = _run_drag(PixelRect(-8, -8, 1928, 1040), PixelRect(-8, -7, 412, 293), "maximized")
    assert ov_left == [1]
    assert mv_left == [(2, PixelRect(960, 0, 1920, 1040))]

    # 2) Windows 반쪽 붙임 창 드래그(대각선 복원 및 수직 하강 복원 모두) -> 스냅 허용
    ov_half, mv_half = _run_drag(PixelRect(0, 0, 960, 1040), PixelRect(40, 28, 840, 628))
    assert ov_half == [1]
    assert len(mv_half) == 1

    ov_half_down, mv_half_down = _run_drag(PixelRect(0, 0, 960, 1040), PixelRect(0, 32, 800, 632))
    assert ov_half_down == [1]
    assert len(mv_half_down) == 1

    # 3) 한 변 리사이즈(좌/우/상/하) 및 모서리 리사이즈 -> 맞은편 변 고정 -> 스냅 거부
    base = PixelRect(100, 100, 900, 700)
    resize_cases = [
        PixelRect(80, 100, 900, 700),    # 왼쪽 변
        PixelRect(100, 100, 950, 700),   # 오른쪽 변
        PixelRect(100, 75, 900, 700),    # 위쪽 변
        PixelRect(100, 100, 900, 760),   # 아래쪽 변
        PixelRect(130, 130, 900, 700),   # 왼쪽 위 모서리
        PixelRect(100, 100, 960, 760),   # 오른쪽 아래 모서리
    ]
    for resized in resize_cases:
        ov, mv = _run_drag(base, resized)
        assert ov == [], f"resize should not show overlay: {resized}"
        assert mv == [], f"resize should not snap: {resized}"


def test_m13_capture_dialog_excludes_self_and_system_windows_even_with_tools() -> None:
    """M13: 캡처 목록은 자체 창·작업표시줄·바탕화면을 항상 제외한다."""
    _app()
    theme = get_theme("dark")
    mon = MonitorInfo(0, "\\\\.\\DISPLAY1", True, PixelRect(0, 0, 1920, 1040), PixelRect(0, 0, 1920, 1080))
    own_pid = 4242
    raw = [
        LiveWindow(1, own_pid, "WindowSplit.exe", "", "Qt6QWindowIcon", "설정창", PixelRect(0, 0, 900, 700), PixelRect(0, 0, 900, 700), 0),
        LiveWindow(2, 500, "explorer.exe", "", "Shell_TrayWnd", "작업표시줄", PixelRect(0, 1040, 1920, 1080), PixelRect(0, 1040, 1920, 1080), 0, is_tool_window=True),
        LiveWindow(3, 500, "explorer.exe", "", "Progman", "바탕화면", PixelRect(0, 0, 1920, 1080), PixelRect(0, 0, 1920, 1080), 0, is_tool_window=True),
        LiveWindow(4, 300, "Code.exe", "C:\\Apps\\Code.exe", "Chrome_WidgetWin_1", "VS Code", PixelRect(0, 0, 960, 1040), PixelRect(0, 0, 960, 1040), 0),
    ]
    cfg = AppConfig(include_tool_windows_experimental=True)
    cfg.ensure_nine_slots()
    cap = CaptureDialog(cfg, [mon], lambda _inc: raw, theme, own_pid=own_pid)
    assert [w.hwnd for _, w in cap._row_checks] == [4]


def test_m17_offscreen_pad_detection_and_m18_svg_qss_and_m4_m16_dialogs() -> None:
    """M17, M18, m4, m16 회귀 테스트."""
    _app()
    theme = get_theme("dark")

    # M17: 화면 밖 패드 감지
    class _FakeScreen:
        def availableGeometry(self) -> QRect:
            return QRect(0, 0, 1920, 1040)

    assert _is_rect_visible_on_screens(QRect(5000, 5000, 400, 380), [_FakeScreen()]) is False
    assert _is_rect_visible_on_screens(QRect(100, 100, 400, 380), [_FakeScreen()]) is True

    # M18: 체크·드롭다운 SVG 자산 실존 및 QSS 포함
    for name, files in (
        ("light", ("check_white.svg", "chevron_down_light.svg")),
        ("dark", ("check_dark.svg", "chevron_down_dark.svg")),
    ):
        qss = build_stylesheet(get_theme(name))
        assert all(f in qss for f in files), name
    assert (ROOT / "app" / "assets" / "check_dark.svg").is_file()
    assert (ROOT / "app" / "assets" / "check_white.svg").is_file()
    assert (ROOT / "app" / "assets" / "chevron_down_dark.svg").is_file()
    assert (ROOT / "app" / "assets" / "chevron_down_light.svg").is_file()

    # m4: 진행창 reject(Esc) 시 cancel_requested 발신
    prog = SwitchProgressDialog("편집 모드", theme)
    cancelled = []
    prog.cancel_requested.connect(lambda: cancelled.append(True))
    prog.reject()
    assert cancelled == [True]

    # m16: 파괴적 확인창 기본 버튼 = 취소
    dlg = ConfirmDialog("슬롯 비우기", "삭제할까요?", "슬롯 비우기", destructive=True, theme=theme)
    assert dlg.cancel_btn.isDefault() is True
    assert dlg.confirm_btn.isDefault() is False


def test_n7_exit_promo_once_and_killswitch_quit_cleanly_inside_event_loop() -> None:
    """n7 회귀: 시작할 때는 팝업이 없고, 종료할 때 한 번만 뜬다. 팝업 중 종료를 또 누르거나
    killswitch를 받아도 고아 프로세스 없이 이벤트 루프가 끝난다."""
    from app.storage import LoadResult
    from main import SsakWindowSplitController

    app = _app()
    cfg = AppConfig(promo_mode=PROMO_MODE_ON_EXIT, promo_snooze_date="")
    cfg.ensure_nine_slots()

    class _NoopBackend:
        def get_own_pid(self) -> int:
            return 9999

        def enumerate_monitors(self) -> list[MonitorInfo]:
            return [MonitorInfo(0, r"\\.\DISPLAY1", True, PixelRect(0, 0, 1920, 1040), PixelRect(0, 0, 1920, 1080))]

        def enumerate_windows(self, include_tool_windows: bool = False) -> list[LiveWindow]:
            return []

        def get_window_rects(self, hwnd: int):
            return None

        def is_window_alive(self, hwnd: int) -> bool:
            return False

        def is_window_hung(self, hwnd: int) -> bool:
            return False

        def restore_window(self, hwnd: int) -> WindowOpResult:
            return WindowOpResult(ok=True)

        def move_and_show_window(self, *args, **kwargs) -> WindowOpResult:
            return WindowOpResult(ok=True)

        def minimize_window(self, hwnd: int) -> WindowOpResult:
            return WindowOpResult(ok=True)

    # 케이스 1: 종료 팝업 중 트레이 종료를 또 누름 -> 팝업은 한 번뿐이고 app.exec()가 정상 반환
    promo_opened = []
    orig_exec = ExitPromoDialog.exec

    def _tracked_promo_exec(self_dlg):
        promo_opened.append(True)
        # 팝업이 열린 직후 트레이에서 종료를 누른 상황 시뮬레이션
        QTimer.singleShot(10, ctrl.request_quit)
        QTimer.singleShot(40, self_dlg.accept)
        return orig_exec(self_dlg)

    with patch("main.Win32Backend", return_value=_NoopBackend()), \
         patch("main.load_config", return_value=LoadResult(config=cfg)), \
         patch("main.check_for_update"), \
         patch("app.hotkeys.GlobalHotkeyManager.reload", return_value=[]), \
         patch.object(ExitPromoDialog, "exec", _tracked_promo_exec):
        ctrl = SsakWindowSplitController(app, start_minimized=True)
        ctrl.start()
        # start() 직후(app.exec() 진입 전)에는 팝업이 아직 열리지 않아야 함
        assert promo_opened == []
        for _ in range(5):
            app.processEvents()
        assert promo_opened == []  # 시작 뒤 이벤트가 돌아도 뜨지 않는다
        QTimer.singleShot(0, ctrl.request_quit)
        # 안전 타임아웃(고아 루프 방지)
        guard = QTimer()
        guard.setSingleShot(True)
        guard.timeout.connect(lambda: app.exit(99))
        guard.start(2000)
        rc = app.exec()
        guard.stop()

    assert promo_opened == [True]
    assert rc == 0
    assert ctrl._quitting is True

    # 케이스 2: killswitch 수신 -> UpdateDialog 후 app.exec() 정상 종료
    from app.ui.dialogs import UpdateDialog

    cfg2 = AppConfig(promo_mode="off")
    cfg2.ensure_nine_slots()
    ks_opened = []
    orig_upd_exec = UpdateDialog.exec

    def _tracked_upd_exec(self_dlg):
        ks_opened.append(True)
        QTimer.singleShot(10, self_dlg.accept)
        return orig_upd_exec(self_dlg)

    with patch("main.Win32Backend", return_value=_NoopBackend()), \
         patch("main.load_config", return_value=LoadResult(config=cfg2)), \
         patch("main.check_for_update"), \
         patch("app.hotkeys.GlobalHotkeyManager.reload", return_value=[]), \
         patch.object(UpdateDialog, "exec", _tracked_upd_exec):
        ctrl2 = SsakWindowSplitController(app, start_minimized=True)
        ctrl2.start()
        ctrl2._on_update_result(
            {"kind": "killswitch", "message": "긴급 점검", "latest": "1.0.1"},
            manual=False,
            safety_only=False,
        )
        # singleShot(0)으로 지연되었으므로 아직 실행 전
        assert ks_opened == []
        guard2 = QTimer()
        guard2.setSingleShot(True)
        guard2.timeout.connect(lambda: app.exit(99))
        guard2.start(2000)
        rc2 = app.exec()
        guard2.stop()

    assert ks_opened == [True]
    assert rc2 == 0
    assert ctrl2._quitting is True


def test_update_snooze_and_skip_actually_suppress_auto_alerts() -> None:
    """회귀: '7일 동안 안 보기'/'이 버전 건너뛰기' 저장 후에도 자동 알림이 다시 뜨던 배선 버그.
    컨트롤러는 should_show_update_alert 로 억제를 강제해야 한다 (수동 확인·force_update는 예외)."""
    from app.storage import LoadResult
    from main import SsakWindowSplitController
    from ssak_update import UpdateAlertPrefs

    app = _app()
    cfg = AppConfig(promo_mode="off")
    cfg.ensure_nine_slots()

    class _NoopBackend:
        def get_own_pid(self) -> int:
            return 9999

        def enumerate_monitors(self) -> list[MonitorInfo]:
            return [MonitorInfo(0, r"\\.\DISPLAY1", True, PixelRect(0, 0, 1920, 1040), PixelRect(0, 0, 1920, 1080))]

        def enumerate_windows(self, include_tool_windows: bool = False) -> list[LiveWindow]:
            return []

        def get_window_rects(self, hwnd: int):
            return None

        def is_window_alive(self, hwnd: int) -> bool:
            return False

        def is_window_hung(self, hwnd: int) -> bool:
            return False

        def restore_window(self, hwnd: int) -> WindowOpResult:
            return WindowOpResult(ok=True)

        def move_and_show_window(self, *args, **kwargs) -> WindowOpResult:
            return WindowOpResult(ok=True)

        def minimize_window(self, hwnd: int) -> WindowOpResult:
            return WindowOpResult(ok=True)

    import time

    with patch("main.Win32Backend", return_value=_NoopBackend()), \
         patch("main.load_config", return_value=LoadResult(config=cfg)), \
         patch("main.check_for_update"), \
         patch("app.hotkeys.GlobalHotkeyManager.reload", return_value=[]):
        ctrl = SsakWindowSplitController(app, start_minimized=False)
        ctrl.start()

        shown = []

        import app.ui.dialogs as dlg_mod
        orig_exec = dlg_mod.UpdateDialog.exec
        dlg_mod.UpdateDialog.exec = lambda self_dlg: shown.append(True) or 0
        try:
            new_result = {"kind": "new_version", "latest": "1.1.0", "message": "새 버전"}
            force_result = {"kind": "force_update", "latest": "1.1.0", "required": True, "message": "지원 종료"}

            # 1) 건너뛴 버전은 자동 알림 억제
            ctrl._update_prefs = UpdateAlertPrefs(skipped_version="1.1.0")
            ctrl._on_update_result(dict(new_result), manual=False, safety_only=False)
            assert shown == []

            # 2) 같은 버전이라도 수동 확인이면 표시
            ctrl._on_update_result(dict(new_result), manual=True, safety_only=False)
            assert len(shown) == 1

            # 3) 더 새 버전(1.2.0)은 건너뛰기와 무관하게 표시
            ctrl._on_update_result({"kind": "new_version", "latest": "1.2.0"}, manual=False, safety_only=False)
            assert len(shown) == 2

            # 4) snooze 기간에는 자동 알림 억제
            ctrl._update_prefs = UpdateAlertPrefs(snooze_until=time.time() + 3 * 86400.0)
            ctrl._on_update_result(dict(new_result), manual=False, safety_only=False)
            assert len(shown) == 2

            # 5) snooze 중에도 force_update는 항상 표시
            ctrl._on_update_result(dict(force_result), manual=False, safety_only=False)
            assert len(shown) == 3
        finally:
            dlg_mod.UpdateDialog.exec = orig_exec
            ctrl._quitting = True


def test_dialogs_after_a_switch_are_not_hidden_behind_other_apps() -> None:
    """단축키로 전환하면 앞 창은 다른 앱이다. 앱을 켤지 묻는 창과 실패 안내가 그 뒤에 깔리지 않아야 한다."""
    import inspect

    from main import SsakWindowSplitController as Controller

    theme = get_theme("light")
    for dlg in (ConfirmDialog("앱을 켤까요?", "꺼진 앱", "앱 켜기", theme=theme), ErrorReportDialog("실패", "요약", [], theme)):
        Controller._keep_in_sight(dlg)
        assert dlg.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
        assert dlg.windowFlags() & Qt.WindowType.FramelessWindowHint
        dlg.deleteLater()
    for method in (Controller._ask_launch_closed, Controller._on_switch_finished):
        assert "self._keep_in_sight(" in inspect.getsource(method)
