"""멀티모니터 구성 키, 정규화 비율(0.0~1.0) <-> 픽셀 좌표 변환, DWM 투명 테두리 보정, 안전 클램프."""

from __future__ import annotations

from app.models import MonitorInfo, NormRect, PixelRect

# 화면 밖으로 사라지지 않도록 보장하는 최소 창 크기(px)
MIN_WINDOW_WIDTH_PX = 160
MIN_WINDOW_HEIGHT_PX = 100


def topology_key(monitors: list[MonitorInfo]) -> str:
    """현재 연결된 모니터 수 기반 프로필 키 반환 (예: '1모니터', '2모니터', '3모니터')."""
    count = max(1, len(monitors))
    return f"{count}모니터"


def monitor_signature(monitors: list[MonitorInfo]) -> tuple:
    """연결된 모니터 장치의 지문 (장치 이름·위치·크기). 같은 대수라도 장치가 바뀌면 달라진다."""
    return tuple(
        (m.device_name, m.is_primary, m.monitor_rect.left, m.monitor_rect.top, m.monitor_rect.right, m.monitor_rect.bottom)
        for m in monitors
    )


def primary_monitor(monitors: list[MonitorInfo]) -> MonitorInfo:
    """주 모니터 반환 (없으면 첫 번째 모니터)."""
    if not monitors:
        return MonitorInfo(
            index=0,
            device_name="\\\\.\\DISPLAY1",
            is_primary=True,
            work_rect=PixelRect(0, 0, 1920, 1040),
            monitor_rect=PixelRect(0, 0, 1920, 1080),
            dpi_x=96,
            dpi_y=96,
        )
    for mon in monitors:
        if mon.is_primary:
            return mon
    return monitors[0]


def resolve_target_monitor(
    monitors: list[MonitorInfo],
    monitor_index: int,
    monitor_device: str = "",
) -> tuple[MonitorInfo, bool]:
    """저장된 모니터 식별자/인덱스에 맞는 현재 모니터를 찾는다.

    Returns:
        (선택된 MonitorInfo, 폴백 여부)
        연결이 해제된 모니터라면 주 모니터로 안전하게 폴백하고 fallback=True를 반환한다.
    """
    if not monitors:
        return primary_monitor([]), True

    if monitor_device:
        for mon in monitors:
            if mon.device_name == monitor_device:
                return mon, False

    if 0 <= monitor_index < len(monitors):
        return monitors[monitor_index], False

    return primary_monitor(monitors), True


def find_monitor_for_rect(monitors: list[MonitorInfo], rect: PixelRect) -> MonitorInfo:
    """주어진 창 사각형과 교차 면적이 가장 큰 모니터를 반환한다."""
    if not monitors:
        return primary_monitor([])

    best_mon = primary_monitor(monitors)
    best_area = -1
    for mon in monitors:
        wr = mon.monitor_rect
        inter_w = max(0, min(rect.right, wr.right) - max(rect.left, wr.left))
        inter_h = max(0, min(rect.bottom, wr.bottom) - max(rect.top, wr.top))
        area = inter_w * inter_h
        if area > best_area:
            best_area = area
            best_mon = mon
    return best_mon


def find_monitor_for_point(monitors: list[MonitorInfo], x: int, y: int) -> MonitorInfo:
    """화면 좌표 (x, y)가 속한 모니터를 반환한다."""
    for mon in monitors:
        mr = mon.monitor_rect
        if mr.left <= x < mr.right and mr.top <= y < mr.bottom:
            return mon
    return primary_monitor(monitors)


def workspace_rect_to_screen_rect(
    rc_normal: PixelRect,
    monitors: list[MonitorInfo],
) -> PixelRect:
    """GetWindowPlacement.rcNormalPosition(작업 영역 좌표계)을 화면 픽셀 좌표계로 보정한다.

    Windows의 rcNormalPosition은 작업표시줄이 상단/좌측에 있을 때
    (rcWork.left - rcMonitor.left, rcWork.top - rcMonitor.top)만큼 이동된 작업 영역 좌표를 사용한다.
    """
    if not monitors:
        return rc_normal
    # 먼저 rc_normal이 속하는 모니터(없으면 주 모니터)의 작업 영역 오프셋을 적용
    mon = find_monitor_for_rect(monitors, rc_normal)
    dx = mon.work_rect.left - mon.monitor_rect.left
    dy = mon.work_rect.top - mon.monitor_rect.top
    if dx == 0 and dy == 0:
        return rc_normal
    return PixelRect(
        left=rc_normal.left + dx,
        top=rc_normal.top + dy,
        right=rc_normal.right + dx,
        bottom=rc_normal.bottom + dy,
    )


def pixel_to_norm(rect: PixelRect, work_rect: PixelRect) -> NormRect:
    """창의 시각적 픽셀 사각형(extended_rect)을 모니터 작업 영역(rcWork) 기준 정규화 비율(0~1)로 변환."""
    work_w = max(1, work_rect.width)
    work_h = max(1, work_rect.height)
    nx = (rect.left - work_rect.left) / work_w
    ny = (rect.top - work_rect.top) / work_h
    nw = rect.width / work_w
    nh = rect.height / work_h
    return NormRect(x=nx, y=ny, w=nw, h=nh).clamped()


def norm_to_pixel(norm: NormRect, work_rect: PixelRect) -> PixelRect:
    """정규화 비율(0~1)을 대상 모니터 작업 영역(rcWork) 내 픽셀 사각형으로 복원 + 안전 클램프."""
    c = norm.clamped()
    work_w = max(MIN_WINDOW_WIDTH_PX, work_rect.width)
    work_h = max(MIN_WINDOW_HEIGHT_PX, work_rect.height)

    # 왼쪽·오른쪽 가장자리를 각각 같은 식으로 반올림한다: 이웃한 칸의 맞닿는 선이 같은 픽셀이 되어
    # 3분할처럼 나누어떨어지지 않는 폭에서도 1px 빈틈이나 겹침이 생기지 않는다
    x0 = round(c.x * work_w)
    y0 = round(c.y * work_h)
    left = work_rect.left + x0
    top = work_rect.top + y0
    width = max(MIN_WINDOW_WIDTH_PX, round(round(c.x + c.w, 4) * work_w) - x0)
    height = max(MIN_WINDOW_HEIGHT_PX, round(round(c.y + c.h, 4) * work_h) - y0)

    return clamp_pixel_rect(
        PixelRect(left=left, top=top, right=left + width, bottom=top + height),
        work_rect,
    )


def clamp_pixel_rect(rect: PixelRect, work_rect: PixelRect) -> PixelRect:
    """창이 작업 영역 밖으로 벗어나거나 0 이하 크기가 되지 않도록 클램프한다."""
    max_w = max(MIN_WINDOW_WIDTH_PX, work_rect.width)
    max_h = max(MIN_WINDOW_HEIGHT_PX, work_rect.height)

    w = max(MIN_WINDOW_WIDTH_PX, min(rect.width, max_w))
    h = max(MIN_WINDOW_HEIGHT_PX, min(rect.height, max_h))

    left = max(work_rect.left, min(rect.left, work_rect.right - w))
    top = max(work_rect.top, min(rect.top, work_rect.bottom - h))
    return PixelRect(left=left, top=top, right=left + w, bottom=top + h)


def compute_dwm_border_margins(
    window_rect: PixelRect,
    extended_frame_rect: PixelRect,
) -> tuple[int, int, int, int]:
    """Win32 GetWindowRect와 DWMWA_EXTENDED_FRAME_BOUNDS 간의 투명 그림자 테두리 여백을 계산한다.

    Windows 10/11 일반 창은 좌·우·하단에 약 7px 투명 리사이즈 테두리를 가진다.
    """
    left_margin = max(0, extended_frame_rect.left - window_rect.left)
    top_margin = max(0, extended_frame_rect.top - window_rect.top)
    right_margin = max(0, window_rect.right - extended_frame_rect.right)
    bottom_margin = max(0, window_rect.bottom - extended_frame_rect.bottom)

    # 비정상적으로 큰 값(예: 최소화 좌표 -32000)은 무시하여 왜곡 방지
    if max(left_margin, top_margin, right_margin, bottom_margin) > 48:
        return (0, 0, 0, 0)
    return (left_margin, top_margin, right_margin, bottom_margin)


def compensate_dwm_rect(
    desired_visual_rect: PixelRect,
    current_window_rect: PixelRect,
    current_extended_rect: PixelRect,
) -> PixelRect:
    """목표 시각적 경계(desired_visual_rect)에 딱 맞게 SetWindowPos에 넘길 실제 창 좌표를 보정한다."""
    ml, mt, mr, mb = compute_dwm_border_margins(current_window_rect, current_extended_rect)
    return PixelRect(
        left=desired_visual_rect.left - ml,
        top=desired_visual_rect.top - mt,
        right=desired_visual_rect.right + mr,
        bottom=desired_visual_rect.bottom + mb,
    )


def rects_differ_significantly(
    expected: PixelRect,
    actual: PixelRect,
    tolerance: int = 6,
) -> bool:
    """혼합 DPI 이동(WM_DPICHANGED) 등으로 실제 창 좌표가 목표와 크게 달라졌는지 확인한다."""
    return (
        abs(expected.left - actual.left) > tolerance
        or abs(expected.top - actual.top) > tolerance
        or abs(expected.width - actual.width) > tolerance
        or abs(expected.height - actual.height) > tolerance
    )
