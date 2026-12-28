"""마그네틱(자석) 스냅 감지기 및 신규 앱 창 1회 자동 배치 감시기."""

from __future__ import annotations

import threading
import time

from PySide6.QtCore import QObject, QTimer, Signal

from app.matcher import is_protected_window, match_auto_place_rule
from app.models import AppConfig, MonitorInfo, PixelRect, SnapZone
from app.monitor import (
    compensate_dwm_rect,
    find_monitor_for_point,
    norm_to_pixel,
    resolve_target_monitor,
)
from app.win32_api import (
    VK_ESCAPE,
    VK_LBUTTON,
    VK_SHIFT,
    WindowBackend,
    get_cursor_pos,
    get_foreground_hwnd,
    is_key_down,
)


def _is_resize_transition(start: PixelRect, cur: PixelRect, tol: int = 2) -> bool:
    """크기 변화가 실제 가장자리/모서리 리사이즈인지 판별한다.

    - 맞은편 변이 허용 오차(1~2px) 내에 고정된 채 크기가 변한 경우만 리사이즈로 본다.
    - 네 변이 함께 움직이거나 최대화/반쪽 붙임 창 복원, 배율이 다른 모니터 이동으로
      크기가 달라진 경우는 리사이즈가 아닌 이동으로 판정한다.
    """
    width_changed = abs(cur.width - start.width) > tol
    height_changed = abs(cur.height - start.height) > tol
    if not width_changed and not height_changed:
        return False

    left_fixed = abs(cur.left - start.left) <= tol
    right_fixed = abs(cur.right - start.right) <= tol
    top_fixed = abs(cur.top - start.top) <= tol
    bottom_fixed = abs(cur.bottom - start.bottom) <= tol

    horiz_anchored = left_fixed or right_fixed
    vert_anchored = top_fixed or bottom_fixed

    if width_changed and height_changed:
        # 모서리 리사이즈: 가로·세로 각각의 맞은편 변이 모두 고정
        return horiz_anchored and vert_anchored
    if width_changed:
        # 좌/우 변 리사이즈: 맞은편 가로 변 + 상/하 변이 모두 고정
        return horiz_anchored and top_fixed and bottom_fixed
    # 상/하 변 리사이즈: 맞은편 세로 변 + 좌/우 변이 모두 고정
    return vert_anchored and left_fixed and right_fixed


def hit_test_snap_zone(
    cursor_x: int,
    cursor_y: int,
    monitor: MonitorInfo,
    zones: list[SnapZone],
) -> int:
    """마우스 커서가 어느 자석 스냅 존 위에 있는지 인덱스를 반환한다. 없으면 -1."""
    for idx, zone in enumerate(zones):
        px = norm_to_pixel(zone.rect, monitor.work_rect)
        if px.left <= cursor_x < px.right and px.top <= cursor_y < px.bottom:
            return idx
    return -1


class MagneticSnapController(QObject):
    """Shift + 일반 창 드래그 감지 및 자석 스냅 실행 컨트롤러.

    - Shift를 누른 채 마우스 왼쪽 버튼으로 일반 창을 드래그할 때만 오버레이 활성화
    - 자체 앱 창(own_pid)·시스템 셸 창·크기 조절(리사이즈) 드래그는 제외하며 부적격 창은 버튼을 뗄 때까지 캐시
    - Esc 키를 누르면 드래그 취소(마우스를 놓아도 스냅하지 않음)
    - 스냅 이동은 응답 없는 창 검사 및 백그라운드 실행으로 UI 스레드를 막지 않음
    """

    overlay_update = Signal(object, object, int)  # (MonitorInfo, SnapTemplate, active_zone_idx)
    overlay_hide = Signal()
    snapped_toast = Signal(str, bool)  # (message, is_warning)

    def __init__(
        self,
        backend: WindowBackend,
        config_getter,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._backend = backend
        self._get_config = config_getter
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._tick)

        self._dragging_hwnd: int = 0
        self._rejected_hwnd: int = 0
        self._drag_cancelled: bool = False
        self._drag_start_rect: PixelRect | None = None
        self._drag_from_maximized = False
        self._overlay_visible = False
        self._last_monitor: MonitorInfo | None = None
        self._last_zone_idx: int = -1
        self._cached_monitors: list[MonitorInfo] = []

    def start(self) -> None:
        if not self._timer.isActive():
            self._timer.start()

    def stop(self) -> None:
        self._timer.stop()
        self._reset_drag_state(clear_rejected=True)

    def _reset_drag_state(self, clear_rejected: bool = False) -> None:
        self._dragging_hwnd = 0
        self._drag_start_rect = None
        self._last_monitor = None
        self._last_zone_idx = -1
        if clear_rejected:
            self._rejected_hwnd = 0
            self._drag_cancelled = False
        if self._overlay_visible:
            self._overlay_visible = False
            self.overlay_hide.emit()

    def _execute_snap(self, hwnd: int, mon: MonitorInfo, zone: SnapZone) -> None:
        """스냅 이동을 백그라운드에서 수행해 응답 없는 창에도 UI가 멈추지 않게 한다."""

        def _worker() -> None:
            try:
                if hasattr(self._backend, "is_window_hung") and self._backend.is_window_hung(hwnd):
                    self.snapped_toast.emit("응답 없는 창이라 자석 스냅을 건너뛰었습니다.", True)
                    return
                if hasattr(self._backend, "restore_window"):
                    self._backend.restore_window(hwnd)
                desired = norm_to_pixel(zone.rect, mon.work_rect)
                rects = self._backend.get_window_rects(hwnd)
                if rects is not None:
                    compensated = compensate_dwm_rect(desired, rects[0], rects[1])
                else:
                    compensated = desired
                res = self._backend.move_and_show_window(
                    hwnd=hwnd,
                    target_rect=compensated,
                    show_state="normal",
                    bring_to_front=True,
                )
                if res.ok:
                    self.snapped_toast.emit(f"'{zone.label}' 영역에 자석 스냅 완료", False)
                else:
                    self.snapped_toast.emit(
                        res.message or f"'{zone.label}' 영역으로 스냅하지 못했습니다.",
                        True,
                    )
            except Exception as exc:
                self.snapped_toast.emit(f"자석 스냅 중 오류가 발생했습니다: {exc}", True)

        threading.Thread(target=_worker, name="ssak-snap-move", daemon=True).start()

    def _tick(self) -> None:
        cfg: AppConfig = self._get_config()
        if not cfg.snap_enabled:
            if self._overlay_visible or self._dragging_hwnd or self._rejected_hwnd:
                self._reset_drag_state(clear_rejected=True)
            return

        lbutton_down = is_key_down(VK_LBUTTON)
        shift_down = is_key_down(VK_SHIFT)
        esc_down = is_key_down(VK_ESCAPE)

        if not lbutton_down:
            if self._overlay_visible and not self._drag_cancelled:
                hwnd = self._dragging_hwnd
                mon = self._last_monitor
                zone_idx = self._last_zone_idx
                tpl = cfg.active_snap_template()
                self._reset_drag_state(clear_rejected=True)

                if hwnd and mon is not None and 0 <= zone_idx < len(tpl.zones):
                    self._execute_snap(hwnd, mon, tpl.zones[zone_idx])
                return

            if self._overlay_visible or self._dragging_hwnd or self._rejected_hwnd or self._drag_cancelled:
                self._reset_drag_state(clear_rejected=True)
            return

        # 마우스 버튼을 누른 상태에서 Esc를 누르면 이번 드래그를 취소
        if esc_down:
            self._drag_cancelled = True
            self._reset_drag_state(clear_rejected=False)
            return

        if self._drag_cancelled or not shift_down:
            if self._overlay_visible or self._dragging_hwnd:
                self._reset_drag_state(clear_rejected=False)
            return

        fg = get_foreground_hwnd()
        if not fg:
            return
        if fg == self._rejected_hwnd:
            return

        if self._dragging_hwnd == 0:
            monitors = self._backend.enumerate_monitors()
            self._cached_monitors = monitors
            live = self._backend.enumerate_windows(include_tool_windows=False)
            own_pid = self._backend.get_own_pid()
            target = next((w for w in live if w.hwnd == fg), None)
            if target is None or is_protected_window(target, own_pid):
                self._rejected_hwnd = fg
                return
            self._dragging_hwnd = fg
            self._drag_start_rect = target.rect
            self._drag_from_maximized = target.show_state == "maximized"
            return

        rects = self._backend.get_window_rects(self._dragging_hwnd)
        if rects is None:
            self._reset_drag_state(clear_rejected=False)
            return
        cur_rect, _ = rects

        if self._drag_start_rect is not None:
            prev_rect = self._drag_start_rect
            width_diff = abs(cur_rect.width - prev_rect.width)
            height_diff = abs(cur_rect.height - prev_rect.height)
            if width_diff > 2 or height_diff > 2:
                # 맞은편 변이 고정된 실제 리사이즈만 거부; 최대화/반쪽 붙임 복원·DPI 이동은 이동으로 허용
                # 최대화한 창은 가장자리를 끌 수 없다. 왼쪽 위 모서리를 지킨 채 작아졌어도 끌어서 풀린 것이다
                if not self._drag_from_maximized and _is_resize_transition(prev_rect, cur_rect):
                    self._rejected_hwnd = self._dragging_hwnd
                    self._reset_drag_state(clear_rejected=False)
                    return
                self._drag_start_rect = cur_rect
                self._drag_from_maximized = False
                edge_shift = max(
                    abs(cur_rect.left - prev_rect.left),
                    abs(cur_rect.top - prev_rect.top),
                    abs(cur_rect.right - prev_rect.right),
                    abs(cur_rect.bottom - prev_rect.bottom),
                )
                if not self._overlay_visible and edge_shift < 8:
                    return
            elif not self._overlay_visible:
                moved_dx = abs(cur_rect.left - prev_rect.left)
                moved_dy = abs(cur_rect.top - prev_rect.top)
                if moved_dx < 8 and moved_dy < 8:
                    return

        cx, cy = get_cursor_pos()
        monitors = self._cached_monitors or self._backend.enumerate_monitors()
        mon = find_monitor_for_point(monitors, cx, cy)
        tpl = cfg.active_snap_template()
        zone_idx = hit_test_snap_zone(cx, cy, mon, tpl.zones)

        if (
            not self._overlay_visible
            or self._last_monitor is None
            or self._last_monitor.index != mon.index
            or self._last_zone_idx != zone_idx
        ):
            self._overlay_visible = True
            self._last_monitor = mon
            self._last_zone_idx = zone_idx
            self.overlay_update.emit(mon, tpl, zone_idx)


class AutoPlaceWatcher(QObject):
    """특정 앱이 새로 실행될 때 1회만 자동 배치하는 백그라운드 감시기.

    - 규칙이 없으면 창을 훑지 않는다. 규칙이 생기는 순간 열려 있던 창을 기록해 기존 창이 끌려가지 않음
    - 창이 실제로 닫힌 경우(IsWindow == False)에만 기록을 지워 트레이 숨김/가상 데스크톱 복귀 재이동 방지
    - 작업공간 전환 중에는 일시 정지해 배치가 서로 덮어쓰지 않도록 보호
    - 실제 폴링과 이동은 백그라운드 워커 스레드에서 수행해 UI 프리징 차단
    """

    auto_placed_toast = Signal(str)

    def __init__(
        self,
        backend: WindowBackend,
        config_getter,
        parent: QObject | None = None,
        stability_sec: float = 0.0,
        monotonic_fn=None,
    ) -> None:
        super().__init__(parent)
        self._backend = backend
        self._get_config = config_getter
        self._stability_sec = max(0.0, float(stability_sec))
        self._monotonic = monotonic_fn or time.monotonic
        self._seen_hwnds: set[int] = set()
        self._pending_stable: dict[int, dict[str, object]] = {}
        self._placed_apps: dict[str, set[int]] = {}  # 규칙 → 자리를 잡아 준 뒤로 그 앱이 띄운 창 (모두 닫히면 다시 놓는다)
        self._initialized = False
        self._paused = False
        self._round = 0  # 자동 배치를 끌 때마다 바뀐다. 그 전에 시작한 일은 이 값을 보고 멈춘다
        self._lock = threading.Lock()
        self._poll_busy = False
        self._stop_event = threading.Event()
        self._worker_thread: threading.Thread | None = None

        self._timer = QTimer(self)
        self._timer.setInterval(750)
        self._timer.timeout.connect(self._schedule_poll)

    def set_paused(self, paused: bool) -> None:
        with self._lock:
            self._paused = paused

    def mark_seen(self, hwnds: set[int] | list[int]) -> None:
        with self._lock:
            ints = {int(h) for h in hwnds if h}
            self._seen_hwnds.update(ints)
            for hwnd in ints:
                self._pending_stable.pop(hwnd, None)

    def _has_rules(self) -> bool:
        cfg: AppConfig = self._get_config()
        return cfg.auto_place_enabled and any(r.enabled for r in cfg.auto_place_rules)

    def start(self) -> None:
        self._stop_event.clear()
        self.sync_rules()

    def sync_rules(self) -> None:
        """설정이 바뀔 때마다 부른다. 쓸 규칙이 있을 때만 750ms 감시를 돌린다."""
        if self._stop_event.is_set() or not self._has_rules():
            self._timer.stop()
            self._forget_seen()
        elif not self._timer.isActive():
            self._seed_existing()
            self._timer.start()

    def _forget_seen(self) -> None:
        with self._lock:
            self._seen_hwnds.clear()
            self._placed_apps.clear()
            self._pending_stable.clear()
            self._initialized = False
            self._round += 1

    def _rule_to_place(self, win: LiveWindow, own_pid: int, round_no: int) -> AutoPlaceRule | None:
        """옮기기 직전에 지금 설정을 다시 읽는다. 그 사이 끄거나 규칙을 지웠으면 None."""
        with self._lock:
            if self._stop_event.is_set() or self._paused or self._round != round_no:
                return None
        if not self._has_rules():
            return None
        return match_auto_place_rule(win, self._get_config().auto_place_rules, own_pid)

    @staticmethod
    def _rule_key(rule: AutoPlaceRule) -> str:
        return f"{rule.rule_id}|{rule.exe_name.lower()}|{rule.title_contains.lower()}"

    def _already_placed(self, rule: AutoPlaceRule, hwnd: int) -> bool:
        """이 앱을 켠 뒤 이미 한 번 놓았는가. 그렇다면 새 창도 같은 실행의 창으로 기억하고 그대로 둔다.

        로그인 창처럼 놓은 뒤 닫지 않고 숨기기만 한 창은 세지 않는다. 세면 뒤이어 뜬 본 창을 영영 놓지 못한다.
        """
        is_alive_fn = getattr(self._backend, "is_window_shown", None) or getattr(self._backend, "is_window_alive", None)
        key = self._rule_key(rule)
        with self._lock:
            opened = self._placed_apps.get(key, set())
            if callable(is_alive_fn):
                opened = {h for h in opened if is_alive_fn(h)}
            if not opened:
                self._placed_apps.pop(key, None)
                return False
            self._placed_apps[key] = opened | {hwnd}
            return True

    def stop(self) -> None:
        self._stop_event.set()
        self._timer.stop()
        t = self._worker_thread
        if t is not None and t.is_alive():
            t.join(timeout=2.0)

    def _seed_existing(self) -> None:
        """시작 시 이미 열려 있는 창들은 자동 배치 대상에서 제외한다."""
        try:
            current = self._backend.enumerate_windows(include_tool_windows=False)
            with self._lock:
                self._seen_hwnds.update(w.hwnd for w in current)
                self._initialized = True
        except Exception:
            with self._lock:
                self._initialized = True

    def _schedule_poll(self) -> None:
        if self._stop_event.is_set() or self._poll_busy:
            return
        self._poll_busy = True

        def _bg() -> None:
            try:
                if not self._stop_event.is_set():
                    self.poll_once()
            except Exception:
                pass
            finally:
                self._poll_busy = False

        t = threading.Thread(target=_bg, name="ssak-auto-place", daemon=True)
        self._worker_thread = t
        t.start()

    def poll_once(self) -> int:
        """단일 폴링 사이클 수행 (단위 테스트에서도 직접 동기 호출 가능). 배치된 창 수 반환."""
        with self._lock:
            if self._paused:
                return 0
            initialized = self._initialized
            round_no = self._round

        if not self._has_rules():
            self._forget_seen()
            return 0
        if not initialized:
            self._seed_existing()
            return 0

        windows = self._backend.enumerate_windows(include_tool_windows=False)
        cfg: AppConfig = self._get_config()
        own_pid = self._backend.get_own_pid()

        with self._lock:
            if self._round != round_no:
                return 0
            # 창이 실제로 파괴된 경우(IsWindow == False)에만 seen에서 제거 (트레이 숨김/가상 데스크톱 보호)
            is_alive_fn = getattr(self._backend, "is_window_alive", None)
            if callable(is_alive_fn):
                dead = {h for h in self._seen_hwnds if not is_alive_fn(h)}
                self._seen_hwnds.difference_update(dead)
                for hwnd in dead:
                    self._pending_stable.pop(hwnd, None)

            new_windows = [w for w in windows if w.hwnd not in self._seen_hwnds]
            for w in windows:
                self._seen_hwnds.add(w.hwnd)

        candidate_windows = list(new_windows)
        if self._stability_sec > 0:
            candidate_windows = []
            now = float(self._monotonic())
            by_hwnd = {w.hwnd: w for w in windows}
            with self._lock:
                if self._round != round_no:
                    return 0
                for win in new_windows:
                    if match_auto_place_rule(win, cfg.auto_place_rules, own_pid) is None:
                        continue
                    self._pending_stable[win.hwnd] = {
                        "title": win.title.strip(),
                        "rect": (win.rect.left, win.rect.top, win.rect.right, win.rect.bottom),
                        "ready_since": now if win.title.strip() else None,
                    }

                for hwnd, state in list(self._pending_stable.items()):
                    win = by_hwnd.get(hwnd)
                    if win is None:
                        if callable(is_alive_fn) and not is_alive_fn(hwnd):
                            self._pending_stable.pop(hwnd, None)
                        continue
                    title = win.title.strip()
                    rect_key = (win.rect.left, win.rect.top, win.rect.right, win.rect.bottom)
                    if not title:
                        state.update({"title": title, "rect": rect_key, "ready_since": None})
                        continue
                    if state.get("title") != title or state.get("rect") != rect_key:
                        state.update({"title": title, "rect": rect_key, "ready_since": now})
                    elif state.get("ready_since") is None:
                        state["ready_since"] = now
                    ready_since = state.get("ready_since")
                    if ready_since is not None and now - float(ready_since) >= self._stability_sec:
                        candidate_windows.append(win)

        monitors: list[MonitorInfo] | None = None
        placed = 0

        for win in candidate_windows:
            with self._lock:
                if self._stop_event.is_set() or self._paused or self._round != round_no:
                    break
            rule = self._rule_to_place(win, own_pid, round_no)
            if rule is None:
                with self._lock:
                    self._pending_stable.pop(win.hwnd, None)
                continue
            if hasattr(self._backend, "is_window_hung") and self._backend.is_window_hung(win.hwnd):
                continue
            with self._lock:
                self._pending_stable.pop(win.hwnd, None)
            if self._already_placed(rule, win.hwnd):
                continue
            if monitors is None:
                monitors = self._backend.enumerate_monitors()
            mon, _ = resolve_target_monitor(monitors, rule.monitor_index)
            if self._rule_to_place(win, own_pid, round_no) is not rule:
                continue
            if rule.show_state == "normal" and hasattr(self._backend, "restore_window"):
                self._backend.restore_window(win.hwnd)
            rects = self._backend.get_window_rects(win.hwnd)
            cur_win, cur_ext = rects if rects is not None else (win.rect, win.extended_rect)
            desired = norm_to_pixel(rule.rect, mon.work_rect)
            compensated = compensate_dwm_rect(desired, cur_win, cur_ext)
            if self._rule_to_place(win, own_pid, round_no) is not rule:
                continue
            res = self._backend.move_and_show_window(
                hwnd=win.hwnd,
                target_rect=compensated,
                show_state=rule.show_state,
                bring_to_front=False,
            )
            if res.ok:
                placed += 1
                with self._lock:
                    if self._round == round_no:
                        self._placed_apps[self._rule_key(rule)] = {win.hwnd}
                self.auto_placed_toast.emit(f"'{rule.app_label}' 자동 배치 완료")
        return placed
