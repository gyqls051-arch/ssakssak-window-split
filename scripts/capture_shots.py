"""QT_QPA_PLATFORM=offscreen 기반 UI 스크린샷 5종 생성 스크립트 (실제 바탕화면 창 미간섭)."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QApplication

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
from app.promo import default_promo
from app.switcher import SwitchIssue, SwitchReport
from app.ui.capture_dialog import CaptureDialog
from app.ui.dialogs import ConfirmDialog, ErrorReportDialog, ExitPromoDialog
from app.ui.pad import VirtualPadWindow
from app.ui.settings import SettingsWindow
from app.ui.snap_overlay import SnapOverlayWindow
from app.ui.theme import build_stylesheet, get_theme, init_app_font

OUT_DIR = Path(tempfile.gettempdir()) / "shots-window-split"


def _mock_monitors() -> list[MonitorInfo]:
    return [
        MonitorInfo(
            index=0,
            device_name="\\\\.\\DISPLAY1",
            is_primary=True,
            work_rect=PixelRect(0, 0, 2560, 1400),
            monitor_rect=PixelRect(0, 0, 2560, 1440),
            dpi_x=120,
            dpi_y=120,
        ),
        MonitorInfo(
            index=1,
            device_name="\\\\.\\DISPLAY2",
            is_primary=False,
            work_rect=PixelRect(2560, 0, 4480, 1040),
            monitor_rect=PixelRect(2560, 0, 4480, 1080),
            dpi_x=96,
            dpi_y=96,
        ),
    ]


def _mock_config() -> AppConfig:
    cfg = AppConfig(
        theme="dark",
        snap_enabled=True,
        snap_template_id="split_3",
        minimize_others_on_switch=True,
        auto_place_enabled=True,
        auto_place_rules=[
            AutoPlaceRule(
                rule_id="a1",
                app_label="VS Code",
                exe_name="Code.exe",
                monitor_index=0,
                rect=NormRect(0.0, 0.0, 0.5, 1.0),
            ),
            AutoPlaceRule(
                rule_id="a2",
                app_label="Chrome",
                exe_name="chrome.exe",
                monitor_index=1,
                rect=NormRect(0.0, 0.0, 1.0, 1.0),
            ),
        ],
    )
    cfg.ensure_nine_slots()

    s1 = cfg.get_slot(1)
    s1.name = "편집 모드"
    s1.icon = "film"
    s1.accent = "#ff6f42"
    s1.set_rules_for_topology(
        "2모니터",
        [
            WindowRule(
                app_label="Premiere Pro (타임라인)",
                exe_name="Adobe Premiere Pro.exe",
                exe_path="C:\\Program Files\\Adobe\\Adobe Premiere Pro\\Adobe Premiere Pro.exe",
                title_contains="타임라인",
                order_index=0,
                monitor_index=0,
                rect=NormRect(0.0, 0.0, 0.65, 1.0),
                launch_policy=LAUNCH_POLICY_AUTO_LAUNCH,
            ),
            WindowRule(
                app_label="Premiere Pro (프로그램 모니터)",
                exe_name="Adobe Premiere Pro.exe",
                exe_path="C:\\Program Files\\Adobe\\Adobe Premiere Pro\\Adobe Premiere Pro.exe",
                title_contains="모니터",
                order_index=1,
                monitor_index=0,
                rect=NormRect(0.65, 0.0, 0.35, 1.0),
                launch_policy=LAUNCH_POLICY_RUNNING_ONLY,
                include_tool_window=True,
            ),
            WindowRule(
                app_label="소스 폴더 (탐색기)",
                exe_name="explorer.exe",
                exe_path="C:\\Windows\\explorer.exe",
                monitor_index=1,
                rect=NormRect(0.0, 0.0, 1.0, 1.0),
                launch_policy=LAUNCH_POLICY_RUNNING_ONLY,
            ),
        ],
    )

    s2 = cfg.get_slot(2)
    s2.name = "개발 모드"
    s2.icon = "code"
    s2.accent = "#3b82f6"
    s2.set_rules_for_topology(
        "2모니터",
        [
            WindowRule(
                app_label="Claude Code",
                exe_name="Claude.exe",
                exe_path="C:\\Users\\User\\AppData\\Local\\AnthropicClaude\\Claude.exe",
                monitor_index=0,
                rect=NormRect(0.0, 0.0, 0.5, 1.0),
                launch_policy=LAUNCH_POLICY_AUTO_LAUNCH,
            ),
            WindowRule(
                app_label="Codex / VS Code",
                exe_name="Code.exe",
                exe_path="C:\\Users\\User\\AppData\\Local\\Programs\\Microsoft VS Code\\Code.exe",
                monitor_index=0,
                rect=NormRect(0.5, 0.0, 0.5, 1.0),
                launch_policy=LAUNCH_POLICY_AUTO_LAUNCH,
            ),
            WindowRule(
                app_label="문서 브라우저",
                exe_name="chrome.exe",
                exe_path="C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
                monitor_index=1,
                rect=NormRect(0.0, 0.0, 1.0, 1.0),
                launch_policy=LAUNCH_POLICY_RUNNING_ONLY,
            ),
        ],
    )

    s3 = cfg.get_slot(3)
    s3.name = "문서 모드"
    s3.icon = "doc"
    s3.accent = "#10b981"
    s3.set_rules_for_topology(
        "2모니터",
        [
            WindowRule(
                app_label="Notion",
                exe_name="Notion.exe",
                monitor_index=0,
                rect=NormRect(0.0, 0.0, 0.55, 1.0),
            ),
            WindowRule(
                app_label="Chrome 리서치",
                exe_name="chrome.exe",
                monitor_index=0,
                rect=NormRect(0.55, 0.0, 0.45, 1.0),
            ),
        ],
    )

    s4 = cfg.get_slot(4)
    s4.name = "썸네일 작업"
    s4.icon = "palette"
    s4.accent = "#8b5cf6"
    s4.set_rules_for_topology(
        "2모니터",
        [
            WindowRule(
                app_label="Photoshop",
                exe_name="Photoshop.exe",
                monitor_index=0,
                rect=NormRect(0.0, 0.0, 1.0, 1.0),
            ),
        ],
    )

    return cfg


def _mock_live_windows(include_tools: bool) -> list[LiveWindow]:
    items = [
        LiveWindow(
            hwnd=1002,
            pid=102,
            exe_name="Claude.exe",
            exe_path="C:\\Apps\\Claude.exe",
            class_name="Chrome_WidgetWin_1",
            title="Claude — 싹싹김치 창분할 기획 및 코드 리뷰",
            rect=PixelRect(0, 0, 1280, 1400),
            extended_rect=PixelRect(0, 0, 1280, 1400),
            monitor_index=0,
        ),
        LiveWindow(
            hwnd=1003,
            pid=103,
            exe_name="Code.exe",
            exe_path="C:\\Apps\\Code.exe",
            class_name="Chrome_WidgetWin_1",
            title="switcher.py — Visual Studio Code",
            rect=PixelRect(1280, 0, 2560, 1400),
            extended_rect=PixelRect(1280, 0, 2560, 1400),
            monitor_index=0,
        ),
        LiveWindow(
            hwnd=1004,
            pid=104,
            exe_name="chrome.exe",
            exe_path="C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
            class_name="Chrome_WidgetWin_1",
            title="싹싹김치 공홈 — Google Chrome",
            rect=PixelRect(2560, 0, 3520, 1040),
            extended_rect=PixelRect(2560, 0, 3520, 1040),
            monitor_index=1,
        ),
        LiveWindow(
            hwnd=1006,
            pid=104,
            exe_name="chrome.exe",
            exe_path="C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
            class_name="Chrome_WidgetWin_1",
            title="GitHub Releases — Google Chrome",
            rect=PixelRect(3520, 0, 4480, 1040),
            extended_rect=PixelRect(3520, 0, 4480, 1040),
            monitor_index=1,
        ),
    ]
    if include_tools:
        items.append(
            LiveWindow(
                hwnd=1005,
                pid=101,
                exe_name="Adobe Premiere Pro.exe",
                exe_path="C:\\Program Files\\Adobe\\Adobe Premiere Pro.exe",
                class_name="DroverLord",
                title="Program Monitor (분리 패널)",
                rect=PixelRect(1664, 0, 2560, 1400),
                extended_rect=PixelRect(1664, 0, 2560, 1400),
                monitor_index=0,
                is_tool_window=True,
            )
        )
    return items


def _grab_with_backdrop(widget, bg_hex: str = "#0e0b0a", pad: int = 24) -> QPixmap:
    widget.show()
    QApplication.processEvents()
    pm = widget.grab()
    canvas = QPixmap(pm.width() + pad * 2, pm.height() + pad * 2)
    canvas.fill(QColor(bg_hex))
    p = QPainter(canvas)
    p.drawPixmap(pad, pad, pm)
    p.end()
    widget.hide()
    return canvas


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv)
    init_app_font(app)
    theme = get_theme("dark")
    app.setStyleSheet(build_stylesheet(theme))

    monitors = _mock_monitors()
    cfg = _mock_config()

    # 1. 가상 패드 3x3
    pad = VirtualPadWindow(cfg, theme, "2모니터")
    pad.refresh(cfg, theme, "2모니터", active_slot_id=1)
    ok_report = SwitchReport(slot_id=1, slot_name="편집 모드", topology="2모니터", moved_count=3)
    pad.show_toast(ok_report.summary_text())
    _grab_with_backdrop(pad, "#100d0b", pad=28).save(str(OUT_DIR / "01-virtual-pad.png"))

    # 2. 메인 설정창 (모니터 미리보기 + 앱별 실행 정책)
    settings = SettingsWindow(cfg, monitors, theme)
    settings.select_page(0)
    settings.select_slot(1)
    settings.resize(1080, 720)
    settings.show()
    QApplication.processEvents()
    settings.grab().save(str(OUT_DIR / "02-settings-main.png"))
    settings.hide()

    # 3. 현재 화면 캡처 다이얼로그
    cap = CaptureDialog(
        config=cfg,
        monitors=monitors,
        windows_provider=_mock_live_windows,
        theme=theme,
        initial_slot_id=5,
        own_pid=99999,
    )
    cap.resize(760, 640)
    cap.show()
    QApplication.processEvents()
    cap.grab().save(str(OUT_DIR / "03-capture-dialog.png"))
    cap.hide()

    # 4. 자석 스냅 오버레이 미리보기
    overlay = SnapOverlayWindow(theme)
    demo_mon = MonitorInfo(
        index=0,
        device_name="\\\\.\\DISPLAY1",
        is_primary=True,
        work_rect=PixelRect(0, 0, 1280, 720),
        monitor_rect=PixelRect(0, 0, 1280, 720),
    )
    overlay.set_state(demo_mon, cfg.active_snap_template(), active_zone_idx=1)
    overlay.setGeometry(0, 0, 1280, 720)
    overlay.show()
    QApplication.processEvents()
    ov_pm = overlay.grab()
    bg_desk = QPixmap(1280, 720)
    bg_desk.fill(QColor("#1f242d"))
    dp = QPainter(bg_desk)
    dp.drawPixmap(0, 0, ov_pm)
    dp.end()
    bg_desk.save(str(OUT_DIR / "04-snap-overlay.png"))
    overlay.hide()

    # 5. 필수 상태창 모음 (실제 SwitchReport.summary_text() 사용)
    sample_issue = SwitchIssue(
        app_label="작업 관리자 (Taskmgr)",
        reason_title="작업 관리자 창을 이동하지 못했습니다",
        cause="관리자 권한으로 실행된 프로그램이라 일반 권한 앱에서 위치를 바꿀 수 없습니다.",
        action_hint="창을 직접 옮기거나, 싹싹김치 창분할을 관리자 권한으로 실행해 주세요.",
        technical_detail="exe=Taskmgr.exe, hwnd=0x001A04B2, win32=5 (ERROR_ACCESS_DENIED)",
    )
    sample_report = SwitchReport(
        slot_id=2,
        slot_name="개발 모드",
        topology="2모니터",
        moved_count=2,
        issues=[sample_issue],
    )
    err_dlg = ErrorReportDialog(
        title="'개발 모드' 전환 중 확인이 필요한 항목",
        summary=sample_report.summary_text(),
        issues=sample_report.issues,
        theme=theme,
    )
    err_dlg.show()
    QApplication.processEvents()
    pm_err = err_dlg.grab()
    err_dlg.hide()

    promo_dlg = ExitPromoDialog(default_promo(), theme)
    promo_dlg.show()
    QApplication.processEvents()
    pm_promo = promo_dlg.grab()
    promo_dlg.hide()

    confirm_dlg = ConfirmDialog(
        title="슬롯 1 덮어쓰기",
        message="슬롯 1('편집 모드')에는 2모니터 구성에 앱 3개가 저장되어 있습니다.\n현재 화면 배치로 덮어쓸까요?",
        confirm_label="덮어쓰기",
        cancel_label="취소",
        theme=theme,
    )
    confirm_dlg.show()
    QApplication.processEvents()
    pm_confirm = confirm_dlg.grab()
    confirm_dlg.hide()

    gap = 24
    right_h = pm_promo.height() + gap + pm_confirm.height()
    total_w = gap + pm_err.width() + gap + max(pm_promo.width(), pm_confirm.width()) + gap
    total_h = gap + max(pm_err.height(), right_h) + gap
    composite = QPixmap(total_w, total_h)
    composite.fill(QColor("#100d0b"))
    cp = QPainter(composite)
    cp.drawPixmap(gap, gap, pm_err)
    rx = gap + pm_err.width() + gap
    cp.drawPixmap(rx, gap, pm_promo)
    cp.drawPixmap(rx, gap + pm_promo.height() + gap, pm_confirm)
    cp.end()
    composite.save(str(OUT_DIR / "05-exit-promo-and-states.png"))

    print("Saved 5 screenshots to:", OUT_DIR)
    return 0


if __name__ == "__main__":
    sys.exit(main())
