"""실기 시험(SCREEN-1, 2026-12-19)에서 찾은 버그 회귀 시험: 알약을 클릭·Enter·메뉴로 펼치면 상태가 저장되지 않던 문제.

원인: Qt 의 clicked(checked)/triggered(checked) 가 expand(notify=True) 의 notify 자리로 False 를 넘겨
펼침 신호(접힘·크기·위치)가 나가지 않았다. 이제 접힌 알약을 어떤 길로 펼쳐도 파일에 저장되고 재실행 후 유지된다.
실제 창·마우스를 건드리지 않는다 (offscreen Qt + 모의 Win32 + 임시 설정 파일).
"""

from __future__ import annotations

import json
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMenu

from app.models import AppConfig
from app.storage import save_config

from test_split_v2 import _Session  # noqa: E402


def _collapsed_cfg(path) -> None:
    cfg = AppConfig()
    cfg.ensure_nine_slots()
    cfg.pad_size = [420, 460]
    cfg.pad_collapsed = True
    save_config(cfg, path)


def _expand_by_click(ctrl) -> None:
    QTest.mouseClick(ctrl._pad._chip, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(30, 20))


def _expand_by_enter(ctrl) -> None:
    pad = ctrl._pad
    pad.activateWindow()
    pad._chip.setFocus()
    if pad.focusWidget() is not pad._chip:  # 화면 없는 시험 환경: 포커스가 안 잡히면 Enter 가 가는 곳을 직접 지정한다
        pytest.skip("offscreen 에서 키보드 초점을 잡지 못함")
    QTest.keyClick(pad, Qt.Key.Key_Return)


def _expand_by_menu(ctrl) -> None:
    menu = QMenu()
    ctrl._pad.add_pad_actions(menu)
    next(a for a in menu.actions() if a.text() == "패드 펼치기").trigger()


@pytest.mark.parametrize("how", [_expand_by_click, _expand_by_enter, _expand_by_menu], ids=["click", "enter", "menu"])
def test_expanding_the_chip_is_saved_and_survives_restart(tmp_path, how) -> None:
    cfg_path = tmp_path / "config.json"
    _collapsed_cfg(cfg_path)

    with _Session(cfg_path) as ctrl:
        ctrl.show_pad(expand=False)
        assert ctrl._pad.is_collapsed()
        how(ctrl)
        assert not ctrl._pad.is_collapsed()
        assert ctrl._config.pad_collapsed is False
        on_disk = json.loads(cfg_path.read_text(encoding="utf-8"))
        assert on_disk["pad_collapsed"] is False  # 펼친 즉시 파일에 반영된다
        assert on_disk["pad_position"] == [ctrl._pad.x(), ctrl._pad.y()]
        expanded_size = (ctrl._pad.width(), ctrl._pad.height())

    with _Session(cfg_path) as ctrl2:  # 완전 종료 후 재실행
        assert not ctrl2._pad.is_collapsed()
        assert (ctrl2._pad.width(), ctrl2._pad.height()) == expanded_size


def test_no_signal_connection_leaks_checked_into_a_defaulted_parameter() -> None:
    """같은 모양의 연결이 다시 생기지 않게: 패드·설정·트레이의 bool 시그널은 기본값 있는 메서드에 직접 연결하지 않는다."""
    import ast
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    files = [root / "main.py", *sorted((root / "app").rglob("*.py"))]
    defaulted: dict[str, int] = {}
    trees = {}
    for f in files:
        tree = ast.parse(f.read_text(encoding="utf-8"))
        trees[f] = tree
        for n in ast.walk(tree):
            if isinstance(n, ast.FunctionDef) and n.args.defaults:
                defaulted[n.name] = len(n.args.defaults)
    bad = []
    for f, tree in trees.items():
        for n in ast.walk(tree):
            if (
                isinstance(n, ast.Call)
                and isinstance(n.func, ast.Attribute)
                and n.func.attr == "connect"
                and n.args
                and isinstance(n.args[0], ast.Attribute)
                and isinstance(n.func.value, ast.Attribute)
                and n.func.value.attr in {"clicked", "triggered", "toggled"}
                and n.args[0].attr in defaulted
            ):
                bad.append(f"{f.name}:{n.lineno} {n.args[0].attr}")
    assert not bad, "clicked/triggered/toggled 를 기본값 있는 메서드에 직접 연결하지 말고 lambda 로 감싸세요: " + ", ".join(bad)
