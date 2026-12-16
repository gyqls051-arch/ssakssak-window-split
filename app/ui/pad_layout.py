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
FOLD_MAX_EDGE = 119  # 어느 레이아웃도 못 놓고 긴 변이 이 값 미만이면 접힘
LABEL_MIN_CELL_W = 79  # 셀 폭이 이 이상이고
LABEL_MIN_CELL_H = 60  # 셀 높이가 이 이상이면 슬롯 이름 표시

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


def compute_pad_layout(width: int, height: int) -> PadLayoutInfo:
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
        if min(cell_w, cell_h) >= CELL_MIN:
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

    if max(w, h) < FOLD_MAX_EDGE:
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


def clamp_pad_size(width: int, height: int, max_w: int, max_h: int,
                   min_w: int, min_h: int) -> tuple[int, int]:
    """패드 크기를 최소/최대(작업 영역 반영) 안으로 제한한다."""
    return (
        max(min_w, min(max_w, int(width))),
        max(min_h, min(max_h, int(height))),
    )
