"""오래 둔 업데이트 안내에서 '지금 업데이트'를 눌러도, 받기는 누를 때 서명된 목록을 직접 다시 받아 확인하는지 본다(옛 확인 결과에 기대지 않는다)."""
import pytest

pytest.importorskip("cryptography")

from app import publisher_update as pu  # noqa: E402


class FakeUpdater:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.checks = []

    def check(self, expected=None):
        self.checks.append(expected)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class Release:
    size = 10
    version = "9.9.9"


def test_every_start_fetches_and_verifies_the_signed_list_again():
    events = []
    updater = FakeUpdater([pu.UpdateError("not_newer"), pu.UpdateError("cancelled")])
    session = pu.UpdateSession(updater, True, lambda state, info: events.append((state, info)), run_async=False)
    assert session.start("9.9.9") is True  # 서명된 목록이 아직 그 버전이 아니면 이유와 함께 멈춘다
    assert session.snapshot()[0] == "failed" and session.snapshot()[1]["code"] == "not_ready"
    assert session.start("9.9.9") is True  # 다시 누르면 처음부터 다시 받아 확인한다(이전 결과를 믿지 않는다)
    assert updater.checks == ["9.9.9", "9.9.9"]


def test_dialog_start_does_not_consult_a_cached_signed_result():
    import inspect
    from app.ui import dialogs
    source = inspect.getsource(dialogs.UpdateDialog)
    start = source.split("self._flow.start(self._latest)", 1)[0].rsplit("def ", 1)[1]
    assert "signed" not in start
