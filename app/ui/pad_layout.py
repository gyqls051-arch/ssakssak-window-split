"""가상 패드 적응형 레이아웃 순수 로직 (디자인 시안 7-split-pad.html 이식).

창 크기만으로 9x1 / 1x9 / 3x3 그리드, 페이지 스트립, 접힘(펼치기 단추) 모드를 결정한다.
Qt 없이 검증할 수 있도록 순수 계산 함수로 유지한다.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

# 시안 알고리즘 고정값
CELL_MIN = 32  # 셀 한 변의 최소 크기 (px)
GAP_MIN = 4
GAP_MAX = 12
GAP_DIVISOR = 18
CELL_MIN_TIGHT = 24  # 머리줄이 자리를 나눠 쓰는 작은 패드에서 셀 한 변의 최소 크기
FOLD_MAX_EDGE = 119  # 어느 레이아웃도 못 놓고 긴 변이 이 값 미만이면 접힘
LABEL_MIN_CELL_W = 60  # 셀 폭이 이 이상이고 (한 줄 보기 640×120 의 칸도 이름이 보인다)
LABEL_MIN_CELL_H = 58  # 셀 높이가 이 이상이면 슬롯 이름 표시

PAD_MODE_GRID = "grid"  # 9개 슬롯을 9x1/1x9/3x3 그리드로 모두 표시
PAD_MODE_PAGED = "paged"  # 좁은 스트립: 일부 슬롯 + '더 보기' 단추
PAD_MODE_FOLD = "fold"  # 64x64급 최소 크기: 펼치기 단추 하나

GRID_SHAPES: tuple[tuple[int, int], ...] = ((9, 1), (1, 9), (3, 3))


@dataclass(frozen=True)
class PadLayoutInfo:
    """한 창 크기에 대한 패드 배치 결정."""

    mode: str
    cols: int
    rows: int
    gap: int
    cell_w: float
    cell_h: float
    show_label: bool
    visible_slots: int  # paged 모드에서 한 화면에 보이는 작업공간 단추 수 (더 보기 단추 제외)

    @property
    def is_fold(self) -> bool:
        return self.mode == PAD_MODE_FOLD


def compute_gap(width: int, height: int) -> int:
    """시안 규칙: g = min(12, max(4, floor(min(w,h)/18)))."""
    return min(GAP_MAX, max(GAP_MIN, min(width, height) // GAP_DIVISOR))


def compute_pad_layout(
    width: int, height: int, cell_min: int = CELL_MIN, may_fold: bool = True
) -> PadLayoutInfo:
    """주어진 가용 영역 크기에 대한 최적 패드 레이아웃을 계산한다.

    시안 알고리즘:
      1) (9,1)/(1,9)/(3,3) 후보별 셀 크기를 구해 셀 최소 변이 32px 이상인 것만 남긴다.
      2) 남은 후보 중 셀이 가장 정사각형에 가까운(|log(x/y)| 최소) 것을 고른다.
      3) 후보가 없고 긴 변이 119px 미만이면 접힘(펼치기 단추) 모드.
      4) 후보가 없지만 충분히 크면 긴 방향 스트립에 들어가는 만큼만 보여주고
         마지막 칸은 '더 보기' 단추로 페이지를 넘기는 모드.
    """
    w = max(1, int(width))
    h = max(1, int(height))
    gap = compute_gap(w, h)

    options: list[tuple[float, int, int, float, float]] = []
    for cols, rows in GRID_SHAPES:
        cell_w = (w - gap * (cols + 1)) / cols
        cell_h = (h - gap * (rows + 1)) / rows
        if min(cell_w, cell_h) >= cell_min:
            squareness = abs(math.log(cell_w / cell_h)) if cell_w > 0 and cell_h > 0 else 999.0
            options.append((squareness, cols, rows, cell_w, cell_h))

    if options:
        options.sort(key=lambda item: item[0])
        _, cols, rows, cell_w, cell_h = options[0]
        show_label = cell_w >= LABEL_MIN_CELL_W and cell_h >= LABEL_MIN_CELL_H
        return PadLayoutInfo(
            mode=PAD_MODE_GRID,
            cols=cols,
            rows=rows,
            gap=gap,
            cell_w=cell_w,
            cell_h=cell_h,
            show_label=show_label,
            visible_slots=9,
        )

    if may_fold and max(w, h) < FOLD_MAX_EDGE:
        return PadLayoutInfo(
            mode=PAD_MODE_FOLD,
            cols=1,
            rows=1,
            gap=gap,
            cell_w=float(w),
            cell_h=float(h),
            show_label=False,
            visible_slots=0,
        )

    wide = w >= h
    long_edge = max(w, h)
    slots = max(2, (long_edge - gap) // (CELL_MIN + gap))
    cols, rows = (int(slots), 1) if wide else (1, int(slots))
    cell_w = (w - gap * (cols + 1)) / cols
    cell_h = (h - gap * (rows + 1)) / rows
    return PadLayoutInfo(
        mode=PAD_MODE_PAGED,
        cols=cols,
        rows=rows,
        gap=gap,
        cell_w=cell_w,
        cell_h=cell_h,
        show_label=False,
        visible_slots=max(1, int(slots) - 1),  # 마지막 칸은 '더 보기' 단추
    )


# ── 머리줄 ────────────────────────────────────────────────
# 머리줄은 창 크기를 키우지 않고 패드 안에 들어간다: 저장된 크기·위치를 그대로 쓸 수 있다.
BAR_SETTINGS, BAR_FOLD, BAR_CLOSE = "settings", "fold", "close"
SIDE_BAR_MAX_HEIGHT = 100  # 이보다 낮고 옆으로 긴 패드는 머리줄을 오른쪽 끝에 세로로 세운다
GUIDE_HEIGHT = 56

Box = tuple[int, int, int, int]  # (x, y, w, h), 패드 안쪽 논리 px


@dataclass(frozen=True)
class PadChrome:
    """한 창 크기에서 머리줄·안내·번호 칸이 차지하는 자리."""

    bar: Box | None  # None 이면 머리줄 없음(아이콘 하나로 줄인 크기)
    buttons: dict[str, Box]
    content: Box  # 번호 칸이 쓰는 영역
    guide: Box | None
    layout: PadLayoutInfo


def compute_pad_chrome(width: int, height: int, guide: bool = False) -> PadChrome:
    """머리줄과 첫 안내의 자리를 정하고, 남은 곳에 번호 칸을 놓는다.

    머리줄이 들어가도 예전에 아홉 칸이 다 보이던 크기에서는 여전히 아홉 칸이 다 보인다.
    """
    w, h = max(1, int(width)), max(1, int(height))
    full = compute_pad_layout(w, h)
    if full.is_fold:
        return PadChrome(None, {}, (0, 0, w, h), None, full)

    def fit(cw: int, ch: int) -> PadLayoutInfo:
        tight = CELL_MIN_TIGHT if full.mode == PAD_MODE_GRID else CELL_MIN
        return compute_pad_layout(cw, ch, tight, may_fold=False)

    if w > h and h < SIDE_BAR_MAX_HEIGHT:
        bw, bh, inset = 26, 26, 4
        names = (BAR_CLOSE, BAR_FOLD, BAR_SETTINGS) if h >= 92 else (BAR_CLOSE, BAR_FOLD)
        step = (h - 2 * inset - bh) // (len(names) - 1)
        x = w - inset - bw
        buttons = {name: (x, inset + i * min(step, bh + 6), bw, bh) for i, name in enumerate(names)}
        content = (0, 0, x, h)
        return PadChrome((x, 0, w - x, h), buttons, content, None, fit(content[2], content[3]))

    roomy = w >= 200 and h >= 200
    # 단추는 정사각형이고 위·오른쪽 여백이 같다: 둥근 바탕이 패드 모서리와 같은 간격으로 떨어진다
    bar_h, side, inset = (40, 32, 7) if roomy else (28, 26, 4)
    names = (BAR_CLOSE, BAR_FOLD, BAR_SETTINGS) if w >= 96 else (BAR_CLOSE, BAR_FOLD)
    buttons = {name: (w - inset - side * (i + 1), inset, side, side) for i, name in enumerate(names)}
    content_top = bar_h - (10 if roomy else 2)  # 칸 바깥 간격이 머리줄과 겹치는 만큼 아낀다
    if guide and w >= 300:
        guide_box = (GAP_MAX, bar_h + 2, w - 2 * GAP_MAX, GUIDE_HEIGHT)
        below = guide_box[1] + guide_box[3]
        info = fit(w, h - below)
        if info.mode == PAD_MODE_GRID and info.show_label:
            return PadChrome((0, 0, w, bar_h), buttons, (0, below, w, h - below), guide_box, info)
    content = (0, content_top, w, h - content_top)
    return PadChrome((0, 0, w, bar_h), buttons, content, None, fit(content[2], content[3]))


def cell_type_sizes(cell_w: float, cell_h: float) -> tuple[int, int]:
    """이름이 보이는 칸의 (번호, 이름) 글자 크기."""
    number = int(max(20, min(46.0, cell_w * 0.36, cell_h * 0.34)))
    label = int(max(12, min(17.0, cell_w / 7)))
    return number, label


def clamp_pad_size(width: int, height: int, max_w: int, max_h: int,
                   min_w: int, min_h: int) -> tuple[int, int]:
    """패드 크기를 최소/최대(작업 영역 반영) 안으로 제한한다."""
    return (
        max(min_w, min(max_w, int(width))),
        max(min_h, min(max_h, int(height))),
    )


# ── 접은 패드(작은 알약)의 자리 계산 ───────────────────────────
# 모두 Qt 없이 계산한다. 영역은 (left, top, width, height) 논리 px.
Area = tuple[int, int, int, int]


def pick_work_area(px: int, py: int, areas: list[Area]) -> Area | None:
    """점이 들어 있는 작업 영역. 어디에도 없으면 가장 가까운 영역(모니터를 뺀 뒤에도 쓸 수 있게)."""
    best: Area | None = None
    best_d = -1.0
    for area in areas:
        left, top, w, h = area
        if left <= px < left + w and top <= py < top + h:
            return area
        dx = max(left - px, 0, px - (left + w - 1))
        dy = max(top - py, 0, py - (top + h - 1))
        d = float(dx * dx + dy * dy)
        if best is None or d < best_d:
            best, best_d = area, d
    return best


def clamp_into_area(x: int, y: int, w: int, h: int, area: Area) -> tuple[int, int]:
    """창이 작업 영역 안에 통째로 들어오게 위치를 옮긴다 (영역보다 크면 왼쪽 위에 맞춘다)."""
    left, top, aw, ah = area
    return (
        max(left, min(int(x), left + aw - w)),
        max(top, min(int(y), top + ah - h)),
    )


def snap_to_nearest_edge(
    x: int, y: int, w: int, h: int, area: Area, margin: int, near: int = 48
) -> tuple[int, int]:
    """접은 패드를 가장 가까운 화면 가장자리에 붙인다.

    가장 가까운 한 변에는 반드시 붙고, 다른 변도 `near` 안이면 모서리로 붙는다.
    가장자리를 따라서는 놓은 자리 그대로 둔다. 결과는 늘 작업 영역 안이다.
    """
    left, top, aw, ah = area
    x, y = clamp_into_area(x, y, w, h, area)
    dist = {
        "left": x - left,
        "right": (left + aw) - (x + w),
        "top": y - top,
        "bottom": (top + ah) - (y + h),
    }
    nearest = min(dist, key=lambda k: (dist[k], k))

    def pull(side: str) -> None:
        nonlocal x, y
        if side == "left":
            x = left + margin
        elif side == "right":
            x = left + aw - w - margin
        elif side == "top":
            y = top + margin
        else:
            y = top + ah - h - margin

    pull(nearest)
    for side in ("left", "right", "top", "bottom"):
        if side != nearest and dist[side] <= near:
            pull(side)
    return clamp_into_area(x, y, w, h, area)


def expand_from_chip(
    chip_x: int, chip_y: int, chip_w: int, chip_h: int, w: int, h: int, area: Area
) -> tuple[int, int]:
    """접은 알약이 있던 자리에서 펼친 패드의 위치. 알약 중심에 맞추고 화면 안으로 밀어 넣는다."""
    cx, cy = chip_x + chip_w // 2, chip_y + chip_h // 2
    return clamp_into_area(cx - w // 2, cy - h // 2, w, h, area)


def rect_touches_any(x: int, y: int, w: int, h: int, areas: list[Area], min_visible: int = 24) -> bool:
    """창이 어느 작업 영역 안에 min_visible px 이상 걸쳐 보이는가 (저장된 위치가 아직 쓸 만한지)."""
    for left, top, aw, ah in areas:
        ox = min(x + w, left + aw) - max(x, left)
        oy = min(y + h, top + ah) - max(y, top)
        if ox >= min(min_visible, w) and oy >= min(min_visible, h):
            return True
    return False


def rect_fully_inside(x: int, y: int, w: int, h: int, area: Area) -> bool:
    """창이 작업 영역 안에 통째로 들어 있는가."""
    left, top, aw, ah = area
    return x >= left and y >= top and x + w <= left + aw and y + h <= top + ah
