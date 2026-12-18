"""저장 창의 모니터 미리보기에서 창을 옮길 때 쓰는 순수 계산 (Qt 없음).

- 칸(자석 스냅 템플릿의 영역) 고르기, 칸에 끌어 넣기
- 칸 없이 자유롭게 옮기기 (다른 모니터로도)
- 옮긴 결과를 저장할 규칙(WindowRule)에 덮어쓰기
"""

from __future__ import annotations

from dataclasses import dataclass

from app.models import (
    LiveWindow,
    MonitorInfo,
    NormRect,
    SnapTemplate,
    WindowRule,
)

FULL_SCREEN = NormRect(0.0, 0.0, 1.0, 1.0)
FREE_TEMPLATE_ID = ""  # '칸 나누기: 자유 배치'


@dataclass(frozen=True)
class Placement:
    """사용자가 미리보기에서 정한 한 창의 자리."""

    monitor_index: int
    rect: NormRect
    zone_label: str = ""
    pid: int = 0  # 놓은 창의 프로세스 번호: 같은 핸들을 다른 프로그램이 다시 쓰는 경우를 가려낸다


def template_by_id(templates: list[SnapTemplate], template_id: str) -> SnapTemplate | None:
    return next((t for t in templates if t.template_id == template_id), None)


def zones_for_template(templates: list[SnapTemplate], template_id: str) -> list[tuple[str, NormRect]]:
    """미리보기에 그릴 칸들. 자유 배치(빈 id)나 모르는 id 는 칸이 없다."""
    tpl = template_by_id(templates, template_id)
    if tpl is None:
        return []
    return [(z.label, z.rect.clamped()) for z in tpl.zones]


def menu_zones(templates: list[SnapTemplate], template_id: str) -> list[tuple[str, NormRect]]:
    """창 한 줄의 '배치 바꾸기' 메뉴에 나열할 칸들. 늘 '전체 화면'이 맨 앞이다.

    템플릿을 골랐으면 그 칸들, 자유 배치면 반반·모서리 칸을 보여 준다.
    """
    chosen = zones_for_template(templates, template_id)
    if not chosen:
        for tid in ("split_2", "split_top_bottom", "split_4"):
            chosen += zones_for_template(templates, tid)
    seen: set[tuple[float, float, float, float]] = {(0.0, 0.0, 1.0, 1.0)}
    result: list[tuple[str, NormRect]] = [("전체 화면", FULL_SCREEN)]
    for label, rect in chosen:
        key = (rect.x, rect.y, rect.w, rect.h)
        if key not in seen:
            seen.add(key)
            result.append((label, rect))
    return result


def zone_index_at(zones: list[NormRect], x: float, y: float) -> int:
    """점 (x, y) 가 들어 있는 칸. 겹치면 더 작은 칸. 어느 칸에도 없으면 중심이 가장 가까운 칸."""
    if not zones:
        return -1
    inside = [
        i for i, z in enumerate(zones) if z.x <= x <= z.x + z.w and z.y <= y <= z.y + z.h
    ]
    if inside:
        return min(inside, key=lambda i: (zones[i].w * zones[i].h, i))

    def dist(i: int) -> float:
        z = zones[i]
        return (z.x + z.w / 2 - x) ** 2 + (z.y + z.h / 2 - y) ** 2

    return min(range(len(zones)), key=lambda i: (dist(i), i))


def free_drop_rect(rect: NormRect, center_x: float, center_y: float) -> NormRect:
    """크기는 그대로 두고 중심을 (center_x, center_y) 로 옮긴다. 모니터 밖으로 나가지 않는다."""
    r = rect.clamped()
    return NormRect(center_x - r.w / 2, center_y - r.h / 2, r.w, r.h).clamped()


def nearest_monitor_slot(
    boxes: list[tuple[int, float, float, float, float]], px: float, py: float
) -> tuple[int, float, float]:
    """미리보기 위의 점이 속한(없으면 가장 가까운) 모니터 칸과 그 안의 0~1 위치.

    boxes: (모니터 번호, x, y, 폭, 높이). 돌려주는 값: (모니터 번호, nx, ny).
    """
    if not boxes:
        return (0, 0.5, 0.5)
    best = boxes[0]
    best_d = float("inf")
    for box in boxes:
        _, x, y, w, h = box
        dx = max(x - px, 0.0, px - (x + w))
        dy = max(y - py, 0.0, py - (y + h))
        d = dx * dx + dy * dy
        if d < best_d:
            best, best_d = box, d
    idx, x, y, w, h = best
    nx = 0.5 if w <= 0 else min(1.0, max(0.0, (px - x) / w))
    ny = 0.5 if h <= 0 else min(1.0, max(0.0, (py - y) / h))
    return (idx, nx, ny)


def apply_placements(
    rules: list[WindowRule],
    windows: list[LiveWindow],
    placements: dict[int, Placement],
    monitors: list[MonitorInfo],
) -> list[WindowRule]:
    """rules[i] 는 windows[i] 에서 나온 규칙이다. 자리를 바꾼 창의 규칙만 덮어쓴다."""
    by_index = {m.index: m for m in monitors}
    for rule, win in zip(rules, windows):
        place = placements.get(win.hwnd)
        if place is None:
            continue
        mon = by_index.get(place.monitor_index)
        if mon is None:
            continue  # 그 모니터가 사라졌으면 처음 캡처한 자리를 지킨다
        rule.monitor_index = mon.index
        rule.monitor_device = mon.device_name
        rule.rect = place.rect.clamped()
        rule.show_state = "normal"
    return rules
