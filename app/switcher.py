"""작업공간 캡처 및 비동기 전환 엔진 (z-order 복원, 최대화→최소화 이중 복원, DWM 보정, 스플래시 필터, 안전한 실행 격리)."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QThread, Signal

from app.matcher import (
    assign_order_indices,
    find_windows_to_minimize,
    title_key,
    is_protected_window,
    match_rules,
    match_rules_to_windows,
)
from app.models import (
    LAUNCH_POLICY_AUTO_LAUNCH,
    AppConfig,
    LiveWindow,
    MonitorInfo,
    WindowRule,
    WorkspaceSlot,
)
from app.monitor import (
    compensate_dwm_rect,
    find_monitor_for_rect,
    norm_to_pixel,
    pixel_to_norm,
    resolve_target_monitor,
    topology_key,
)
from app.storage import is_existing_file, validate_aumid, validate_executable_path
from app.win32_api import (
    WindowBackend,
    WindowOpResult,
    get_dll_directory,
    is_process_elevated,
    set_dll_directory,
)


@dataclass
class SwitchIssue:
    """전환 중 발생한 개별 실패·경고 항목 (실패창에 원인·해결법·상세 표시용)."""

    app_label: str
    reason_title: str
    cause: str
    action_hint: str
    technical_detail: str = ""
    recoverable: bool = True
    toast_only: bool = False


@dataclass
class SwitchReport:
    """작업공간 전환 완료 리포트."""

    slot_id: int
    slot_name: str
    topology: str
    moved_count: int = 0
    launched_count: int = 0
    skipped_closed_count: int = 0
    minimized_others_count: int = 0
    monitor_fallback_count: int = 0
    skipped_ambiguous_count: int = 0
    launchable_labels: list[str] = field(default_factory=list)  # 꺼져 있어 건너뛰었지만 물어보고 켤 수 있는 앱
    skipped_labels: list[str] = field(default_factory=list)  # 어느 창인지 몰라 건너뛴 앱
    cancelled: bool = False
    issues: list[SwitchIssue] = field(default_factory=list)

    @property
    def has_issues(self) -> bool:
        return len(self.issues) > 0

    def summary_text(self) -> str:
        name = self.slot_name or f"작업공간 {self.slot_id}"
        if self.cancelled:
            return f"'{name}' 전환을 취소했습니다. (적용된 창 {self.moved_count}개)"
        parts: list[str] = [f"창 {self.moved_count}개 배치"]
        if self.launched_count:
            parts.append(f"자동 실행 {self.launched_count}개")
        if self.skipped_closed_count:
            parts.append(f"꺼진 앱 {self.skipped_closed_count}개 건너뜀")
        if self.minimized_others_count:
            parts.append(f"다른 창 {self.minimized_others_count}개 최소화")
        if self.monitor_fallback_count:
            parts.append(f"모니터 변경 폴백 {self.monitor_fallback_count}개")
        if self.skipped_ambiguous_count:
            parts.append(f"어느 창인지 몰라 {self.skipped_ambiguous_count}개 건너뜀")
        failed = len(self.issues) - self.skipped_ambiguous_count
        if failed > 0:
            parts.append(f"실패 {failed}개")
        status = "전환 실패" if (self.moved_count == 0 and self.issues) else "전환 완료"
        return f"'{name}' {status} · " + " / ".join(parts)


def capture_windows_to_rules(
    selected_windows: list[LiveWindow],
    monitors: list[MonitorInfo],
    all_windows: list[LiveWindow] | None = None,
) -> list[WindowRule]:
    """선택된 LiveWindow 리스트를 정규화 비율 기반 WindowRule 리스트로 변환한다.

    - all_windows가 주어지면 전체 열린 창 기준으로 order_index를 매겨,
      같은 앱의 2·3번 창만 골라 저장해도 순번이 뒤바뀌지 않도록 한다.
    - 다시 켠 뒤에도 같은 문서를 찾도록 제목(title_hint)과 같은 앱의 창 수를 늘 저장하고,
      세션 중에는 session_hwnd + session_pid로 최우선 매칭한다.
    - 최소화된 창은 capture_rect(rcNormalPosition 복원 좌표)로 저장한다.
    """
    basis = list(all_windows) if all_windows is not None else list(selected_windows)
    assign_order_indices(basis)

    app_counts: dict[str, int] = {}
    for w in basis:
        key = (w.aumid or w.exe_name).lower()
        app_counts[key] = app_counts.get(key, 0) + 1

    rules: list[WindowRule] = []
    for win in selected_windows:
        ref_rect = win.capture_rect
        mon = (
            find_monitor_for_rect(monitors, ref_rect)
            if monitors
            else resolve_target_monitor(monitors, win.monitor_index)[0]
        )
        norm = pixel_to_norm(ref_rect, mon.work_rect)
        key = (win.aumid or win.exe_name).lower()
        rules.append(
            WindowRule(
                app_label=win.display_app_name,
                exe_name=win.exe_name,
                exe_path=win.exe_path,
                aumid=win.aumid,
                class_name=win.class_name,
                title_contains="",
                title_hint=win.title,
                same_app_count=app_counts.get(key, 1),
                order_index=win.order_index,
                monitor_index=mon.index,
                monitor_device=mon.device_name,
                rect=norm,
                show_state="maximized" if win.show_state == "maximized" else "normal",
                launch_policy="inherit",
                include_tool_window=win.is_tool_window,
                enabled=True,
                session_hwnd=win.hwnd,
                session_pid=win.pid,
            )
        )
    return rules


def keep_app_settings(old_rules: list[WindowRule], new_rules: list[WindowRule]) -> list[WindowRule]:
    """덮어쓸 때 같은 앱의 자동 실행·제목 구분·창 지정 설정을 새 배치로 이어받는다 (자리는 새 배치 그대로).

    제목이 같은 칸끼리 먼저 잇고, 적어 둔 글은 새 창 제목에도 들어 있을 때만 잇는다. 맞지 않는 글을 이으면 그 창을 못 찾는다.
    """
    left = list(old_rules)

    def _take(new: WindowRule, fits: Callable[[WindowRule], bool]) -> WindowRule | None:
        for i, old in enumerate(left):
            if _is_same_app(old, new) and fits(old):
                return left.pop(i)
        return None

    def _same_title(old: WindowRule, new: WindowRule) -> bool:
        key = title_key(new.title_hint, new.exe_name)
        return bool(key) and title_key(old.title_hint, new.exe_name) == key

    def _has_text(old: WindowRule, new: WindowRule) -> bool:
        text = old.title_contains.strip().lower()
        return bool(text) and text in new.title_hint.lower()

    pairs: dict[int, WindowRule] = {}
    for fits in (_same_title, _has_text):
        for i, new in enumerate(new_rules):
            if i not in pairs:
                old = _take(new, lambda o, n=new, f=fits: f(o, n))
                if old is not None:
                    pairs[i] = old

    for i, new in enumerate(new_rules):
        old = pairs.get(i)
        if old is not None:
            new.launch_policy = old.launch_policy
            new.pinned = old.pinned and _same_title(old, new)
            if _has_text(old, new):
                new.title_contains = old.title_contains
            continue
        # 어느 칸이었는지 모르면 그 앱의 칸들이 모두 같은 값일 때만 잇는다
        policies = {o.launch_policy for o in old_rules if _is_same_app(o, new)}
        if len(policies) == 1:
            new.launch_policy = policies.pop()
    return new_rules


def build_clean_launch_env(
    base_env: dict[str, str] | None = None,
    meipass: str | None = None,
) -> dict[str, str]:
    """자식 프로세스로 PyInstaller/PySide6 Qt 환경 변수가 새어 나가지 않도록 정리한 env 반환."""
    env = dict(os.environ if base_env is None else base_env)
    for var in ("QT_PLUGIN_PATH", "QML2_IMPORT_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH"):
        env.pop(var, None)

    bundle_dir = meipass if meipass is not None else getattr(sys, "_MEIPASS", None)
    if bundle_dir:
        norm_bundle = os.path.normcase(os.path.normpath(str(bundle_dir)))
        for path_key in ("PATH", "Path"):
            if path_key in env:
                entries = env[path_key].split(os.pathsep)
                filtered = [
                    p
                    for p in entries
                    if p and not os.path.normcase(os.path.normpath(p)).startswith(norm_bundle)
                ]
                env[path_key] = os.pathsep.join(filtered)
    return env


def _is_windowsapps_path(exe_path: str) -> bool:
    return "\\windowsapps\\" in exe_path.replace("/", "\\").lower()


def safe_launch_executable(
    exe_path: str = "",
    *,
    aumid: str = "",
    popen_factory: Callable[..., object] | None = None,
    is_elevated_fn: Callable[[], bool] | None = None,
) -> tuple[bool, str]:
    """실행 파일 경로 또는 검증된 AUMID를 shell=False 및 격리된 환경으로 안전하게 실행한다."""
    check_elevated = is_elevated_fn or is_process_elevated
    if check_elevated():
        return (
            False,
            "관리자 권한으로 실행 중일 때는 보안을 위해 다른 프로그램 자동 실행을 차단합니다.",
        )

    cmd: list[str]
    cleaned_aumid = (aumid or "").strip()
    cleaned_exe = (exe_path or "").strip()

    use_aumid = False
    if cleaned_aumid and validate_aumid(cleaned_aumid):
        if not cleaned_exe or _is_windowsapps_path(cleaned_exe) or not is_existing_file(Path(cleaned_exe)):
            use_aumid = True

    if use_aumid:
        explorer = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "explorer.exe")
        cmd = [explorer, f"shell:AppsFolder\\{cleaned_aumid}"]
        launch_cwd = str(Path.home())
    else:
        ok, err = validate_executable_path(cleaned_exe)
        if not ok:
            return False, err
        cmd = [cleaned_exe]
        launch_cwd = str(Path(cleaned_exe).parent)

    env = build_clean_launch_env()
    factory = popen_factory or subprocess.Popen
    prev_dll_dir = get_dll_directory()
    try:
        set_dll_directory(None)
        factory(cmd, shell=False, env=env, cwd=launch_cwd)
        return True, ""
    except (OSError, ValueError) as exc:
        return False, f"프로세스 시작 실패: {exc}"
    finally:
        if prev_dll_dir:
            set_dll_directory(prev_dll_dir)


def _is_same_app(a: WindowRule, b: WindowRule) -> bool:
    """두 규칙이 같은 프로그램을 가리키는지. 저장할 때 AUMID가 빠졌거나 경로 표기가 달라도 알아본다."""
    if a.aumid and b.aumid:
        return a.aumid.strip().lower() == b.aumid.strip().lower()

    def _exe(rule: WindowRule) -> str:
        return (rule.exe_name.strip() or Path(rule.exe_path.strip().replace("\\", "/")).name).lower()

    return bool(_exe(a)) and _exe(a) == _exe(b)


@dataclass
class _RecentLaunch:
    rule: WindowRule
    at: float
    process: object = None

    def still_starting(self, now: float) -> bool:
        if not 0 <= now - self.at < RELAUNCH_GUARD_SEC:
            return False
        poll = getattr(self.process, "poll", None)
        code = poll() if callable(poll) else None
        return code in (None, 0)  # 오류로 바로 꺼진 앱은 다시 켤 수 있다


# 켜 둔 앱이 아직 창을 띄우지 못했을 때 같은 앱을 또 켜지 않는 시간
RELAUNCH_GUARD_SEC = 60.0


class WorkspaceSwitcher:
    """실제 작업공간 전환 로직 (UI와 분리되어 단위 테스트 가능)."""

    def __init__(
        self,
        backend: WindowBackend,
        popen_factory: Callable[..., object] | None = None,
        sleep_fn: Callable[[float], None] | None = None,
        monotonic_fn: Callable[[], float] | None = None,
        is_elevated_fn: Callable[[], bool] | None = None,
        launch_stability_sec: float = 0.25,
    ) -> None:
        self._backend = backend
        self._popen_factory = popen_factory
        self._sleep = sleep_fn or time.sleep
        self._monotonic = monotonic_fn or time.monotonic
        self._is_elevated_fn = is_elevated_fn
        self._launch_stability_sec = max(0.0, float(launch_stability_sec))
        self._recent_launches: list[_RecentLaunch] = []

    def _launch_once(self, rule: WindowRule) -> tuple[bool, str]:
        """방금 켠 앱이 아직 뜨는 중이면 다시 켜지 않고, 아니면 한 번 켠다."""
        now = self._monotonic()
        self._recent_launches = [r for r in self._recent_launches if r.still_starting(now)]
        if any(_is_same_app(r.rule, rule) for r in self._recent_launches):
            return True, ""
        started: list[object] = []

        def _factory(*args, **kwargs):
            started.append((self._popen_factory or subprocess.Popen)(*args, **kwargs))
            return started[-1]

        ok, err = safe_launch_executable(
            rule.exe_path,
            aumid=rule.aumid,
            popen_factory=_factory,
            is_elevated_fn=self._is_elevated_fn,
        )
        if ok:
            self._recent_launches.append(_RecentLaunch(rule, now, started[-1] if started else None))
        return ok, err

    def _forget_launch(self, rule: WindowRule) -> None:
        """창이 떴으므로 다음에는 다시 켤 수 있다."""
        self._recent_launches = [r for r in self._recent_launches if not _is_same_app(r.rule, rule)]

    @staticmethod
    def _report_ambiguous(
        report: SwitchReport, ambiguous: list[tuple[WindowRule, list[LiveWindow]]]
    ) -> None:
        for rule, windows in ambiguous:
            report.skipped_ambiguous_count += 1
            report.skipped_labels.append(rule.app_label)
            report.issues.append(
                SwitchIssue(
                    app_label=rule.app_label,
                    reason_title=(
                        f"{rule.app_label} 창 {len(windows)}개 중 저장한 창을 알 수 없어 건너뛰었습니다"
                        if windows
                        else f"{rule.app_label}: 저장한 창을 다른 칸에 지정해 건너뛰었습니다"
                    ),
                    cause=f"저장할 때 제목은 '{rule.title_hint}'였습니다." if rule.title_hint else "저장한 제목이 없습니다.",
                    action_hint="설정의 앱별 배치에서 그 앱의 더 보기를 눌러 놓을 창을 골라 주세요.",
                    technical_detail="; ".join(w.title for w in windows)[:400],
                    toast_only=True,
                )
            )

    def apply_rule_to_window(
        self,
        rule: WindowRule,
        win: LiveWindow,
        monitors: list[MonitorInfo],
        *,
        bring_to_front: bool = True,
        raise_zorder: bool = True,
    ) -> tuple[WindowOpResult, bool]:
        """단일 규칙을 특정 LiveWindow에 적용한다.

        1. 응답 없는 창(IsHungAppWindow) 사전 건너뛰기
        2. normal 배치 전 restore_window로 최소화/최대화 해제 (최대화 여백 오측정 방지)
        3. 복원 후 DWM 테두리 여백 측정 및 보정 이동
        """
        target_mon, used_fallback = resolve_target_monitor(
            monitors,
            rule.monitor_index,
            rule.monitor_device,
        )
        desired_visual = norm_to_pixel(rule.rect, target_mon.work_rect)

        if hasattr(self._backend, "is_window_hung") and self._backend.is_window_hung(win.hwnd):
            return (
                WindowOpResult(
                    ok=False,
                    is_hung=True,
                    message="대상 프로그램이 현재 응답하지 않아 이동을 건너뛰었습니다.",
                ),
                used_fallback,
            )

        if rule.show_state == "normal" and hasattr(self._backend, "restore_window"):
            restored = self._backend.restore_window(win.hwnd)
            if not restored.ok:
                return restored, used_fallback

        rects = self._backend.get_window_rects(win.hwnd)
        if rects is not None:
            cur_win_rect, cur_ext_rect = rects
        else:
            cur_win_rect, cur_ext_rect = win.rect, win.extended_rect

        compensated = compensate_dwm_rect(desired_visual, cur_win_rect, cur_ext_rect)
        result = self._backend.move_and_show_window(
            hwnd=win.hwnd,
            target_rect=compensated,
            show_state=rule.show_state,
            bring_to_front=bring_to_front,
            raise_zorder=raise_zorder,
        )
        return result, used_fallback

    def _issue_for_move_failure(self, rule: WindowRule, win: LiveWindow, res: WindowOpResult) -> SwitchIssue:
        if res.is_hung:
            return SwitchIssue(
                app_label=rule.app_label,
                reason_title=f"{rule.app_label} 프로그램이 응답하지 않아 건너뛰었습니다",
                cause=res.message or "프로그램이 로딩 중이거나 일시적으로 멈춰 있습니다.",
                action_hint="프로그램 로딩이 끝난 뒤 작업공간을 한 번 더 눌러 주세요.",
                technical_detail=f"exe={rule.exe_name}, hwnd={win.hwnd}, hung=True",
            )
        if res.access_denied:
            return SwitchIssue(
                app_label=rule.app_label,
                reason_title=f"{rule.app_label} 창을 이동하지 못했습니다",
                cause="이 프로그램이 관리자 권한으로 실행 중이라 일반 권한 앱에서 위치를 바꿀 수 없습니다.",
                action_hint="해당 창을 직접 옮기거나, 싹싹창분할을 관리자 권한으로 다시 실행해 주세요.",
                technical_detail=f"exe={rule.exe_name}, hwnd={win.hwnd}, win32={res.error_code}",
            )
        return SwitchIssue(
            app_label=rule.app_label,
            reason_title=f"{rule.app_label} 창 배치에 실패했습니다",
            cause=res.message or "대상 창이 응답하지 않거나 닫혔습니다.",
            action_hint="프로그램이 정상 실행 중인지 확인한 뒤 다시 시도해 주세요.",
            technical_detail=f"exe={rule.exe_name}, hwnd={win.hwnd}, win32={res.error_code}",
        )

    def switch_slot(
        self,
        slot: WorkspaceSlot,
        config: AppConfig,
        progress_cb: Callable[[int, str], None] | None = None,
        is_cancelled: Callable[[], bool] | None = None,
        launch_closed: bool = False,
    ) -> SwitchReport:
        """슬롯 규칙을 적용한다. (워커 스레드 또는 동기 테스트에서 호출)

        launch_closed: 사용자가 이번만 꺼진 앱도 켜겠다고 답했다. 앱별로 '켜진 것만'을 고른 앱은 그대로 켜지 않는다.
        """
        monitors = self._backend.enumerate_monitors()
        topo = topology_key(monitors)
        rules = [r for r in slot.rules_for_topology(topo) if r.enabled]
        report = SwitchReport(
            slot_id=slot.slot_id,
            slot_name=slot.name or f"작업공간 {slot.slot_id}",
            topology=topo,
        )
        if not rules:
            return report

        def _emit(pct: int, msg: str) -> None:
            if progress_cb:
                progress_cb(max(0, min(100, pct)), msg)

        def _cancelled() -> bool:
            return bool(is_cancelled and is_cancelled())

        include_tools = config.include_tool_windows_experimental or any(
            r.include_tool_window for r in rules
        )
        _emit(5, "현재 열려 있는 창을 확인하는 중…")
        live_windows = self._backend.enumerate_windows(include_tool_windows=include_tools)
        own_pid = self._backend.get_own_pid()

        found = match_rules(rules, live_windows, own_pid)
        matched, unmatched = found.matched, found.unmatched
        self._report_ambiguous(report, found.ambiguous)
        matched_hwnds: set[int] = {w.hwnd for _r, w in matched}
        # 고르지 못해 건너뛴 앱의 창은 '다른 창 최소화'에서도 건드리지 않는다
        untouched_hwnds: set[int] = {w.hwnd for _r, windows in found.ambiguous for w in windows}
        total_steps = max(1, len(rules) + (1 if config.minimize_others_on_switch else 0))
        completed = len(found.ambiguous)

        # 1단계: 이미 열려 있는 창을 저장된 z-order의 역순으로 배치 (맨 앞 창에만 포커스)
        reversed_matched = list(reversed(matched))
        last_idx = len(reversed_matched) - 1
        for idx, (rule, win) in enumerate(reversed_matched):
            if _cancelled():
                report.cancelled = True
                return report
            _emit(int(10 + 70 * (completed / total_steps)), f"{rule.app_label} 창을 배치하는 중…")
            is_frontmost = idx == last_idx
            res, used_fallback = self.apply_rule_to_window(
                rule,
                win,
                monitors,
                bring_to_front=is_frontmost,
                raise_zorder=True,
            )
            if used_fallback:
                report.monitor_fallback_count += 1
            if res.ok:
                report.moved_count += 1
            else:
                report.issues.append(self._issue_for_move_failure(rule, win, res))
            completed += 1

        # 2단계: 꺼져 있는 앱 처리 (전역 기본값 + 앱별 개별 정책)
        pending_launch: list[WindowRule] = []
        for rule in unmatched:
            policy = rule.resolved_launch_policy(
                LAUNCH_POLICY_AUTO_LAUNCH if launch_closed else config.global_launch_policy
            )
            # 방금 건너뛴 앱은 이미 켜져 있다. 또 켜면 모르는 창만 하나 더 생긴다
            skipped = any(_is_same_app(rule, other) for other, _windows in found.ambiguous)
            if not skipped and policy == LAUNCH_POLICY_AUTO_LAUNCH:
                pending_launch.append(rule)
            else:
                report.skipped_closed_count += 1
                if (
                    not skipped
                    and (rule.exe_path or rule.aumid)
                    and rule.resolved_launch_policy(LAUNCH_POLICY_AUTO_LAUNCH) == LAUNCH_POLICY_AUTO_LAUNCH
                    and rule.app_label not in report.launchable_labels
                ):
                    report.launchable_labels.append(rule.app_label)
                completed += 1

        if pending_launch:
            running_exes = {
                w.exe_name.lower()
                for w in live_windows
                if w.exe_name and not is_protected_window(w, own_pid)
            }
            running_aumids = {
                w.aumid.lower()
                for w in live_windows
                if w.aumid and not is_protected_window(w, own_pid)
            }
            handled: list[WindowRule] = []
            launched_rules: list[WindowRule] = []

            for rule in pending_launch:
                if _cancelled():
                    report.cancelled = True
                    return report

                if any(_is_same_app(rule, other) for other in handled):
                    # 같은 앱은 전환당 1회만 실행 (다중 창 규칙은 대기 목록에는 유지)
                    launched_rules.append(rule)
                    continue

                already_running = (
                    (rule.exe_name and rule.exe_name.lower() in running_exes)
                    or (rule.aumid and rule.aumid.lower() in running_aumids)
                )
                _emit(
                    int(10 + 70 * (completed / total_steps)),
                    (
                        f"{rule.app_label} 추가 창을 여는 중…"
                        if already_running
                        else f"{rule.app_label} 프로그램을 자동 실행하는 중…"
                    ),
                )
                ok, err = self._launch_once(rule)
                if ok:
                    handled.append(rule)
                    launched_rules.append(rule)
                else:
                    report.issues.append(
                        SwitchIssue(
                            app_label=rule.app_label,
                            reason_title=(
                                f"{rule.app_label} 추가 창을 열지 못했습니다"
                                if already_running
                                else f"{rule.app_label} 자동 실행을 시작하지 못했습니다"
                            ),
                            cause=err,
                            action_hint=(
                                "프로그램 안에서 필요한 창을 직접 연 뒤 작업공간을 다시 눌러 주세요."
                                if already_running
                                else "설정창에서 이 앱의 실행 파일(.exe) 경로를 다시 지정하거나 '켜진 것만 배치하기'로 변경해 주세요."
                            ),
                            technical_detail=f"exe_path={rule.exe_path!r}, aumid={rule.aumid!r}, already_running={already_running}",
                            toast_only=True,
                        )
                    )
                    completed += 1

            # 새 창이 뜰 때까지 비동기 대기 (클래스 일치 + 짧은 유지 확인으로 스플래시 필터링)
            if launched_rules:
                deadline = self._monotonic() + max(1.0, float(config.launch_timeout_sec))
                remaining = list(launched_rules)
                first_seen: dict[int, float] = {}

                while remaining and self._monotonic() < deadline:
                    if _cancelled():
                        report.cancelled = True
                        return report
                    self._sleep(0.25)
                    now = self._monotonic()
                    latest_windows = self._backend.enumerate_windows(
                        include_tool_windows=include_tools
                    )
                    unclaimed_windows = [
                        w for w in latest_windows if w.hwnd not in matched_hwnds
                    ]
                    alive_hwnds = {w.hwnd for w in unclaimed_windows}
                    for h in list(first_seen.keys()):
                        if h not in alive_hwnds:
                            first_seen.pop(h, None)

                    newly_matched, _ = match_rules_to_windows(
                        remaining, unclaimed_windows, own_pid, strict_class=True
                    )
                    placed_rules: set[int] = set()
                    for rule, win in newly_matched:
                        seen_at = first_seen.setdefault(win.hwnd, now)
                        if self._launch_stability_sec > 0 and (now - seen_at) < self._launch_stability_sec:
                            continue
                        res, used_fallback = self.apply_rule_to_window(
                            rule, win, monitors, bring_to_front=True, raise_zorder=True
                        )
                        if res.is_hung:  # 막 켠 무거운 앱은 불러오는 동안 응답이 없다. 남은 시간 안에서 다시 해 본다
                            continue
                        matched_hwnds.add(win.hwnd)
                        placed_rules.add(id(rule))
                        self._forget_launch(rule)
                        if used_fallback:
                            report.monitor_fallback_count += 1
                        if res.ok:
                            report.moved_count += 1
                            report.launched_count += 1
                        else:
                            report.issues.append(self._issue_for_move_failure(rule, win, res))
                        completed += 1
                        _emit(
                            int(10 + 70 * (completed / total_steps)),
                            f"{rule.app_label} 창이 열려 배치를 완료했습니다.",
                        )
                    if placed_rules:
                        remaining = [r for r in remaining if id(r) not in placed_rules]

                # 타임아웃 직전 대안: 클래스명이 달라도 유지 중인 창이 있으면 1회 폴백 시도
                if remaining and not _cancelled():
                    latest_windows = self._backend.enumerate_windows(
                        include_tool_windows=include_tools
                    )
                    unclaimed_windows = [
                        w for w in latest_windows if w.hwnd not in matched_hwnds
                    ]
                    late = match_rules(remaining, unclaimed_windows, own_pid, strict_class=False)
                    self._report_ambiguous(report, late.ambiguous)
                    untouched_hwnds |= {w.hwnd for _r, windows in late.ambiguous for w in windows}
                    completed += len(late.ambiguous)
                    for rule, win in late.matched:
                        self._forget_launch(rule)
                        res, used_fallback = self.apply_rule_to_window(
                            rule, win, monitors, bring_to_front=True, raise_zorder=True
                        )
                        matched_hwnds.add(win.hwnd)
                        if used_fallback:
                            report.monitor_fallback_count += 1
                        if res.ok:
                            report.moved_count += 1
                            report.launched_count += 1
                        else:
                            report.issues.append(self._issue_for_move_failure(rule, win, res))
                        completed += 1
                    remaining = late.unmatched

                for rule in remaining:
                    report.issues.append(
                        SwitchIssue(
                            app_label=rule.app_label,
                            reason_title=f"{rule.app_label} 창이 제한 시간 내에 열리지 않았습니다",
                            cause=f"{int(config.launch_timeout_sec)}초 동안 새 창을 기다렸지만 아직 표시되지 않았습니다.",
                            action_hint="무거운 앱(예: Premiere Pro)은 로딩이 길 수 있습니다. 완전히 열린 뒤 작업공간을 다시 누르거나 설정에서 대기 시간을 늘려 주세요.",
                            technical_detail=f"exe={rule.exe_name}, timeout={config.launch_timeout_sec}s",
                            toast_only=True,
                        )
                    )

        # 3단계: 전환 시 다른 앱 창 최소화 옵션 (배치 성공 0개면 화면이 비는 것을 막기 위해 건너뜀)
        if config.minimize_others_on_switch and not _cancelled() and report.moved_count > 0:
            _emit(90, "작업공간에 포함되지 않은 다른 창을 정리하는 중…")
            latest_windows = self._backend.enumerate_windows(include_tool_windows=False)
            to_minimize = find_windows_to_minimize(
                latest_windows, matched_hwnds | untouched_hwnds, own_pid
            )
            for win in to_minimize:
                res = self._backend.minimize_window(win.hwnd)
                if res.ok:
                    report.minimized_others_count += 1

        _emit(100, "작업공간 전환을 마쳤습니다.")
        return report


class SwitchWorker(QThread):
    """UI 스레드를 절대 멈추지 않고 작업공간 전환을 수행하는 QThread 워커."""

    progress_changed = Signal(int, str)
    finished_report = Signal(object)

    def __init__(
        self,
        switcher: WorkspaceSwitcher,
        slot: WorkspaceSlot,
        config: AppConfig,
        launch_closed: bool = False,
    ) -> None:
        super().__init__()
        self._launch_closed = launch_closed
        self._switcher = switcher
        self._slot = slot
        self._config = config
        self._cancel_flag = False

    def request_cancel(self) -> None:
        self._cancel_flag = True

    def run(self) -> None:
        try:
            report = self._switcher.switch_slot(
                slot=self._slot,
                config=self._config,
                progress_cb=lambda pct, text: self.progress_changed.emit(pct, text),
                is_cancelled=lambda: self._cancel_flag,
                launch_closed=self._launch_closed,
            )
        except Exception as exc:
            report = SwitchReport(
                slot_id=self._slot.slot_id,
                slot_name=self._slot.name or f"작업공간 {self._slot.slot_id}",
                topology="",
                issues=[
                    SwitchIssue(
                        app_label=self._slot.name or f"작업공간 {self._slot.slot_id}",
                        reason_title="작업공간 전환 중 예상치 못한 오류가 발생했습니다",
                        cause="창 상태를 조회하거나 배치하는 도중 예기치 않은 예외가 발생했습니다.",
                        action_hint="잠시 후 다시 시도하거나 설정에서 문제가 있는 앱 항목을 확인해 주세요.",
                        technical_detail=f"{type(exc).__name__}: {exc}",
                    )
                ],
            )
        self.finished_report.emit(report)
