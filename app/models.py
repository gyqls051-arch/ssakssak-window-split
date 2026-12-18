"""핵심 데이터 모델: 모니터, 정규화 좌표, 창 규칙, 워크스페이스 슬롯, 자동 배치, 자석 스냅, 앱 설정."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


LAUNCH_POLICY_RUNNING_ONLY = "running_only"
LAUNCH_POLICY_AUTO_LAUNCH = "auto_launch"
LAUNCH_POLICY_INHERIT = "inherit"

PROMO_MODE_ON_EXIT = "on_exit"
PROMO_MODE_OFF = "off"

PAD_MODE_PINNED = "pinned"
PAD_MODE_POPUP = "popup"

PAD_LAYOUT_GRID = "grid_3x3"
PAD_LAYOUT_STRIP = "strip_1x9"

# ── 창 크기 중앙 상수 (논리 px) ─────────────────────────────
# 조정이 필요하면 이 블록만 고치면 패드/설정창/테스트가 모두 따라온다.
PAD_MIN_WIDTH = 64
PAD_MIN_HEIGHT = 64
PAD_MAX_WIDTH = 640
PAD_MAX_HEIGHT = 640
PAD_DEFAULT_WIDTH = 406
PAD_DEFAULT_HEIGHT = 441
PAD_STRIP_WIDTH = 640
PAD_STRIP_HEIGHT = 120
# 접은 패드(작은 알약). 크기는 고정이라 어느 크기·배율에서도 잘리지 않는다.
PAD_CHIP_WIDTH = 176  # 아이콘 · '패드 펼치기' · 화살표 · 끄기(X) 단추가 모두 들어가는 폭
PAD_CHIP_HEIGHT = 44
PAD_CHIP_MARGIN = 8  # 화면 가장자리에서 띄우는 거리
# 끄기(X) 단추: 윈도우 창의 닫기 단추처럼 오른쪽 위 모서리에 둔다 (패드·알약 공통)
PAD_CLOSE_WIDTH = 28
PAD_CLOSE_HEIGHT = 20
PAD_CLOSE_INSET = 4

SETTINGS_MIN_WIDTH = 400
SETTINGS_MIN_HEIGHT = 600
SETTINGS_MAX_WIDTH = 1280
SETTINGS_MAX_HEIGHT = 900

# 설정창 적응형 탐색 폭 임계값 (디자인 시안 6-split-window 기준)
SETTINGS_NAV_NARROW_WIDTH = 850  # 이보다 좁으면 옆 메뉴가 번호만
SETTINGS_NAV_TOP_WIDTH = 670  # 이보다 좁으면 위쪽 가로 메뉴

THEME_DARK = "dark"
THEME_LIGHT = "light"

# 슬롯 악센트 팔레트 (싹싹김치 다크/라이트 톤 조화)
SLOT_ACCENTS: list[tuple[str, str]] = [
    ("#ff6f42", "김치 주황"),
    ("#3b82f6", "코발트 블루"),
    ("#10b981", "에메랄드"),
    ("#8b5cf6", "바이올렛"),
    ("#f59e0b", "앰버"),
    ("#ec4899", "로즈 핑크"),
    ("#06b6d4", "시안"),
    ("#ef4444", "크림슨"),
    ("#84cc16", "라임"),
]

SLOT_ICON_KEYS: list[tuple[str, str]] = [
    ("grid", "분할"),
    ("film", "영상 편집"),
    ("code", "개발"),
    ("doc", "문서"),
    ("globe", "브라우저"),
    ("palette", "디자인"),
    ("audio", "오디오"),
    ("chat", "메신저"),
    ("layers", "멀티태스킹"),
]


def _safe_int(value: Any, default: int) -> int:
    if isinstance(value, bool) or value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):  # 1e400(무한대)이나 너무 큰 수도 기본값으로
        return default


COORD_LIMIT = 1_000_000  # 화면 좌표로 믿을 수 있는 절댓값 상한 (이보다 크면 손상으로 본다)


def _safe_coord_pair(raw: Any) -> list[int] | None:
    """저장된 화면 좌표 [x, y]. 숫자 둘이고 유한하며 상한 안일 때만 받는다 (들어오는 문에서 한 번 검사)."""
    if not isinstance(raw, list) or len(raw) != 2:
        return None
    out: list[int] = []
    for v in raw:
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return None
        try:
            n = int(v)
        except (ValueError, OverflowError):  # nan, inf
            return None
        if abs(n) > COORD_LIMIT:
            return None
        out.append(n)
    return out


@dataclass(frozen=True)
class PixelRect:
    """픽셀 좌표 사각형 (Win32 RECT 호환)."""

    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return max(0, self.right - self.left)

    @property
    def height(self) -> int:
        return max(0, self.bottom - self.top)

    def as_xywh(self) -> tuple[int, int, int, int]:
        return (self.left, self.top, self.width, self.height)


@dataclass
class MonitorInfo:
    """개별 모니터 정보 (작업 영역 rcWork 기준)."""

    index: int
    device_name: str
    is_primary: bool
    work_rect: PixelRect
    monitor_rect: PixelRect
    dpi_x: int = 96
    dpi_y: int = 96

    @property
    def scale_percent(self) -> int:
        return max(100, round(self.dpi_x / 96.0 * 100))

    @property
    def resolution_text(self) -> str:
        return f"{self.monitor_rect.width}×{self.monitor_rect.height}"

    @property
    def display_label(self) -> str:
        tag = "주 모니터" if self.is_primary else f"보조 {self.index}"
        return f"모니터 {self.index + 1} ({tag} · {self.resolution_text} · {self.scale_percent}%)"


@dataclass
class NormRect:
    """모니터 작업 영역(rcWork) 기준 정규화 비율 사각형 (0.0 ~ 1.0)."""

    x: float = 0.0
    y: float = 0.0
    w: float = 0.5
    h: float = 1.0

    def clamped(self, min_size: float = 0.08) -> "NormRect":
        w = max(min_size, min(1.0, float(self.w)))
        h = max(min_size, min(1.0, float(self.h)))
        x = max(0.0, min(1.0 - w, float(self.x)))
        y = max(0.0, min(1.0 - h, float(self.y)))
        return NormRect(
            x=round(x, 4),
            y=round(y, 4),
            w=round(w, 4),
            h=round(h, 4),
        )

    def to_dict(self) -> dict[str, float]:
        c = self.clamped()
        return {"x": c.x, "y": c.y, "w": c.w, "h": c.h}

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "NormRect":
        if not isinstance(data, dict):
            return cls()
        try:
            return cls(
                x=float(data.get("x", 0.0)),
                y=float(data.get("y", 0.0)),
                w=float(data.get("w", 0.5)),
                h=float(data.get("h", 1.0)),
            ).clamped()
        except (TypeError, ValueError):
            return cls()


@dataclass
class LiveWindow:
    """현재 시스템에 열려 있는 Win32 창 스냅샷."""

    hwnd: int
    pid: int
    exe_name: str
    exe_path: str
    class_name: str
    title: str
    rect: PixelRect
    extended_rect: PixelRect
    monitor_index: int
    show_state: str = "normal"  # normal | maximized | minimized
    is_tool_window: bool = False
    order_index: int = 0
    owner_hwnd: int = 0
    aumid: str = ""
    normal_rect: PixelRect | None = None

    @property
    def display_app_name(self) -> str:
        base = self.exe_name.rsplit(".", 1)[0] if self.exe_name else "알 수 없는 앱"
        return base

    @property
    def capture_rect(self) -> PixelRect:
        """캡처 시 사용할 유효 시각적 사각형 (최소화 창은 rcNormalPosition 기반 복원 좌표 사용)."""
        if self.show_state == "minimized" and self.normal_rect is not None:
            return self.normal_rect
        return self.extended_rect


@dataclass
class WindowRule:
    """슬롯 안에 저장되는 개별 앱/창 배치 항목."""

    app_label: str
    exe_name: str
    exe_path: str = ""
    aumid: str = ""
    class_name: str = ""
    title_contains: str = ""
    title_hint: str = ""
    pinned: bool = False  # 사용자가 설정에서 이 칸의 창을 직접 지정함
    same_app_count: int = 0  # 저장할 때 열려 있던 같은 앱의 창 수 (0 = 예전 파일이라 모름)
    order_index: int = 0
    monitor_index: int = 0
    monitor_device: str = ""
    rect: NormRect = field(default_factory=NormRect)
    show_state: str = "normal"  # normal | maximized
    launch_policy: str = LAUNCH_POLICY_INHERIT  # inherit | running_only | auto_launch
    include_tool_window: bool = False
    enabled: bool = True
    # 세션 전용 힌트 (JSON에 영구 저장하지 않으며, 현재 세션에서 창이 살아 있으면 최우선 매칭)
    session_hwnd: int = 0
    session_pid: int = 0

    def bind_to(self, win: LiveWindow, same_app_count: int) -> None:
        """사용자가 직접 고른 창을 이 칸의 창으로 기억한다. 제목은 다시 켠 뒤에도 남는다."""
        self.pinned = True
        self.session_hwnd, self.session_pid = win.hwnd, win.pid
        self.class_name, self.include_tool_window = win.class_name, win.is_tool_window
        self.title_hint, self.title_contains = win.title, ""
        self.same_app_count, self.order_index = same_app_count, win.order_index

    @property
    def saved_among_many(self) -> bool:
        """저장할 때 같은 앱의 창이 둘 이상이었는지. 예전 파일은 그때만 제목을 적어 두었다."""
        return self.same_app_count >= 2 or (self.same_app_count == 0 and bool(self.title_hint.strip()))

    def resolved_launch_policy(self, global_policy: str) -> str:
        if self.launch_policy in (LAUNCH_POLICY_RUNNING_ONLY, LAUNCH_POLICY_AUTO_LAUNCH):
            return self.launch_policy
        return (
            LAUNCH_POLICY_AUTO_LAUNCH
            if global_policy == LAUNCH_POLICY_AUTO_LAUNCH
            else LAUNCH_POLICY_RUNNING_ONLY
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "app_label": self.app_label,
            "exe_name": self.exe_name,
            "exe_path": self.exe_path,
            "aumid": self.aumid,
            "class_name": self.class_name,
            "title_contains": self.title_contains,
            "title_hint": self.title_hint,
            "pinned": bool(self.pinned),
            "same_app_count": int(self.same_app_count),
            "order_index": int(self.order_index),
            "monitor_index": int(self.monitor_index),
            "monitor_device": self.monitor_device,
            "rect": self.rect.to_dict(),
            "show_state": self.show_state if self.show_state in ("normal", "maximized") else "normal",
            "launch_policy": self.launch_policy,
            "include_tool_window": bool(self.include_tool_window),
            "enabled": bool(self.enabled),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "WindowRule":
        policy = str(data.get("launch_policy") or LAUNCH_POLICY_INHERIT)
        if policy not in (LAUNCH_POLICY_INHERIT, LAUNCH_POLICY_RUNNING_ONLY, LAUNCH_POLICY_AUTO_LAUNCH):
            policy = LAUNCH_POLICY_INHERIT
        show_state = str(data.get("show_state") or "normal")
        if show_state not in ("normal", "maximized"):
            show_state = "normal"
        return cls(
            app_label=str(data.get("app_label") or data.get("exe_name") or "앱"),
            exe_name=str(data.get("exe_name") or ""),
            exe_path=str(data.get("exe_path") or ""),
            aumid=str(data.get("aumid") or ""),
            class_name=str(data.get("class_name") or ""),
            title_contains=str(data.get("title_contains") or ""),
            title_hint=str(data.get("title_hint") or ""),
            pinned=bool(data.get("pinned", False)),
            same_app_count=max(0, _safe_int(data.get("same_app_count"), 0)),
            order_index=max(0, _safe_int(data.get("order_index"), 0)),
            monitor_index=max(0, _safe_int(data.get("monitor_index"), 0)),
            monitor_device=str(data.get("monitor_device") or ""),
            rect=NormRect.from_dict(data.get("rect")),
            show_state=show_state,
            launch_policy=policy,
            include_tool_window=bool(data.get("include_tool_window", False)),
            enabled=bool(data.get("enabled", True)),
        )


@dataclass
class WorkspaceSlot:
    """1~9번 작업공간 슬롯 (모니터 구성별 프로필 매핑 지원)."""

    slot_id: int  # 1..9
    name: str = ""
    icon: str = "grid"
    accent: str = "#ff6f42"
    hotkey: str = ""  # 예: "Ctrl+Alt+1" (빈 문자열 = 단축키 사용 안 함)
    # 키: 모니터 구성 키("1모니터", "2모니터", "3모니터" 등) -> 창 규칙 리스트
    layouts_by_topology: dict[str, list[WindowRule]] = field(default_factory=dict)

    def effective_topology_key(self, topology_key: str) -> str | None:
        """이 구성에서 실제로 쓰이는 저장 구성 키: 같은 키가 있으면 그것, 없으면 가장 가까운 구성, 저장이 없으면 None."""
        if topology_key in self.layouts_by_topology:
            return topology_key
        if not self.layouts_by_topology:
            return None
        target_n = _topology_count(topology_key)
        return min(
            self.layouts_by_topology.keys(),
            key=lambda k: (abs(_topology_count(k) - target_n), k),
        )

    def rules_for_topology(self, topology_key: str) -> list[WindowRule]:
        """현재 모니터 구성에 맞는 규칙을 반환하고, 없으면 가장 가까운 저장 구성으로 폴백."""
        key = self.effective_topology_key(topology_key)
        return [] if key is None else self.layouts_by_topology[key]

    def set_rules_for_topology(self, topology_key: str, rules: list[WindowRule]) -> None:
        self.layouts_by_topology[topology_key] = list(rules)

    def active_rule_count(self, topology_key: str) -> int:
        return sum(1 for r in self.rules_for_topology(topology_key) if r.enabled)

    def has_content(self) -> bool:
        """사용자가 만든 내용(배치 또는 이름)이 있는지."""
        return bool(self.name) or any(self.layouts_by_topology.values())

    def is_empty(self, topology_key: str | None = None) -> bool:
        if topology_key is not None:
            return len(self.rules_for_topology(topology_key)) == 0
        return all(len(v) == 0 for v in self.layouts_by_topology.values())

    def to_dict(self) -> dict[str, Any]:
        return {
            "slot_id": int(self.slot_id),
            "name": self.name,
            "icon": self.icon,
            "accent": self.accent,
            "hotkey": self.hotkey,
            "layouts_by_topology": {
                k: [r.to_dict() for r in rules]
                for k, rules in self.layouts_by_topology.items()
            },
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any], default_slot_id: int) -> "WorkspaceSlot":
        # 범위를 벗어난 번호는 1이나 9로 누르지 않고 0(주소 없음)으로 두어 다른 슬롯을 덮지 않게 한다
        slot_id = _safe_int(data.get("slot_id"), default_slot_id)
        if not 1 <= slot_id <= 9:
            slot_id = 0
        raw_layouts = data.get("layouts_by_topology", {})
        layouts: dict[str, list[WindowRule]] = {}
        if isinstance(raw_layouts, dict):
            for k, v in raw_layouts.items():
                if isinstance(v, list):
                    parsed_rules: list[WindowRule] = []
                    for item in v:
                        if not isinstance(item, dict):
                            continue
                        try:
                            parsed_rules.append(WindowRule.from_dict(item))
                        except Exception:
                            continue
                    layouts[str(k)] = parsed_rules
        default_accent = SLOT_ACCENTS[(slot_id - 1) % len(SLOT_ACCENTS)][0]
        if "hotkey" in data and data["hotkey"] is not None:
            hotkey = str(data["hotkey"]).strip()
        else:
            hotkey = f"Ctrl+Alt+{slot_id}" if slot_id else ""
        return cls(
            slot_id=slot_id,
            name=str(data.get("name") or ""),
            icon=str(data.get("icon") or "grid"),
            accent=str(data.get("accent") or default_accent),
            hotkey=hotkey,
            layouts_by_topology=layouts,
        )


@dataclass
class AutoPlaceRule:
    """특정 앱이 새로 실행될 때 1회 자동 배치하는 규칙."""

    rule_id: str
    app_label: str
    exe_name: str
    title_contains: str = ""
    monitor_index: int = 0
    rect: NormRect = field(default_factory=lambda: NormRect(0.0, 0.0, 0.5, 1.0))
    show_state: str = "normal"
    enabled: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "app_label": self.app_label,
            "exe_name": self.exe_name,
            "title_contains": self.title_contains,
            "monitor_index": int(self.monitor_index),
            "rect": self.rect.to_dict(),
            "show_state": self.show_state,
            "enabled": bool(self.enabled),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AutoPlaceRule":
        show_state = str(data.get("show_state") or "normal")
        if show_state not in ("normal", "maximized"):
            show_state = "normal"
        return cls(
            rule_id=str(data.get("rule_id") or ""),
            app_label=str(data.get("app_label") or data.get("exe_name") or "앱"),
            exe_name=str(data.get("exe_name") or ""),
            title_contains=str(data.get("title_contains") or ""),
            monitor_index=max(0, _safe_int(data.get("monitor_index"), 0)),
            rect=NormRect.from_dict(data.get("rect")),
            show_state=show_state,
            enabled=bool(data.get("enabled", True)),
        )


@dataclass
class SnapZone:
    """자석 스냅 영역 정의."""

    label: str
    rect: NormRect

    def to_dict(self) -> dict[str, Any]:
        return {"label": self.label, "rect": self.rect.to_dict()}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SnapZone":
        return cls(
            label=str(data.get("label") or "영역"),
            rect=NormRect.from_dict(data.get("rect")),
        )


@dataclass
class SnapTemplate:
    """자석 스냅 템플릿 (2분할, 3분할, 4분할, 70/30, 상하 등)."""

    template_id: str
    name: str
    zones: list[SnapZone]
    is_custom: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "template_id": self.template_id,
            "name": self.name,
            "zones": [z.to_dict() for z in self.zones],
            "is_custom": bool(self.is_custom),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SnapTemplate":
        raw_zones = data.get("zones", [])
        zones = [SnapZone.from_dict(z) for z in raw_zones if isinstance(z, dict)]
        return cls(
            template_id=str(data.get("template_id") or "custom"),
            name=str(data.get("name") or "사용자 분할"),
            zones=zones,
            is_custom=bool(data.get("is_custom", True)),
        )


def default_snap_templates() -> list[SnapTemplate]:
    """기본 마그네틱 스냅 분할 템플릿 5종."""
    return [
        SnapTemplate(
            template_id="split_2",
            name="좌우 2분할 (50 / 50)",
            zones=[
                SnapZone("왼쪽 절반", NormRect(0.0, 0.0, 0.5, 1.0)),
                SnapZone("오른쪽 절반", NormRect(0.5, 0.0, 0.5, 1.0)),
            ],
            is_custom=False,
        ),
        SnapTemplate(
            template_id="split_3",
            name="가로 3분할 (33 / 34 / 33)",
            zones=[
                SnapZone("왼쪽", NormRect(0.0, 0.0, 0.3333, 1.0)),
                SnapZone("가운데", NormRect(0.3333, 0.0, 0.3334, 1.0)),
                SnapZone("오른쪽", NormRect(0.6667, 0.0, 0.3333, 1.0)),
            ],
            is_custom=False,
        ),
        SnapTemplate(
            template_id="split_4",
            name="4분할 격자 (2×2)",
            zones=[
                SnapZone("왼쪽 위", NormRect(0.0, 0.0, 0.5, 0.5)),
                SnapZone("오른쪽 위", NormRect(0.5, 0.0, 0.5, 0.5)),
                SnapZone("왼쪽 아래", NormRect(0.0, 0.5, 0.5, 0.5)),
                SnapZone("오른쪽 아래", NormRect(0.5, 0.5, 0.5, 0.5)),
            ],
            is_custom=False,
        ),
        SnapTemplate(
            template_id="split_70_30",
            name="주 작업 + 보조 (70 / 30)",
            zones=[
                SnapZone("주 작업 (70%)", NormRect(0.0, 0.0, 0.7, 1.0)),
                SnapZone("보조 패널 (30%)", NormRect(0.7, 0.0, 0.3, 1.0)),
            ],
            is_custom=False,
        ),
        SnapTemplate(
            template_id="split_top_bottom",
            name="상하 2분할 (50 / 50)",
            zones=[
                SnapZone("위쪽 절반", NormRect(0.0, 0.0, 1.0, 0.5)),
                SnapZone("아래쪽 절반", NormRect(0.0, 0.5, 1.0, 0.5)),
            ],
            is_custom=False,
        ),
    ]


@dataclass
class AppConfig:
    """애플리케이션 전체 설정."""

    schema_version: int = 1
    theme: str = THEME_LIGHT
    pad_mode: str = PAD_MODE_PINNED
    pad_layout: str = PAD_LAYOUT_GRID
    pad_position: list[int] | None = None
    pad_size: list[int] | None = None  # [width, height]
    pad_collapsed: bool = False  # 패드를 작게 접어 둔 상태 (다시 켜도 유지)
    pad_mini_position: list[int] | None = None  # 접은 패드의 위치 (화면 가장자리)
    popup_hotkey: str = "Ctrl+Alt+Space"
    global_launch_policy: str = LAUNCH_POLICY_RUNNING_ONLY
    launch_timeout_sec: float = 12.0
    minimize_others_on_switch: bool = False
    include_tool_windows_experimental: bool = False
    snap_enabled: bool = True
    snap_template_id: str = "split_2"
    custom_snap_templates: list[SnapTemplate] = field(default_factory=list)
    auto_place_enabled: bool = True
    auto_place_rules: list[AutoPlaceRule] = field(default_factory=list)
    start_with_windows: bool = False
    close_to_tray_noticed: bool = False
    promo_mode: str = PROMO_MODE_ON_EXIT
    promo_snooze_date: str = ""
    settings_geometry: list[int] | None = None  # [x, y, width, height]
    settings_page: int = 0
    slots: list[WorkspaceSlot] = field(default_factory=list)

    def ensure_nine_slots(self) -> None:
        """1~9번을 한 자리씩 채운다. 번호가 겹치거나 범위를 벗어난 슬롯은 빈 번호로 옮겨 살린다."""
        by_id: dict[int, WorkspaceSlot] = {}
        homeless: list[WorkspaceSlot] = []
        for s in self.slots:
            if not 1 <= s.slot_id <= 9:
                homeless.append(s)
            elif s.slot_id not in by_id:
                by_id[s.slot_id] = s
            elif by_id[s.slot_id].has_content() or not s.has_content():
                homeless.append(s)
            else:  # 먼저 온 쪽이 빈 껍데기면 내용이 있는 쪽이 그 번호를 쓴다
                homeless.append(by_id[s.slot_id])
                by_id[s.slot_id] = s
        for s in homeless:
            free = next((i for i in range(1, 10) if i not in by_id), None)
            if free is None or not s.has_content():
                continue
            s.slot_id = free
            taken = {o.hotkey.lower() for o in by_id.values() if o.hotkey}
            if s.hotkey.lower() in taken:
                default_hotkey = f"Ctrl+Alt+{free}"
                s.hotkey = "" if default_hotkey.lower() in taken else default_hotkey
            by_id[free] = s
        result: list[WorkspaceSlot] = []
        for idx in range(1, 10):
            if idx in by_id:
                result.append(by_id[idx])
            else:
                accent = SLOT_ACCENTS[(idx - 1) % len(SLOT_ACCENTS)][0]
                result.append(
                    WorkspaceSlot(
                        slot_id=idx,
                        name="",
                        icon="grid",
                        accent=accent,
                        hotkey=f"Ctrl+Alt+{idx}",
                    )
                )
        self.slots = result

    def get_slot(self, slot_id: int) -> WorkspaceSlot:
        self.ensure_nine_slots()
        for s in self.slots:
            if s.slot_id == slot_id:
                return s
        return self.slots[0]

    def all_snap_templates(self) -> list[SnapTemplate]:
        return default_snap_templates() + list(self.custom_snap_templates)

    def active_snap_template(self) -> SnapTemplate:
        for tpl in self.all_snap_templates():
            if tpl.template_id == self.snap_template_id:
                return tpl
        return default_snap_templates()[0]

    def to_dict(self) -> dict[str, Any]:
        self.ensure_nine_slots()
        return {
            "schema_version": self.schema_version,
            "theme": self.theme,
            "pad_mode": self.pad_mode,
            "pad_layout": self.pad_layout,
            "pad_position": self.pad_position,
            "pad_size": self.pad_size,
            "pad_collapsed": bool(self.pad_collapsed),
            "pad_mini_position": self.pad_mini_position,
            "popup_hotkey": self.popup_hotkey,
            "global_launch_policy": self.global_launch_policy,
            "launch_timeout_sec": float(self.launch_timeout_sec),
            "minimize_others_on_switch": bool(self.minimize_others_on_switch),
            "include_tool_windows_experimental": bool(self.include_tool_windows_experimental),
            "snap_enabled": bool(self.snap_enabled),
            "snap_template_id": self.snap_template_id,
            "custom_snap_templates": [t.to_dict() for t in self.custom_snap_templates],
            "auto_place_enabled": bool(self.auto_place_enabled),
            "auto_place_rules": [r.to_dict() for r in self.auto_place_rules],
            "start_with_windows": bool(self.start_with_windows),
            "close_to_tray_noticed": bool(self.close_to_tray_noticed),
            "promo_mode": self.promo_mode,
            "promo_snooze_date": self.promo_snooze_date,
            "settings_geometry": self.settings_geometry,
            "settings_page": int(self.settings_page),
            "slots": [s.to_dict() for s in self.slots],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "AppConfig":
        if not isinstance(data, dict):
            cfg = cls()
            cfg.ensure_nine_slots()
            return cfg

        theme = str(data.get("theme") or THEME_LIGHT)
        if theme not in (THEME_DARK, THEME_LIGHT):
            theme = THEME_LIGHT

        pad_mode = str(data.get("pad_mode") or PAD_MODE_PINNED)
        if pad_mode not in (PAD_MODE_PINNED, PAD_MODE_POPUP):
            pad_mode = PAD_MODE_PINNED

        pad_layout = str(data.get("pad_layout") or PAD_LAYOUT_GRID)
        if pad_layout not in (PAD_LAYOUT_GRID, PAD_LAYOUT_STRIP):
            pad_layout = PAD_LAYOUT_GRID

        policy = str(data.get("global_launch_policy") or LAUNCH_POLICY_RUNNING_ONLY)
        if policy not in (LAUNCH_POLICY_RUNNING_ONLY, LAUNCH_POLICY_AUTO_LAUNCH):
            policy = LAUNCH_POLICY_RUNNING_ONLY

        promo_mode = str(data.get("promo_mode") or PROMO_MODE_ON_EXIT)
        if promo_mode not in (PROMO_MODE_ON_EXIT, PROMO_MODE_OFF):
            promo_mode = PROMO_MODE_ON_EXIT

        pad_pos = _safe_coord_pair(data.get("pad_position"))
        pad_mini = _safe_coord_pair(data.get("pad_mini_position"))

        raw_size = data.get("pad_size")
        pad_size: list[int] | None = None
        if isinstance(raw_size, list) and len(raw_size) == 2:
            try:
                sw, sh = int(raw_size[0]), int(raw_size[1])
                if PAD_MIN_WIDTH <= sw <= PAD_MAX_WIDTH and PAD_MIN_HEIGHT <= sh <= PAD_MAX_HEIGHT:
                    pad_size = [sw, sh]
            except (TypeError, ValueError, OverflowError):
                pad_size = None

        raw_settings_geom = data.get("settings_geometry")
        settings_geom: list[int] | None = None
        if isinstance(raw_settings_geom, list) and len(raw_settings_geom) == 4:
            try:
                x, y, w, h = (int(v) for v in raw_settings_geom)
                if w >= 300 and h >= 240 and max(abs(x), abs(y), w, h) <= COORD_LIMIT:
                    settings_geom = [x, y, w, h]
            except (TypeError, ValueError, OverflowError):
                settings_geom = None
        settings_page = max(0, min(3, _safe_int(data.get("settings_page"), 0)))

        raw_slots = data.get("slots", [])
        slots: list[WorkspaceSlot] = []
        if isinstance(raw_slots, list):
            for idx, item in enumerate(raw_slots, start=1):
                if isinstance(item, dict):
                    try:
                        slots.append(WorkspaceSlot.from_dict(item, idx))
                    except Exception:
                        continue

        raw_custom_snaps = data.get("custom_snap_templates", [])
        custom_snaps: list[SnapTemplate] = []
        if isinstance(raw_custom_snaps, list):
            for t in raw_custom_snaps:
                if isinstance(t, dict):
                    try:
                        tpl = SnapTemplate.from_dict(t)
                        if tpl.zones:
                            custom_snaps.append(tpl)
                    except Exception:
                        continue

        raw_auto = data.get("auto_place_rules", [])
        auto_rules: list[AutoPlaceRule] = []
        if isinstance(raw_auto, list):
            for r in raw_auto:
                if isinstance(r, dict):
                    try:
                        auto_rules.append(AutoPlaceRule.from_dict(r))
                    except Exception:
                        continue

        try:
            timeout_sec = max(3.0, min(60.0, float(data.get("launch_timeout_sec", 12.0))))
        except (TypeError, ValueError):
            timeout_sec = 12.0

        if "popup_hotkey" in data and data["popup_hotkey"] is not None:
            popup_hotkey = str(data["popup_hotkey"]).strip()
        else:
            popup_hotkey = "Ctrl+Alt+Space"

        cfg = cls(
            schema_version=_safe_int(data.get("schema_version"), 1),
            theme=theme,
            pad_mode=pad_mode,
            pad_layout=pad_layout,
            pad_position=pad_pos,
            pad_size=pad_size,
            pad_collapsed=data.get("pad_collapsed") is True,
            pad_mini_position=pad_mini,
            popup_hotkey=popup_hotkey,
            global_launch_policy=policy,
            launch_timeout_sec=timeout_sec,
            minimize_others_on_switch=bool(data.get("minimize_others_on_switch", False)),
            include_tool_windows_experimental=bool(
                data.get("include_tool_windows_experimental", False)
            ),
            snap_enabled=bool(data.get("snap_enabled", True)),
            snap_template_id=str(data.get("snap_template_id") or "split_2"),
            custom_snap_templates=custom_snaps,
            auto_place_enabled=bool(data.get("auto_place_enabled", True)),
            auto_place_rules=auto_rules,
            start_with_windows=bool(data.get("start_with_windows", False)),
            close_to_tray_noticed=bool(data.get("close_to_tray_noticed", False)),
            promo_mode=promo_mode,
            promo_snooze_date=str(data.get("promo_snooze_date") or ""),
            settings_geometry=settings_geom,
            settings_page=settings_page,
            slots=slots,
        )
        cfg.ensure_nine_slots()
        return cfg


def _topology_count(key: str) -> int:
    digits = "".join(ch for ch in key if ch.isdigit())
    return int(digits) if digits else 1
