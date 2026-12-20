"""모든 화면을 가짜 데이터로 그려 PNG 로 저장한다. 창을 화면에 띄우지 않고, 실제 설정과 실제 창은 건드리지 않는다.

    python scripts/capture_shots.py --out <폴더> [--theme light|dark] [--scale 1.25] [--long] [--only 이름] [--desk "#20242c"]
"""

from __future__ import annotations

import argparse
import copy
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TOPO = "2모니터"
SLOTS = (
    ("편집 모드", "film", "#b7a3ff"),
    ("문서 작업", "doc", "#f8a5b1"),
    ("자료 조사", "globe", "#aadaff"),
    ("온라인 수업", "monitor", "#ffcf43"),
    ("음악 감상", "audio", "#f2bbff"),
    ("영상 회의", "chat", "#a5e8be"),
    ("코딩", "code", "#ff9d6a"),
    ("게임", "grid", "#75dddc"),
)


def build_data(long_names: bool):
    from app.models import (
        LAUNCH_POLICY_AUTO_LAUNCH,
        LAUNCH_POLICY_RUNNING_ONLY,
        AppConfig,
        AutoPlaceRule,
        LiveWindow,
        MonitorInfo,
        NormRect,
        PixelRect,
        WindowRule,
    )

    monitors = [
        MonitorInfo(0, "\\\\.\\DISPLAY1", True, PixelRect(0, 0, 1920, 1040), PixelRect(0, 0, 1920, 1080)),
        MonitorInfo(1, "\\\\.\\DISPLAY2", False, PixelRect(1920, 0, 3840, 1040), PixelRect(1920, 0, 3840, 1080)),
    ]
    cfg = AppConfig(
        snap_enabled=True,
        auto_place_enabled=True,
        auto_place_rules=[
            AutoPlaceRule("a1", "VS Code", "Code.exe", monitor_index=0, rect=NormRect(0.0, 0.0, 0.5, 1.0)),
            AutoPlaceRule("a2", "Chrome", "chrome.exe", monitor_index=1, rect=NormRect(0.0, 0.0, 1.0, 1.0)),
        ],
    )
    cfg.ensure_nine_slots()
    edit = [
        WindowRule(app_label="Premiere Pro", exe_name="Adobe Premiere Pro.exe", monitor_index=0,
                   rect=NormRect(0.0, 0.0, 0.64, 1.0), launch_policy=LAUNCH_POLICY_AUTO_LAUNCH),
        WindowRule(app_label="파일 탐색기", exe_name="explorer.exe", monitor_index=0,
                   rect=NormRect(0.64, 0.0, 0.36, 1.0), launch_policy=LAUNCH_POLICY_RUNNING_ONLY),
        WindowRule(app_label="Chrome", exe_name="chrome.exe", monitor_index=1,
                   rect=NormRect(0.0, 0.0, 1.0, 1.0), launch_policy=LAUNCH_POLICY_AUTO_LAUNCH),
    ]
    if long_names:
        edit[0].app_label = "아주 긴 이름을 가진 영상 편집 프로그램 2026 한국어 정식판.final_final_v12"
        edit[1].title_contains = "2026년 12월 촬영본 원본 보관함 (백업 전)"
        edit += [
            WindowRule(app_label=f"보조 창 {i}", exe_name="tool.exe", order_index=i, monitor_index=i % 2,
                       rect=NormRect(0.1 * i, 0.1 * i, 0.4, 0.4))
            for i in range(1, 6)
        ]
    for sid, (name, icon, accent) in enumerate(SLOTS, 1):
        slot = cfg.get_slot(sid)
        slot.name, slot.icon, slot.accent = name, icon, accent
        slot.set_rules_for_topology(TOPO, edit if sid == 1 else [
            WindowRule(app_label="Chrome", exe_name="chrome.exe", rect=NormRect(0.0, 0.0, 1.0, 1.0))
        ])
    if long_names:
        cfg.get_slot(1).name = "편집 모드 · 유튜브 장편과 쇼츠 같이"
        cfg.get_slot(4).name = "온라인 수업과 회의 준비 자료"

    def window(hwnd, exe, title, rect, mon):
        return LiveWindow(hwnd, hwnd, exe, f"C:\\Apps\\{exe}", "Main", title, rect, rect, mon)

    windows = [
        window(1, "Adobe Premiere Pro.exe", "인터뷰_최종.prproj - Adobe Premiere Pro", PixelRect(0, 0, 1229, 1040), 0),
        window(2, "explorer.exe", "2026년 12월 촬영본", PixelRect(1229, 0, 1920, 1040), 0),
        window(3, "chrome.exe", "자료 조사 노트 - 이름이 아주 길어서 한 줄에 다 들어가지 않는 문서 - Google Chrome",
               PixelRect(1920, 0, 3840, 1040), 1),
    ]
    return cfg, monitors, windows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(Path(tempfile.gettempdir()) / "shots-window-split"))
    ap.add_argument("--theme", default="light", choices=("light", "dark"))
    ap.add_argument("--scale", default="1")
    ap.add_argument("--long", action="store_true", help="긴 이름과 많은 앱으로 그린다")
    ap.add_argument("--only", default="", help="이 글자가 들어간 화면만")
    ap.add_argument("--desk", default="#d4d2ca", help="패드와 대화상자 뒤에 깔 바탕화면 색")
    args = ap.parse_args()
    os.environ["QT_SCALE_FACTOR"] = args.scale

    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPixmap
    from PySide6.QtWidgets import QApplication, QWidget

    from app import APP_VERSION
    from app.models import AppConfig
    from app.switcher import SwitchIssue
    from app.ui.capture_dialog import CaptureDialog
    from app.ui.dialogs import (
        ConfirmDialog,
        ErrorReportDialog,
        ExitPromoDialog,
        SwitchProgressDialog,
        UpdateDialog,
    )
    from app.ui.pad import VirtualPadWindow
    from app.ui.settings import SettingsWindow
    from app.ui.snap_overlay import SnapOverlayWindow
    from app.ui.theme import build_stylesheet, get_theme, init_app_font
    from app.ui.widgets import TextPromptDialog

    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv[:1])
    init_app_font(app)
    theme = get_theme(args.theme)
    app.setStyleSheet(build_stylesheet(theme))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    cfg, monitors, windows = build_data(args.long)
    cfg.theme = args.theme
    suffix = f"-{args.theme}" + ("-long" if args.long else "") + (f"-{args.scale}x" if args.scale != "1" else "")
    saved = 0

    def wanted(name: str) -> bool:
        return args.only in name

    def shot(name: str, widget: QWidget, size=None, backdrop: str = "") -> None:
        nonlocal saved
        # 화면에 나타나지 않고 초점도 가져가지 않는다
        widget.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        widget.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        widget.show()
        if size:
            widget.resize(*size)
        for _ in range(3):
            app.processEvents()
        pm = widget.grab()
        if backdrop:
            canvas = QPixmap(pm.size())
            canvas.setDevicePixelRatio(pm.devicePixelRatio())
            canvas.fill(QColor(backdrop))
            painter = QPainter(canvas)
            painter.drawPixmap(0, 0, pm)
            painter.end()
            pm = canvas
        pm.save(str(out / f"{name}{suffix}.png"))
        saved += 1

    if wanted("settings"):
        win = SettingsWindow(cfg, monitors, theme)
        for w, h in ((400, 600), (520, 760), (669, 769), (700, 600), (900, 760), (1280, 900)):
            shot(f"settings-{w}x{h}", win, (w, h))
        win.select_slot(9)
        for w, h in ((400, 600), (900, 760)):
            shot(f"settings-empty-{w}x{h}", win, (w, h))
        win.select_slot(1)
        win.show_toast("3개 창을 제자리에 놓았습니다.", undo_callback=lambda: None)
        shot("settings-toast-900x760", win, (900, 760))
        win._toast.hide()
        for index, page in ((1, "switch"), (2, "snap"), (3, "general")):
            win.select_page(index)
            for w, h in ((400, 600), (900, 760)):
                shot(f"settings-{page}-{w}x{h}", win, (w, h))
                bar = win._pages.currentWidget().findChildren(type(win._work_scroll))[0].verticalScrollBar()
                if bar.maximum():
                    bar.setValue(bar.maximum())
                    shot(f"settings-{page}-{w}x{h}-bottom", win, (w, h))
                    bar.setValue(0)
        win.hide()

    if wanted("pad"):
        pad = VirtualPadWindow(cfg, theme, TOPO)
        pad.refresh(cfg, theme, TOPO, 1)
        for w, h in ((64, 64), (64, 200), (200, 64), (130, 130), (200, 200), (640, 98), (100, 640), (406, 441),
                     (504, 504), (640, 640)):
            shot(f"pad-{w}x{h}", pad, (w, h), args.desk)
        pad.collapse(notify=False)
        shot("pad-chip", pad, None, args.desk)
        pad.expand(notify=False)
        fresh = AppConfig()
        fresh.ensure_nine_slots()
        first = VirtualPadWindow(fresh, theme, TOPO)
        for w, h in ((406, 441), (406, 336), (640, 120), (640, 98), (120, 640), (130, 130), (200, 300), (64, 200)):
            shot(f"pad-first-{w}x{h}", first, (w, h), args.desk)
        first.hide()
        # 하나만 저장하고 나머지는 빈 패드
        fresh.slots[0] = copy.deepcopy(cfg.slots[0])
        first.refresh(fresh, theme, TOPO, 0)
        for w, h in ((406, 441), (640, 120)):
            shot(f"pad-one-{w}x{h}", first, (w, h), args.desk)
        first.hide()
        pad.resize(406, 441)
        pad._buttons[4]._hovered = True
        pad._buttons[1]._keyboard_focus = True
        pad._buttons[1].hasFocus = lambda: True
        shot("pad-hover-focus", pad, (406, 441), args.desk)
        pad.hide()

    if wanted("capture"):
        dlg = CaptureDialog(cfg, monitors, lambda _tools: windows, theme, initial_slot_id=9, own_pid=99)
        for w, h in ((484, 572), (760, 720)):
            shot(f"capture-{w}x{h}", dlg, (w, h), args.desk)
        dlg.hide()

    issue = SwitchIssue(
        app_label="작업 관리자",
        reason_title="작업 관리자 창을 옮기지 못했습니다",
        cause="관리자 권한으로 실행된 프로그램이라 일반 권한 앱에서 위치를 바꿀 수 없습니다.",
        action_hint="창을 직접 옮기거나, 싹싹창분할을 관리자 권한으로 실행해 주세요.",
        technical_detail="exe=Taskmgr.exe, win32=5",
    )
    issue2 = SwitchIssue(
        app_label="Chrome",
        reason_title="창을 찾지 못했습니다",
        cause="저장할 때의 창 제목과 맞는 창이 없습니다.",
        action_hint="창을 연 뒤 작업공간을 다시 눌러 주세요.",
    )
    new_version = {
        "kind": "new_version",
        "latest": "1.2.0",  # 지금 버전(APP_VERSION)보다 높은 값이어야 '1.1.0 → 1.1.0' 같은 화면이 안 나온다
        "release_notes": "작업공간 전환이 빨라졌습니다.",
        "download_url": "https://github.com/gyqls051-arch/ssakssak-window-split/releases",
    }
    dialogs = {
        "dialog-clear": lambda: ConfirmDialog(
            "1번 작업공간 비우기",
            "1번 작업공간('편집 모드')에서 어떤 배치를 삭제할까요?\n\n기본은 현재 화면 구성(2모니터)의 배치만 삭제합니다. "
            "다른 모니터 구성용으로 저장한 배치는 그대로 남습니다.",
            "현재 구성만 비우기", "취소", destructive=True, theme=theme, alternative_label="모든 화면 구성 비우기"),
        "dialog-notice": lambda: ConfirmDialog(
            "싹싹창분할이 이미 켜져 있습니다", "작업 표시줄 오른쪽 트레이에서 아이콘을 눌러 주세요.", "확인", "", theme=theme),
        "dialog-error": lambda: ErrorReportDialog(
            "'편집 모드' 전환 중 확인이 필요한 항목", "창 2개를 놓았고 2개를 확인해 주세요.", [issue, issue2], theme),
        "dialog-progress": lambda: SwitchProgressDialog("편집 모드", theme),
        "dialog-title-rule": lambda: TextPromptDialog(
            "제목으로 창 구분하기", "같은 앱의 창이 여러 개일 때, 창 제목에 이 글이 들어간 창만 고릅니다. 비우면 제목을 따지지 않습니다.",
            "", "예: 타임라인", theme),
        "dialog-exit": lambda: ExitPromoDialog(theme),
        "dialog-update-new": lambda: UpdateDialog(new_version, APP_VERSION, theme),
        "dialog-update-latest": lambda: UpdateDialog({"kind": "uptodate", "latest": APP_VERSION}, APP_VERSION, theme),
        "dialog-update-error": lambda: UpdateDialog({"kind": "error"}, APP_VERSION, theme),
        "dialog-update-stop": lambda: UpdateDialog(
            {"kind": "killswitch", "message": "이 버전은 더 이상 쓸 수 없습니다."}, APP_VERSION, theme),
    }
    for name, make in dialogs.items():
        if wanted(name):
            dlg = make()
            if name == "dialog-progress":
                dlg.update_progress(45, "Premiere Pro 창이 뜨기를 기다리는 중")
            shot(name, dlg, backdrop=args.desk)
            dlg.hide()

    # 앱 안 업데이트 창의 단계별 모습(가짜 진행기로 상태만 흘려 보낸다. 네트워크·설치 없음)
    from PySide6.QtCore import QObject, Signal

    class _FakeFlow(QObject):
        state_changed = Signal(str, dict)
        state = "idle"
        last_info: dict = {}
        busy = False

        def start(self, expected=None):
            return True

        def cancel(self):
            pass

        def confirm_install(self, minimized=False):
            return True

    steps = {
        "update-inapp-1-first": [],
        "update-inapp-2-checking": [("checking", {})],
        "update-inapp-3-downloading": [("checking", {}), ("downloading", {"done": 12 * 1024 * 1024, "total": 28 * 1024 * 1024})],
        "update-inapp-4-ready": [("ready", {"version": "1.2.0"})],
        "update-inapp-5-installing": [("ready", {"version": "1.2.0"}), ("installing", {})],
        "update-inapp-6-failed-offline": [("failed", {"code": "offline", "message": "인터넷에 연결하지 못했어요."})],
        "update-inapp-7-failed-digest": [("failed", {"code": "bad_digest", "message": "받은 파일이 공식 파일과 달라서 쓰지 않았어요."})],
        "update-inapp-9-blocked-save": [("ready", {"version": "1.2.0"}), ("ready", {"version": "1.2.0", "blocked": "설정을 저장하지 못해서 업데이트를 멈췄어요. 앱은 그대로 켜 두었어요."})],
        "update-inapp-8-failed-notready": [("failed", {"code": "not_ready", "message": "새 버전 파일을 아직 준비하는 중이에요. 잠시 뒤에 다시 해 보거나 다운로드 페이지에서 받아 주세요."})],
    }
    for name, events in steps.items():
        if wanted(name) or wanted("dialog-update"):
            flow = _FakeFlow()
            dlg = UpdateDialog(new_version, APP_VERSION, theme, flow=flow)
            dlg.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
            dlg.show()
            for state, info in events:
                flow.state, flow.last_info = state, dict(info)  # 화면은 신호가 아니라 이 상태를 읽어 그린다
                flow.state_changed.emit(state, info)
            shot(name, dlg, backdrop=args.desk)
            dlg.hide()
    if wanted("update-portable") or wanted("dialog-update"):
        shot("update-portable-open-page", UpdateDialog(new_version, APP_VERSION, theme, install_kind="portable"), backdrop=args.desk)
    if wanted("update-tray") or wanted("dialog-update"):
        from app.models import AppConfig as _Cfg
        from app.ui.tray import TrayController

        tray = TrayController()
        tray.set_update_available("1.2.0")
        tray.rebuild_menu(cfg, "2모니터")
        shot("update-tray-menu", tray._menu, backdrop=args.desk)

    if wanted("snap-overlay"):
        overlay = SnapOverlayWindow(theme)
        overlay._template, overlay._active_zone_idx = cfg.active_snap_template(), 1
        shot("snap-overlay", overlay, (1280, 720), "#6f8296")
        overlay.hide()

    print(f"{saved}장 저장: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
