"""실제 Win32Backend의 _user32/_dwmapi 모킹 단위 테스트 (M19 SetWindowPos 실패, n3 복원 대기·여백 재측정, n8 자체 PID 조기 제외)."""

from __future__ import annotations

import os
from unittest.mock import MagicMock, patch

import pytest

from app import win32_api
from app.models import MonitorInfo, PixelRect
from app.win32_api import ERROR_ACCESS_DENIED, Win32Backend


pytestmark = pytest.mark.skipif(not win32_api.IS_WINDOWS, reason="Windows Win32Backend 전용 테스트")


def test_m19_real_win32_backend_setwindowpos_failure_returns_not_ok() -> None:
    """M19: 실제 Win32Backend.move_and_show_window에서 SetWindowPos가 0(실패)을 반환하면 ok=False를 돌려준다."""
    backend = Win32Backend()
    target = PixelRect(0, 0, 960, 1040)

    # 1) 일반 Win32 오류(1400: ERROR_INVALID_WINDOW_HANDLE)
    with patch.object(win32_api._user32, "IsWindow", return_value=1), \
         patch.object(win32_api._user32, "IsHungAppWindow", return_value=0), \
         patch.object(win32_api._user32, "IsIconic", return_value=0), \
         patch.object(win32_api._user32, "IsZoomed", return_value=0), \
         patch.object(backend, "get_window_rects", return_value=(PixelRect(0, 0, 800, 600), PixelRect(0, 0, 800, 600))), \
         patch.object(win32_api._user32, "SetWindowPos", return_value=0), \
         patch("ctypes.get_last_error", return_value=1400):
        res = backend.move_and_show_window(1234, target, show_state="normal", bring_to_front=False)

    assert res.ok is False
    assert res.access_denied is False
    assert res.error_code == 1400

    # 2) 관리자 권한 거부(ERROR_ACCESS_DENIED = 5)
    with patch.object(win32_api._user32, "IsWindow", return_value=1), \
         patch.object(win32_api._user32, "IsHungAppWindow", return_value=0), \
         patch.object(win32_api._user32, "IsIconic", return_value=0), \
         patch.object(win32_api._user32, "IsZoomed", return_value=0), \
         patch.object(backend, "get_window_rects", return_value=(PixelRect(0, 0, 800, 600), PixelRect(0, 0, 800, 600))), \
         patch.object(win32_api._user32, "SetWindowPos", return_value=0), \
         patch("ctypes.get_last_error", return_value=ERROR_ACCESS_DENIED):
        res_denied = backend.move_and_show_window(1234, target, show_state="normal", bring_to_front=False)

    assert res_denied.ok is False
    assert res_denied.access_denied is True
    assert res_denied.error_code == ERROR_ACCESS_DENIED


def test_n3_slow_maximized_minimized_restore_polls_until_normal_and_remeasures_dwm() -> None:
    """n3: 반응이 0.4초 걸리는 최대화→최소화 창을 상태 변화 폴링(최대 1.2초)으로 끝까지 복원하고,
    이동 후 DWM 여백 변화도 재측정해 보정한다."""
    backend = Win32Backend()
    clock = [0.0]

    def _fake_sleep(dt: float) -> None:
        clock[0] += dt

    # 0.0~0.40s: iconic(최소화), 0.40~0.80s: zoomed(최대화), 0.80s~: normal
    def _is_iconic(_h) -> int:
        return 1 if clock[0] < 0.40 else 0

    def _is_zoomed(_h) -> int:
        return 1 if 0.40 <= clock[0] < 0.80 else 0

    show_calls: list[int] = []
    with patch.object(win32_api._user32, "IsWindow", return_value=1), \
         patch.object(win32_api._user32, "IsHungAppWindow", return_value=0), \
         patch.object(win32_api._user32, "IsIconic", side_effect=_is_iconic), \
         patch.object(win32_api._user32, "IsZoomed", side_effect=_is_zoomed), \
         patch.object(win32_api._user32, "ShowWindowAsync", side_effect=lambda _h, cmd: show_calls.append(cmd) or 1), \
         patch("app.win32_api.time.monotonic", side_effect=lambda: clock[0]), \
         patch("app.win32_api.time.sleep", side_effect=_fake_sleep):
        res = backend.restore_window(555)

    assert res.ok is True
    assert len(show_calls) == 2
    assert clock[0] >= 0.80

    # 응답 없는 창(IsHungAppWindow)이 도중에 감지되면 즉시 중단
    clock[0] = 0.0
    with patch.object(win32_api._user32, "IsWindow", return_value=1), \
         patch.object(win32_api._user32, "IsHungAppWindow", side_effect=lambda _h: 1 if clock[0] >= 0.04 else 0), \
         patch.object(win32_api._user32, "IsIconic", return_value=1), \
         patch.object(win32_api._user32, "IsZoomed", return_value=0), \
         patch.object(win32_api._user32, "ShowWindowAsync", return_value=1), \
         patch("app.win32_api.time.monotonic", side_effect=lambda: clock[0]), \
         patch("app.win32_api.time.sleep", side_effect=_fake_sleep):
        res_hung = backend.restore_window(556)

    assert res_hung.ok is False
    assert res_hung.is_hung is True
    assert clock[0] < 0.20

    # 이동 전 최대화 잔여 여백(8,8,8,8)으로 top=-8 전달됐으나, 이동 후 일반 여백(7,0,7,7)으로 재측정되어 top=0 재적용
    swp_calls: list[tuple[int, int, int, int]] = []
    rects_seq = iter(
        [
            # pre-move: 최대화 잔여 여백 (8, 8, 8, 8)
            (PixelRect(-8, -8, 1928, 1048), PixelRect(0, 0, 1920, 1040)),
            # post-move: 일반 창 여백 (7, 0, 7, 7)로 정착 -> 실제 top이 -8로 잘린 상태
            (PixelRect(-8, -8, 968, 1048), PixelRect(-1, -8, 961, 1041)),
        ]
    )
    with patch.object(win32_api._user32, "IsWindow", return_value=1), \
         patch.object(win32_api._user32, "IsHungAppWindow", return_value=0), \
         patch.object(win32_api._user32, "IsIconic", return_value=0), \
         patch.object(win32_api._user32, "IsZoomed", return_value=0), \
         patch.object(backend, "get_window_rects", side_effect=lambda _h: next(rects_seq)), \
         patch.object(
             win32_api._user32,
             "SetWindowPos",
             side_effect=lambda _h, _after, x, y, w, h, _f: swp_calls.append((x, y, w, h)) or 1,
         ), \
         patch("app.win32_api.time.sleep", return_value=None):
        move_res = backend.move_and_show_window(
            557,
            PixelRect(-8, -8, 968, 1048),  # desired_visual=(0, 0, 960, 1040)에 (8,8,8,8) 보정된 값
            show_state="normal",
            bring_to_front=False,
        )

    assert move_res.ok is True
    assert len(swp_calls) == 2
    assert swp_calls[1] == (-7, 0, 974, 1047)  # top이 -8에서 0으로 정확 보정됨


def test_n8_inspect_window_skips_own_pid_before_reading_title() -> None:
    """n8: 자체 PID(os.getpid()) 창은 GetWindowTextLengthW/GetWindowTextW를 호출하기 전에 먼저 제외된다."""
    backend = Win32Backend()
    own_pid = os.getpid()
    monitors = [
        MonitorInfo(0, r"\\.\DISPLAY1", True, PixelRect(0, 0, 1920, 1040), PixelRect(0, 0, 1920, 1080))
    ]

    def _fill_own_pid(_hwnd, pid_ptr):
        pid_ptr._obj.value = own_pid
        return 1

    mock_text_len = MagicMock(return_value=10)
    mock_text_get = MagicMock(return_value=10)

    with patch.object(win32_api._user32, "IsWindow", return_value=1), \
         patch.object(win32_api._user32, "IsWindowVisible", return_value=1), \
         patch.object(win32_api._user32, "GetWindowThreadProcessId", side_effect=_fill_own_pid), \
         patch.object(win32_api._user32, "GetWindowTextLengthW", mock_text_len), \
         patch.object(win32_api._user32, "GetWindowTextW", mock_text_get):
        result = backend.inspect_window(7777, monitors)

    assert result is None
    mock_text_len.assert_not_called()
    mock_text_get.assert_not_called()


@pytest.mark.parametrize("iconic, zoomed", [(1, 0), (0, 1)])
def test_restore_of_admin_window_reports_denied_at_once(iconic: int, zoomed: int) -> None:
    """최소화·최대화된 관리자 권한 창은 제한 시간을 기다리지 않고 바로 권한 문제로 알린다."""
    backend = Win32Backend()
    sleep = MagicMock()
    clock = iter(range(1000))
    with patch.object(win32_api._user32, "IsWindow", return_value=1), \
         patch.object(win32_api._user32, "IsHungAppWindow", return_value=0), \
         patch.object(win32_api._user32, "IsIconic", return_value=iconic), \
         patch.object(win32_api._user32, "IsZoomed", return_value=zoomed), \
         patch.object(win32_api._user32, "ShowWindowAsync", return_value=0), \
         patch("ctypes.get_last_error", return_value=ERROR_ACCESS_DENIED), \
         patch("app.win32_api.time.monotonic", side_effect=lambda: next(clock)), \
         patch("app.win32_api.time.sleep", sleep):
        res = backend.restore_window(4321)

    assert res.ok is False
    assert res.access_denied is True
    sleep.assert_not_called()


@pytest.mark.parametrize("hung", [0, 1])
def test_bring_to_front_never_attaches_to_a_hung_foreground_window(hung: int) -> None:
    """맨 앞 창이 응답 없음이면 그 스레드에 입력을 묶지 않는다 (묶으면 전환이 함께 멈춘다)."""
    attach = MagicMock(return_value=1)
    with patch.object(win32_api._user32, "GetForegroundWindow", return_value=900), \
         patch.object(win32_api._user32, "GetWindowThreadProcessId", return_value=77), \
         patch.object(win32_api._kernel32, "GetCurrentThreadId", return_value=5), \
         patch.object(win32_api._user32, "IsHungAppWindow", return_value=hung), \
         patch.object(win32_api._user32, "AttachThreadInput", attach), \
         patch.object(win32_api._user32, "BringWindowToTop", return_value=1), \
         patch.object(win32_api._user32, "SetForegroundWindow", return_value=1):
        assert Win32Backend()._safe_bring_to_front(901) is True

    assert attach.called is not bool(hung)


@pytest.mark.parametrize("swapped, physical", [(0, 0x01), (1, 0x02)])
def test_drag_button_follows_swapped_mouse_buttons(swapped: int, physical: int) -> None:
    """마우스 단추를 왼손용으로 바꿨으면 실제로 창을 끄는 물리 단추(오른쪽)를 본다."""
    with patch.object(win32_api._user32, "GetSystemMetrics", return_value=swapped), \
         patch.object(win32_api._user32, "GetAsyncKeyState", side_effect=lambda vk: -32768 if vk == physical else 0):
        assert win32_api.is_key_down(win32_api.VK_LBUTTON) is True


@pytest.mark.parametrize("style, border", [(win32_api.WS_THICKFRAME, 7), (0, 0)])
def test_minimized_window_is_saved_without_its_invisible_border(style: int, border: int) -> None:
    """최소화한 창도 눈에 보이는 크기로 저장한다 (투명 테두리까지 세면 되돌릴 때마다 옆으로 7px 커진다)."""

    def _placement(_h, wp) -> int:
        rc = wp._obj.rcNormalPosition
        rc.left, rc.top, rc.right, rc.bottom = 101, 83, 552, 434
        return 1

    mon = MonitorInfo(0, "\\\\.\\DISPLAY1", True, PixelRect(0, 0, 1920, 1032), PixelRect(0, 0, 1920, 1080))
    with patch.object(win32_api._user32, "GetWindowPlacement", side_effect=_placement), \
         patch.object(win32_api._user32, "GetWindowLongW", return_value=style), \
         patch.object(win32_api._user32, "GetSystemMetricsForDpi", return_value=4):
        rect = Win32Backend()._get_normal_rect(4321, [mon])

    assert rect == PixelRect(101 + border, 83, 552 - border, 434 - border)
