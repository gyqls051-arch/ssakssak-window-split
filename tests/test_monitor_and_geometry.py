"""비율 변환, 멀티모니터 DPI/음수/y-오프셋 좌표, DWM 보정, 클램프, 최소화 복원 좌표(M14), 혼합 DPI(M6) 테스트."""

from __future__ import annotations

from app.models import LiveWindow, MonitorInfo, NormRect, PixelRect, WindowRule, WorkspaceSlot
from app.monitor import (
    clamp_pixel_rect,
    compensate_dwm_rect,
    compute_dwm_border_margins,
    norm_to_pixel,
    pixel_to_norm,
    rects_differ_significantly,
    resolve_target_monitor,
    topology_key,
    workspace_rect_to_screen_rect,
)
from app.switcher import capture_windows_to_rules


def _sample_three_monitors() -> list[MonitorInfo]:
    return [
        MonitorInfo(
            index=0,
            device_name="\\\\.\\DISPLAY2",
            is_primary=False,
            work_rect=PixelRect(-1920, 0, 0, 1040),
            monitor_rect=PixelRect(-1920, 0, 0, 1080),
            dpi_x=96,
            dpi_y=96,
        ),
        MonitorInfo(
            index=1,
            device_name="\\\\.\\DISPLAY1",
            is_primary=True,
            work_rect=PixelRect(0, 0, 2560, 1400),
            monitor_rect=PixelRect(0, 0, 2560, 1440),
            dpi_x=120,
            dpi_y=120,
        ),
        MonitorInfo(
            index=2,
            device_name="\\\\.\\DISPLAY3",
            is_primary=False,
            work_rect=PixelRect(2560, 0, 6400, 2100),
            monitor_rect=PixelRect(2560, 0, 6400, 2160),
            dpi_x=144,
            dpi_y=144,
        ),
    ]


def test_ratio_roundtrip_across_resolutions_and_negative_coords() -> None:
    monitors = _sample_three_monitors()
    left_mon = monitors[0]  # -1920..0, 100%
    uhd_mon = monitors[2]  # 2560..6400, 150%

    orig = PixelRect(-960, 0, 0, 1040)
    norm = pixel_to_norm(orig, left_mon.work_rect)
    assert abs(norm.x - 0.5) < 0.002
    assert abs(norm.y - 0.0) < 0.002
    assert abs(norm.w - 0.5) < 0.002
    assert abs(norm.h - 1.0) < 0.002

    restored = norm_to_pixel(norm, uhd_mon.work_rect)
    assert restored.left == 2560 + 1920
    assert restored.right == 6400
    assert restored.top == 0
    assert restored.bottom == 2100


def test_monitor_y_offset_preserved_in_roundtrip() -> None:
    """M19(6): 상단 작업표시줄(y=48), 상단(y=-1080) 및 하단(y=1080) 보조 모니터의 y 오프셋이 clamp에 가려지지 않고 정확히 반영됨."""
    # 경계(y=0, y+h=1)가 아닌 내부 비율(y=0.25, h=0.4)을 사용해 work_rect.top 누락 시 clamp가 숨기지 못하도록 검증
    interior = NormRect(0.1, 0.25, 0.5, 0.4)

    top_taskbar_work = PixelRect(0, 48, 1920, 1080)  # height=1032
    restored_bar = norm_to_pixel(interior, top_taskbar_work)
    assert restored_bar.top == 48 + round(0.25 * 1032)  # 306 (오프셋 무시 시 258로 clamp에 걸리지 않고 실패)
    assert restored_bar.bottom == restored_bar.top + round(0.4 * 1032)
    norm_bar = pixel_to_norm(restored_bar, top_taskbar_work)
    assert abs(norm_bar.y - 0.25) < 0.002

    upper_mon_work = PixelRect(0, -1080, 1920, -40)  # height=1040
    restored_upper = norm_to_pixel(interior, upper_mon_work)
    assert restored_upper.top == -1080 + round(0.25 * 1040)  # -820 (오프셋 무시 시 -456으로 클램프되어 실패)
    assert restored_upper.bottom == -820 + round(0.4 * 1040)
    norm_upper = pixel_to_norm(restored_upper, upper_mon_work)
    assert abs(norm_upper.y - 0.25) < 0.002

    lower_mon_work = PixelRect(0, 1080, 1920, 2120)  # height=1040
    restored_lower = norm_to_pixel(interior, lower_mon_work)
    assert restored_lower.top == 1080 + round(0.25 * 1040)  # 1340 (오프셋 무시 시 1080으로 클램프되어 실패)
    assert restored_lower.bottom == 1340 + round(0.4 * 1040)
    norm_lower = pixel_to_norm(restored_lower, lower_mon_work)
    assert abs(norm_lower.y - 0.25) < 0.002


def test_clamp_preserves_negative_left_monitor_bounds() -> None:
    """M19(7): 왼쪽 보조 모니터(-1920..0) 클램프 시 왼쪽 하한이 0으로 망가지지 않고 -1920을 유지."""
    left_work = PixelRect(-1920, 0, 0, 1040)
    offscreen_far_left = PixelRect(-2500, 100, -1540, 1040)
    clamped = clamp_pixel_rect(offscreen_far_left, left_work)
    assert clamped.left == -1920
    assert clamped.right == -960

    inside_left = PixelRect(-1500, 0, -500, 1040)
    clamped2 = clamp_pixel_rect(inside_left, left_work)
    assert clamped2.left == -1500
    assert clamped2.right == -500


def test_clamp_prevents_offscreen_and_tiny_windows() -> None:
    work = PixelRect(0, 0, 1920, 1040)
    way_outside = PixelRect(5000, -400, 5020, -390)
    clamped = clamp_pixel_rect(way_outside, work)
    assert clamped.left >= work.left
    assert clamped.top >= work.top
    assert clamped.right <= work.right
    assert clamped.bottom <= work.bottom
    assert clamped.width >= 160
    assert clamped.height >= 100


def test_dwm_border_compensation_and_minimized_guard() -> None:
    win_rect = PixelRect(93, 100, 907, 1007)
    ext_rect = PixelRect(100, 100, 900, 1000)
    assert compute_dwm_border_margins(win_rect, ext_rect) == (7, 0, 7, 7)

    desired = PixelRect(0, 0, 960, 1040)
    comp = compensate_dwm_rect(desired, win_rect, ext_rect)
    assert comp == PixelRect(-7, 0, 967, 1047)

    bogus_win = PixelRect(-32000, -32000, -31840, -31960)
    assert compute_dwm_border_margins(bogus_win, ext_rect) == (0, 0, 0, 0)


def test_m14_minimized_window_captures_normal_rect_not_tiny_8_percent() -> None:
    """M14: 최소화된 창(-32000, 160x30)을 저장해도 rcNormalPosition 복원 좌표(예: 오른쪽 절반)로 기록."""
    mon_top_bar = MonitorInfo(
        index=0,
        device_name="\\\\.\\DISPLAY1",
        is_primary=True,
        work_rect=PixelRect(0, 40, 1920, 1080),
        monitor_rect=PixelRect(0, 0, 1920, 1080),
    )
    # 작업 영역 좌표계 rcNormalPosition (960, 0, 1920, 1040) -> 화면 좌표계 (960, 40, 1920, 1080)
    screen_normal = workspace_rect_to_screen_rect(PixelRect(960, 0, 1920, 1040), [mon_top_bar])
    assert screen_normal == PixelRect(960, 40, 1920, 1080)

    min_win = LiveWindow(
        hwnd=77,
        pid=770,
        exe_name="Code.exe",
        exe_path="C:\\Apps\\Code.exe",
        class_name="Chrome_WidgetWin_1",
        title="VS Code",
        rect=PixelRect(-32000, -32000, -31840, -31972),
        extended_rect=PixelRect(-32000, -32000, -31840, -31972),
        monitor_index=0,
        show_state="minimized",
        normal_rect=screen_normal,
    )
    rules = capture_windows_to_rules([min_win], [mon_top_bar])
    assert abs(rules[0].rect.x - 0.5) < 0.01
    assert abs(rules[0].rect.w - 0.5) < 0.01
    assert abs(rules[0].rect.h - 1.0) < 0.01


def test_m6_mixed_dpi_drift_detection() -> None:
    expected = PixelRect(0, 0, 960, 1040)
    ok_actual = PixelRect(2, 0, 962, 1040)
    drifted_actual = PixelRect(0, 0, 640, 693)  # WM_DPICHANGED로 150%→100% 축소된 사례
    assert rects_differ_significantly(expected, ok_actual) is False
    assert rects_differ_significantly(expected, drifted_actual) is True


def test_disconnected_monitor_fallback_to_primary() -> None:
    monitors = _sample_three_monitors()
    assert topology_key(monitors) == "3모니터"

    single = [monitors[1]]
    single[0].index = 0
    assert topology_key(single) == "1모니터"

    target, used_fallback = resolve_target_monitor(single, monitor_index=2, monitor_device="\\\\.\\DISPLAY3")
    assert used_fallback is True
    assert target.is_primary is True


def test_slot_topology_fallback_picks_closest_saved_profile() -> None:
    slot = WorkspaceSlot(slot_id=1, name="편집 모드")
    r1 = [WindowRule(app_label="Premiere", exe_name="Premiere.exe", rect=NormRect(0, 0, 1, 1))]
    r3 = [
        WindowRule(app_label="Premiere", exe_name="Premiere.exe", monitor_index=0, rect=NormRect(0, 0, 0.5, 1)),
        WindowRule(app_label="Premiere", exe_name="Premiere.exe", monitor_index=1, rect=NormRect(0, 0, 1, 1)),
    ]
    slot.set_rules_for_topology("1모니터", r1)
    slot.set_rules_for_topology("3모니터", r3)

    assert len(slot.rules_for_topology("3모니터")) == 2
    assert len(slot.rules_for_topology("1모니터")) == 1
    assert len(slot.rules_for_topology("4모니터")) == 2
