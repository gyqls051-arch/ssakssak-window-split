"""앱 안 업데이트의 Qt 쪽 연결: 일하는 스레드의 진행 신호를 화면 스레드로 넘긴다."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QObject, Signal

from app import APP_VERSION
from app import publisher_update as pu
from app.storage import default_config_dir


def in_app_update_available() -> bool:
    """공개키가 들어 있고 설치판으로 실행 중일 때만 '업데이트 받기'를 보인다(아니면 다운로드 페이지 열기)."""
    return bool(pu.PUBLIC_KEY) and pu.installed_executable() is not None


def update_cache_dir():
    """내려받은 설치 파일·서명 기록(state.json)을 두는 곳. 설정 폴더 안이라 설치·제거가 건드리지 않는다."""
    return default_config_dir() / "updates" / "publisher"


def default_updater() -> pu.PublisherUpdater:
    return pu.PublisherUpdater(APP_VERSION, update_cache_dir())


class UpdateFlow(QObject):
    """UpdateSession 하나를 감싼다. state_changed(state, info) 는 화면 스레드로 전달된다."""

    state_changed = Signal(str, dict)

    def __init__(self, updater: pu.PublisherUpdater | None = None, install_exe=None, parent: QObject | None = None, *, run_async: bool = True) -> None:
        super().__init__(parent)
        # 앱을 닫기 전에 해야 할 일(설정 저장 등). False 를 돌려주면 설치를 시작하지 않고 앱을 그대로 둔다.
        self.precheck: Callable[[], bool] | None = None
        self.updater = updater or default_updater()
        self.session = pu.UpdateSession(
            self.updater,
            pu.installed_executable() if install_exe is None else install_exe,
            self._emit,
            run_async=run_async,
        )

    def _emit(self, state: str, info: dict) -> None:
        self.state_changed.emit(state, dict(info))

    @property
    def state(self) -> str:
        return self.session.state

    @property
    def busy(self) -> bool:
        return self.session.state in pu.UpdateSession.BUSY

    def start(self) -> bool:
        return self.session.start()

    def cancel(self) -> None:
        self.session.cancel()

    @property
    def last_info(self) -> dict:
        return dict(self.session.last_info)

    def confirm_install(self, minimized: bool = False) -> bool:
        return self.session.confirm_install(minimized, self.precheck)

    def abort_handoff(self) -> None:
        self.session.abort_handoff("save_failed")
