"""앱 안 업데이트(app/publisher_update.py) 자동 시험.

진짜 열쇠는 쓰지 않는다. 시험마다 임시 Ed25519 열쇠를 만들고, 네트워크·설치 파일 실행·실제 설치는 전부 가짜로 바꿔 끼운다.
기대값(어떤 입력을 거부해야 하는가)은 요구에서 적었고 시험 대상 코드로 계산하지 않았다.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import time
import urllib.error
from pathlib import Path

import pytest

pytest.importorskip("cryptography")
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402

from app import publisher_update as pu  # noqa: E402

NOW = 1_800_000_000
SOURCE = "a" * 40


@pytest.fixture(autouse=True)
def small_sizes(monkeypatch):
    monkeypatch.setattr(pu, "MIN_SIZE", 1024)
    monkeypatch.setattr(pu, "SPACE_MARGIN", 1024)


@pytest.fixture()
def key():
    return Ed25519PrivateKey.generate()


def pub(key) -> str:
    return key.public_key().public_bytes_raw().hex()


def make_setup(size=4096, fill=b"x") -> bytes:
    return b"MZ" + fill * (size - 2)


def body_for(data: bytes, version="1.2.0", **over):
    body = {"schema": 1, "product": pu.PRODUCT, "version": version, "issued": NOW, "expires": NOW + 7 * 86400,
            "size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "source": SOURCE}
    body.update(over)
    return body


def signed(body, key) -> bytes:
    return pu.sign_manifest(body, key)


class FakeResponse(io.BytesIO):
    def __init__(self, data: bytes, url="https://github.com/x", fail_after=None):
        super().__init__(data)
        self._url, self._fail_after, self._served = url, fail_after, 0

    def geturl(self):
        return self._url

    def read(self, n=-1):
        if self._fail_after is not None and self._served >= self._fail_after:
            raise ConnectionResetError("connection dropped")
        chunk = super().read(n)
        self._served += len(chunk)
        return chunk


class Net:
    """주소 → 내용. 열린 주소를 전부 기록해 '공식 주소 둘만 열었는가'를 확인한다."""

    def __init__(self, routes, **kw):
        self.routes, self.opened, self.kw = routes, [], kw

    def __call__(self, url, timeout=15.0):
        self.opened.append(url)
        if url not in self.routes:
            raise pu.UpdateError("no_channel", url)
        value = self.routes[url]
        if isinstance(value, Exception):
            raise value
        return FakeResponse(value, **self.kw)


def updater(tmp_path, key, net, current="1.1.0", **kw):
    return pu.PublisherUpdater(current, tmp_path / "publisher", open_url=net, public_key=pub(key), **kw)


def release_for(data, key, **over):
    return pu.verify_manifest(signed(body_for(data, **over), key), "1.1.0", public_key=pub(key), now=NOW)


# ------------------------------------------------------------ 서명·필드

def test_good_manifest_is_accepted(key):
    data = make_setup()
    rel = release_for(data, key)
    assert rel.version == "1.2.0" and rel.size == len(data) and rel.sha256 == hashlib.sha256(data).hexdigest()
    assert rel.name == "SsakKimchiWindowSplit-Setup.exe"
    assert rel.url == "https://github.com/gyqls051-arch/ssakssak-window-split/releases/download/v1.2.0/SsakKimchiWindowSplit-Setup.exe"


@pytest.mark.parametrize("field,value", [
    ("version", "9.9.9"), ("size", 5000), ("sha256", "b" * 64), ("source", "c" * 40), ("expires", NOW + 86400),
])
def test_edited_payload_after_signing_is_rejected(key, field, value):
    data = make_setup()
    env = json.loads(signed(body_for(data), key))
    env["payload"][field] = value
    with pytest.raises(pu.VerifyError) as exc:
        pu.verify_manifest(pu.canonical(env), "1.1.0", public_key=pub(key), now=NOW)
    assert exc.value.code == "bad_signature"


def test_manifest_signed_by_another_key_is_rejected(key):
    other = Ed25519PrivateKey.generate()
    with pytest.raises(pu.VerifyError) as exc:
        pu.verify_manifest(signed(body_for(make_setup()), other), "1.1.0", public_key=pub(key), now=NOW)
    assert exc.value.code == "bad_signature"


def test_garbled_signature_text_is_rejected(key):
    env = json.loads(signed(body_for(make_setup()), key))
    env["signature"] = "!!not-base64!!"
    with pytest.raises(pu.VerifyError) as exc:
        pu.verify_manifest(pu.canonical(env), "1.1.0", public_key=pub(key), now=NOW)
    assert exc.value.code == "bad_manifest"


def test_extra_missing_or_duplicate_fields_are_rejected(key):
    data = make_setup()
    extra = signed(body_for(data, url="https://evil.example/x.exe"), key)  # 서명은 맞지만 주소 칸은 허용하지 않는다
    with pytest.raises(pu.VerifyError):
        pu.verify_manifest(extra, "1.1.0", public_key=pub(key), now=NOW)
    body = body_for(data)
    del body["source"]
    with pytest.raises(pu.VerifyError):
        pu.verify_manifest(signed(body, key), "1.1.0", public_key=pub(key), now=NOW)
    good = signed(body_for(data), key).decode()
    dup = good.replace('{"payload"', '{"payload":{},"payload"', 1).encode()
    with pytest.raises(pu.VerifyError):
        pu.verify_manifest(dup, "1.1.0", public_key=pub(key), now=NOW)


def test_wrong_product_and_schema_are_rejected(key):
    data = make_setup()
    for over in ({"product": "SsakSsakKimchiDownloader"}, {"schema": 2}, {"schema": True}):
        with pytest.raises(pu.VerifyError):
            pu.verify_manifest(signed(body_for(data, **over), key), "1.1.0", public_key=pub(key), now=NOW)


@pytest.mark.parametrize("issued,expires", [
    (NOW - 9 * 86400, NOW - 86400),        # 만료
    (NOW + 4000, NOW + 5 * 86400),         # 미래에 발급
    (NOW, NOW + 367 * 86400),              # 유효 기간이 1년(366일) 초과
    (NOW, NOW),                            # 이미 끝남
])
def test_expired_future_or_too_long_manifest_is_rejected(key, issued, expires):
    with pytest.raises(pu.VerifyError) as exc:
        pu.verify_manifest(signed(body_for(make_setup(), issued=issued, expires=expires), key), "1.1.0", public_key=pub(key), now=NOW)
    assert exc.value.code == "expired"


@pytest.mark.parametrize("version", ["1.1.0", "1.0.9", "0.9.0"])
def test_same_or_older_version_is_rejected(key, version):
    with pytest.raises(pu.VerifyError) as exc:
        pu.verify_manifest(signed(body_for(make_setup(), version=version), key), "1.1.0", public_key=pub(key), now=NOW)
    assert exc.value.code == "not_newer"


def test_replay_of_older_signed_manifest_is_rejected_after_newer_was_seen(key):
    data = make_setup()
    with pytest.raises(pu.VerifyError) as exc:
        pu.verify_manifest(signed(body_for(data, version="1.2.0"), key), "1.1.0", minimum="1.3.0", public_key=pub(key), now=NOW)
    assert exc.value.code == "replay"


@pytest.mark.parametrize("bad", ["1.2", "1.2.0.1", "v1.2.0", "1.2.0-beta", "01.2.0", "1.2.x", "", "1.2.0 ", "9999.0.0"])
def test_odd_version_strings_are_rejected(key, bad):
    with pytest.raises(pu.VerifyError):
        pu.verify_manifest(signed(body_for(make_setup(), version=bad), key), "1.1.0", public_key=pub(key), now=NOW)


@pytest.mark.parametrize("size", [0, 10, 1023, pu.MAX_SIZE + 1, -5, True, "4096", 4096.0])
def test_bad_sizes_are_rejected(key, size):
    with pytest.raises(pu.VerifyError):
        pu.verify_manifest(signed(body_for(make_setup(), size=size), key), "1.1.0", public_key=pub(key), now=NOW)


@pytest.mark.parametrize("digest", ["", "A" * 64, "a" * 63, "g" * 64, 5])
def test_bad_digest_text_is_rejected(key, digest):
    with pytest.raises(pu.VerifyError):
        pu.verify_manifest(signed(body_for(make_setup(), sha256=digest), key), "1.1.0", public_key=pub(key), now=NOW)


def test_oversized_manifest_is_rejected(key):
    with pytest.raises(pu.VerifyError):
        pu.verify_manifest(b"{" + b" " * pu.MANIFEST_LIMIT + b"}", "1.1.0", public_key=pub(key), now=NOW)


def test_empty_key_disables_the_feature_without_touching_the_network(tmp_path):
    net = Net({})
    up = pu.PublisherUpdater("1.1.0", tmp_path / "p", open_url=net, public_key="")
    assert up.enabled() is False
    with pytest.raises(pu.UpdateError) as exc:
        up.check()
    assert exc.value.code == "no_key" and net.opened == []
    assert pu.PUBLIC_KEY == ""  # 진짜 열쇠를 넣기 전까지는 꺼져 있어야 한다


# ------------------------------------------------------------ 확인·내려받기

def routes_for(data, key, **over):
    body = body_for(data, **over)
    rel = pu.VerifiedRelease(body["version"], body["size"], body["sha256"], b"", NOW)
    return rel, {pu.CHANNEL_URL: signed(body, key), rel.url: data}


def fresh_now(monkeypatch):
    monkeypatch.setattr(pu.time, "time", lambda: NOW)


def test_check_then_download_fetches_only_the_two_official_addresses(tmp_path, key, monkeypatch):
    fresh_now(monkeypatch)
    data = make_setup(8192)
    rel, routes = routes_for(data, key)
    net = Net(routes)
    up = updater(tmp_path, key, net)
    got = up.check()
    seen = []
    path = up.download(got, on_progress=lambda d, t: seen.append((d, t)))
    assert net.opened == [pu.CHANNEL_URL, rel.url]
    assert path.name == pu.ASSET_NAME and path.read_bytes() == data
    assert seen and seen[-1] == (len(data), len(data))
    assert up.state()["highest"] == "1.2.0"


def test_check_rejects_manifest_when_nothing_newer(tmp_path, key, monkeypatch):
    fresh_now(monkeypatch)
    data = make_setup()
    _rel, routes = routes_for(data, key, version="1.1.0")
    with pytest.raises(pu.UpdateError) as exc:
        updater(tmp_path, key, Net(routes)).check()
    assert exc.value.code == "not_newer"


def test_missing_channel_file_is_a_calm_error(tmp_path, key):
    net = Net({pu.CHANNEL_URL: pu.UpdateError("no_channel", "HTTP 404")})
    with pytest.raises(pu.UpdateError) as exc:
        updater(tmp_path, key, net).check()
    assert exc.value.code == "no_channel"


@pytest.mark.parametrize("mutate", [
    lambda d: d[:100] + b"Z" + d[101:],          # 같은 크기, 한 글자 변조
    lambda d: b"MZ" + bytes(len(d) - 2),         # 같은 크기, 전혀 다른 내용
])
def test_tampered_download_is_rejected_and_nothing_is_left_behind(tmp_path, key, monkeypatch, mutate):
    fresh_now(monkeypatch)
    data = make_setup(8192, fill=b"y")
    rel, routes = routes_for(data, key)
    routes[rel.url] = mutate(data)
    up = updater(tmp_path, key, Net(routes))
    release = up.check()
    with pytest.raises(pu.VerifyError) as exc:
        up.download(release)
    assert exc.value.code == "bad_digest"
    assert list((tmp_path / "publisher").glob("verified-*")) == []


@pytest.mark.parametrize("served", [lambda d: d[:-1], lambda d: d + b"!", lambda d: d[: len(d) // 2]])
def test_wrong_size_download_is_rejected(tmp_path, key, monkeypatch, served):
    fresh_now(monkeypatch)
    data = make_setup(8192)
    rel, routes = routes_for(data, key)
    routes[rel.url] = served(data)
    up = updater(tmp_path, key, Net(routes))
    release = up.check()
    with pytest.raises(pu.VerifyError) as exc:
        up.download(release)
    assert exc.value.code == "bad_size"
    assert list((tmp_path / "publisher").glob("verified-*")) == []


def test_download_that_is_not_a_program_file_is_rejected(tmp_path, key, monkeypatch):
    fresh_now(monkeypatch)
    data = b"NOT" + b"x" * 8189
    rel, routes = routes_for(data, key)
    up = updater(tmp_path, key, Net(routes))
    with pytest.raises(pu.VerifyError) as exc:
        up.download(up.check())
    assert exc.value.code == "bad_file"


def test_connection_dropped_midway_cleans_up_and_reports_offline(tmp_path, key, monkeypatch):
    fresh_now(monkeypatch)
    data = make_setup(1024 * 1024)
    rel, routes = routes_for(data, key)
    up = updater(tmp_path, key, Net(routes, fail_after=300 * 1024))
    release = up.check()
    with pytest.raises(pu.UpdateError) as exc:
        up.download(release)
    assert exc.value.code == "offline"
    assert list((tmp_path / "publisher").glob("verified-*")) == []


def test_cancel_stops_the_download_and_cleans_up(tmp_path, key, monkeypatch):
    fresh_now(monkeypatch)
    data = make_setup(1024 * 1024)
    rel, routes = routes_for(data, key)
    up = updater(tmp_path, key, Net(routes))
    release = up.check()
    calls = {"n": 0}

    def cancelled():
        calls["n"] += 1
        return calls["n"] > 2

    with pytest.raises(pu.UpdateError) as exc:
        up.download(release, cancelled=cancelled)
    assert exc.value.code == "cancelled"
    assert list((tmp_path / "publisher").glob("verified-*")) == []


def test_download_that_takes_too_long_is_stopped(tmp_path, key, monkeypatch):
    fresh_now(monkeypatch)
    data = make_setup(1024 * 1024)
    rel, routes = routes_for(data, key)
    up = updater(tmp_path, key, Net(routes))
    release = up.check()
    clock = iter(range(0, 10_000, 400))
    monkeypatch.setattr(pu.time, "monotonic", lambda: next(clock))
    with pytest.raises(pu.UpdateError) as exc:
        up.download(release)
    assert exc.value.code == "timeout"


def test_not_enough_disk_space_stops_before_downloading(tmp_path, key, monkeypatch):
    fresh_now(monkeypatch)
    data = make_setup(8192)
    rel, routes = routes_for(data, key)
    net = Net(routes)
    up = updater(tmp_path, key, net, free_space=lambda _p: 100)
    release = up.check()
    with pytest.raises(pu.UpdateError) as exc:
        up.download(release)
    assert exc.value.code == "disk_full"
    assert net.opened == [pu.CHANNEL_URL]  # 설치 파일 주소는 열지도 않았다


def test_disk_space_includes_room_for_the_backup_copy(tmp_path, key, monkeypatch):
    fresh_now(monkeypatch)
    data = make_setup(8192)
    rel, routes = routes_for(data, key)
    install = tmp_path / "app"
    install.mkdir()
    (install / "big.bin").write_bytes(b"0" * 200_000)
    up = updater(tmp_path, key, Net(routes), free_space=lambda _p: len(data) + 50_000)
    release = up.check()
    with pytest.raises(pu.UpdateError) as exc:
        up.download(release, install_dir=install)
    assert exc.value.code == "disk_full"


def test_disk_fills_up_while_writing(tmp_path, key, monkeypatch):
    fresh_now(monkeypatch)
    data = make_setup(1024 * 1024)
    rel, routes = routes_for(data, key)
    up = updater(tmp_path, key, Net(routes))
    release = up.check()
    real_open = Path.open

    class Full(io.RawIOBase):
        def __init__(self, inner):
            self.inner = inner

        def write(self, b):
            raise OSError(28, "No space left on device")

        def __getattr__(self, name):
            return getattr(self.inner, name)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.inner.close()

    def patched(self, mode="r", *a, **k):
        f = real_open(self, mode, *a, **k)
        return Full(f) if "x" in mode and self.name == pu.ASSET_NAME else f

    monkeypatch.setattr(Path, "open", patched)
    with pytest.raises(pu.UpdateError) as exc:
        up.download(release)
    assert exc.value.code == "disk_full"
    monkeypatch.undo()
    assert list((tmp_path / "publisher").glob("verified-*")) == []


def test_previously_failed_version_is_not_tried_again_automatically(tmp_path, key, monkeypatch):
    fresh_now(monkeypatch)
    data = make_setup()
    _rel, routes = routes_for(data, key)
    up = updater(tmp_path, key, Net(routes))
    pu.atomic_json(tmp_path / "publisher" / "state.json", {"failed": "1.2.0", "highest": "1.2.0"})
    with pytest.raises(pu.UpdateError) as exc:
        up.check()
    assert exc.value.code == "failed_before"


# ------------------------------------------------------------ 다른 주소

@pytest.mark.parametrize("url", [
    "http://github.com/x", "https://evil.example/x.exe", "https://github.com.evil.example/x", "https://github.com@evil.example/x",
    "https://user:pw@github.com/x", "https://github.com:8443/x", "ftp://github.com/x", "https://raw.githubusercontent.com.evil/x",
    "file:///C:/x.exe", "https://github.com/x y", "https://githubusercontent.com/x", "", None, 5,
])
def test_only_official_addresses_pass(url):
    assert pu.is_official_url(url) is False


@pytest.mark.parametrize("url", [
    pu.CHANNEL_URL, "https://github.com/gyqls051-arch/ssakssak-window-split/releases/download/v1.2.0/SsakKimchiWindowSplit-Setup.exe",
    "https://objects.githubusercontent.com/abc", "https://release-assets.githubusercontent.com/abc",
])
def test_official_addresses_pass(url):
    assert pu.is_official_url(url) is True


def test_open_official_refuses_other_hosts_before_any_network_call(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("network used")

    monkeypatch.setattr(pu.urllib.request, "build_opener", boom)
    with pytest.raises(pu.UpdateError) as exc:
        pu.open_official("https://evil.example/SsakKimchiWindowSplit-Setup.exe")
    assert exc.value.code == "official_url"


def test_redirect_to_another_host_is_refused():
    handler = pu._OfficialRedirect()
    req = pu.urllib.request.Request("https://github.com/x")
    with pytest.raises(pu.UpdateError) as exc:
        handler.redirect_request(req, None, 302, "Found", {}, "https://evil.example/a.exe")
    assert exc.value.code == "official_url"
    ok = handler.redirect_request(req, None, 302, "Found", {}, "https://objects.githubusercontent.com/a")
    assert ok is not None


def test_http_errors_and_dead_network_become_calm_codes(monkeypatch):
    class Opener:
        def __init__(self, exc):
            self.exc = exc

        def open(self, *a, **k):
            raise self.exc

    for exc, code in ((urllib.error.HTTPError("u", 404, "nf", {}, None), "no_channel"),
                      (urllib.error.HTTPError("u", 500, "err", {}, None), "offline"),
                      (urllib.error.URLError("no dns"), "offline"), (TimeoutError(), "offline")):
        monkeypatch.setattr(pu.urllib.request, "build_opener", lambda *_a, e=exc: Opener(e))
        with pytest.raises(pu.UpdateError) as got:
            pu.open_official(pu.CHANNEL_URL)
        assert got.value.code == code


def test_asset_name_is_fixed(tmp_path, key):
    data = make_setup()
    rel = release_for(data, key)
    other = tmp_path / "renamed.exe"
    other.write_bytes(data)
    with pytest.raises(pu.VerifyError):
        pu.verify_file(other, rel)


# ------------------------------------------------------------ 설치 준비(확인한 파일 = 실행하는 파일)

def make_install(tmp_path, files=None):
    install = tmp_path / "Programs" / "WindowSplit"
    (install / "_internal").mkdir(parents=True)
    (install / pu.EXE_NAME).write_bytes(b"MZold-exe")
    (install / "unins000.exe").write_bytes(b"MZunins")
    (install / "unins000.dat").write_bytes(b"dat")
    (install / "_internal" / "core.dll").write_bytes(b"old-dll")
    for name, content in (files or {}).items():
        (install / name).write_bytes(content)
    return install


class FakeProc:
    def __init__(self, ready_path=None, dead=False):
        self.ready_path, self.dead, self.terminated = ready_path, dead, False

    def poll(self):
        return 1 if self.dead else None

    def terminate(self):
        self.terminated = True


def prepared(tmp_path, key, monkeypatch, current="1.1.0"):
    fresh_now(monkeypatch)
    data = make_setup(8192)
    rel, routes = routes_for(data, key)
    up = updater(tmp_path, key, Net(routes), current=current)
    release = up.check()
    setup = up.download(release)
    return up, release, setup, make_install(tmp_path)


def test_launch_helper_backs_up_the_install_and_runs_the_helper_from_the_copy(tmp_path, key, monkeypatch):
    up, release, setup, install = prepared(tmp_path, key, monkeypatch)
    launched = {}

    def popen(args, **kw):
        launched["args"] = args
        (setup.parent / "ready").write_text("ready")
        return FakeProc()

    up.launch_helper(setup, release, install / pu.EXE_NAME, minimized=True, popen=popen)
    backup = setup.parent / "previous"
    assert (backup / pu.EXE_NAME).read_bytes() == b"MZold-exe" and (backup / "_internal" / "core.dll").read_bytes() == b"old-dll"
    assert (backup / "unins000.dat").exists()
    assert launched["args"][0] == str(backup / pu.EXE_NAME) and launched["args"][1] == "--apply-publisher-update"
    ticket = json.loads((setup.parent / "ticket.json").read_text())
    assert ticket["install"] == str(install.resolve()) and ticket["parent"] == os.getpid() and ticket["minimized"] is True
    assert pu.verify_manifest(pu.canonical(ticket["manifest"]), "1.1.0", public_key=pub(key), now=NOW).version == "1.2.0"


def test_file_swapped_after_download_is_caught_before_the_helper_starts(tmp_path, key, monkeypatch):
    up, release, setup, install = prepared(tmp_path, key, monkeypatch)
    setup.write_bytes(b"MZ" + b"E" * (release.size - 2))  # 같은 크기로 바꿔치기
    started = []
    with pytest.raises(pu.VerifyError) as exc:
        up.launch_helper(setup, release, install / pu.EXE_NAME, popen=lambda *a, **k: started.append(1))
    assert exc.value.code == "bad_digest" and started == []
    assert not (setup.parent / "previous").exists()


def test_manifest_that_expired_while_waiting_is_rechecked(tmp_path, key, monkeypatch):
    up, release, setup, install = prepared(tmp_path, key, monkeypatch)
    monkeypatch.setattr(pu.time, "time", lambda: NOW + 9 * 86400)
    with pytest.raises(pu.VerifyError) as exc:
        up.launch_helper(setup, release, install / pu.EXE_NAME, popen=lambda *a, **k: FakeProc())
    assert exc.value.code == "expired"


def test_no_room_for_the_backup_keeps_the_app_running(tmp_path, key, monkeypatch):
    up, release, setup, install = prepared(tmp_path, key, monkeypatch)
    up._free_space = lambda _p: 10
    started = []
    with pytest.raises(pu.UpdateError) as exc:
        up.launch_helper(setup, release, install / pu.EXE_NAME, popen=lambda *a, **k: started.append(1))
    assert exc.value.code == "disk_full" and started == []


def test_helper_that_never_gets_ready_is_stopped(tmp_path, key, monkeypatch):
    up, release, setup, install = prepared(tmp_path, key, monkeypatch)
    proc = FakeProc()
    clock = iter([0.0, 1.0, 30.0, 31.0])
    monkeypatch.setattr(pu.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(pu.time, "sleep", lambda _s: None)
    with pytest.raises(pu.UpdateError) as exc:
        up.launch_helper(setup, release, install / pu.EXE_NAME, popen=lambda *a, **k: proc)
    assert exc.value.code == "helper" and proc.terminated


def test_helper_that_dies_at_start_is_reported(tmp_path, key, monkeypatch):
    up, release, setup, install = prepared(tmp_path, key, monkeypatch)
    with pytest.raises(pu.UpdateError) as exc:
        up.launch_helper(setup, release, install / pu.EXE_NAME, popen=lambda *a, **k: FakeProc(dead=True))
    assert exc.value.code == "helper"


def test_only_the_real_app_exe_can_be_the_install_target(tmp_path, key, monkeypatch):
    up, release, setup, install = prepared(tmp_path, key, monkeypatch)
    other = install / "other.exe"
    other.write_bytes(b"MZ")
    with pytest.raises(pu.UpdateError) as exc:
        up.launch_helper(setup, release, other, popen=lambda *a, **k: FakeProc())
    assert exc.value.code == "unsafe_install"


# ------------------------------------------------------------ 도우미(설치·검사·되돌리기)

class Hooks(pu.ApplyHooks):
    """진짜 설치·프로세스 없이 도우미의 순서만 본다. 새 앱을 켜 보는 단계도 가짜로 바꾼다(started: 새 앱이 정상으로 켜졌는가)."""

    def __init__(self, install, new_files=None, setup_code=0, probe_ok=True, version="1.2.0", parent_ok=True, started=True,
                 relaunch_fails=False):
        self.log = []
        self.install, self.new_files = install, new_files or {}
        self.setup_code, self.probe_ok, self.version, self.parent_ok = setup_code, probe_ok, version, parent_ok
        self.started, self.relaunch_fails = started, relaunch_fails

    def self_check(self, directory):
        self.log.append("self_check")

    def wait_parent(self, ticket, ticket_path, exe):
        self.log.append("wait")
        if not self.parent_ok:
            raise pu.UpdateError("helper", "parent still running")

    def run_setup(self, setup, install, log):
        self.log.append("setup")
        for name, content in self.new_files.items():
            (install / name).write_bytes(content)
        if self.setup_code:
            (install / "half-written.tmp").write_bytes(b"junk")
        return self.setup_code

    def probe(self, exe, health, env):
        self.log.append("probe")
        if self.probe_ok:
            pu.atomic_json(health, {"version": self.version, "ok": True})
            return 0
        return 3

    def relaunch(self, exe, minimized, env, ack=None):
        self.log.append(("relaunch", minimized, bool(ack)))
        if self.relaunch_fails and ack:
            raise OSError("cannot start")
        return FakeProc()

    def wait_ack(self, process, ack, version):
        self.log.append("wait_ack")
        return self.started

    def stop(self, process):
        self.log.append("stop")
        process.terminated = True


def staged(tmp_path, key, monkeypatch, minimized=False):
    up, release, setup, install = prepared(tmp_path, key, monkeypatch)
    up.launch_helper(setup, release, install / pu.EXE_NAME, minimized=minimized,
                     popen=lambda *a, **k: (setup.parent / "ready").write_text("r") or FakeProc())
    return up, release, setup, install, setup.parent / "ticket.json"


def apply(ticket, key, hooks, current="1.1.0"):
    return pu.apply_ticket(ticket, public_key=pub(key), hooks=hooks, current=current)


def read_state_file(tmp_path):
    return json.loads((tmp_path / "publisher" / "state.json").read_text())


def test_helper_installs_probes_starts_the_new_app_and_waits_for_its_signal(tmp_path, key, monkeypatch):
    _up, _rel, setup, install, ticket = staged(tmp_path, key, monkeypatch, minimized=True)
    hooks = Hooks(install, new_files={pu.EXE_NAME: b"MZnew-exe"})
    assert apply(ticket, key, hooks) == "installed"
    assert hooks.log == ["self_check", "wait", "setup", "probe", ("relaunch", True, True), "wait_ack"]
    assert (install / pu.EXE_NAME).read_bytes() == b"MZnew-exe"
    state = read_state_file(tmp_path)
    assert state["installed"] == "1.2.0" and state["highest"] == "1.2.0" and "failed" not in state


@pytest.mark.parametrize("kw", [{"setup_code": 5}, {"probe_ok": False}, {"version": "1.1.0"}, {"started": False}, {"relaunch_fails": True}])
def test_failed_install_probe_or_first_start_restores_the_old_app_and_relaunches_it(tmp_path, key, monkeypatch, kw):
    _up, _rel, setup, install, ticket = staged(tmp_path, key, monkeypatch)
    hooks = Hooks(install, new_files={pu.EXE_NAME: b"MZBROKEN", "extra-new.dll": b"x"}, **kw)
    assert apply(ticket, key, hooks) == "rolled_back"
    assert (install / pu.EXE_NAME).read_bytes() == b"MZold-exe"
    assert (install / "_internal" / "core.dll").read_bytes() == b"old-dll"
    assert not (install / "half-written.tmp").exists() and not (install / "extra-new.dll").exists()
    assert (install / "unins000.dat").exists()
    assert hooks.log[-1] == ("relaunch", False, False)  # 이전 앱은 '정상 시작 신호' 없이 그냥 켠다
    state = read_state_file(tmp_path)
    assert state["failed"] == "1.2.0" and "installed" not in state and state["notice"] == "failed"


def test_new_app_that_hangs_is_stopped_before_the_old_one_is_restored(tmp_path, key, monkeypatch):
    _up, _rel, setup, install, ticket = staged(tmp_path, key, monkeypatch)
    hooks = Hooks(install, new_files={pu.EXE_NAME: b"MZhang"}, started=False)
    assert apply(ticket, key, hooks) == "rolled_back"
    assert hooks.log.index("stop") < len(hooks.log) - 1 and hooks.log.index("wait_ack") < hooks.log.index("stop")


def test_installer_file_swapped_between_download_and_helper_is_not_run_and_the_install_is_left_alone(tmp_path, key, monkeypatch):
    _up, release, setup, install, ticket = staged(tmp_path, key, monkeypatch)
    setup.write_bytes(b"MZ" + b"E" * (release.size - 2))
    hooks = Hooks(install, new_files={pu.EXE_NAME: b"MZevil"})
    assert apply(ticket, key, hooks) == "unchanged"
    assert "setup" not in hooks.log
    assert (install / pu.EXE_NAME).read_bytes() == b"MZold-exe"
    assert hooks.log[-1] == ("relaunch", False, False)
    assert "failed" not in read_state_file(tmp_path)  # 설치를 시작하지 않았으니 이 버전을 실패로 적지 않는다


def test_helper_does_nothing_while_the_app_is_still_running(tmp_path, key, monkeypatch):
    _up, _rel, setup, install, ticket = staged(tmp_path, key, monkeypatch)
    hooks = Hooks(install, new_files={pu.EXE_NAME: b"MZnew"}, parent_ok=False)
    with pytest.raises(pu.UpdateError):
        apply(ticket, key, hooks)
    assert hooks.log == ["self_check", "wait"]
    assert (install / pu.EXE_NAME).read_bytes() == b"MZold-exe"


def test_ticket_with_edited_manifest_is_refused(tmp_path, key, monkeypatch):
    _up, _rel, setup, install, ticket = staged(tmp_path, key, monkeypatch)
    data = json.loads(ticket.read_text())
    data["manifest"]["payload"]["sha256"] = "b" * 64
    ticket.write_text(json.dumps(data))
    hooks = Hooks(install)
    with pytest.raises(pu.VerifyError):
        apply(ticket, key, hooks)
    assert hooks.log == []


def test_ticket_for_a_manifest_signed_by_someone_else_is_refused(tmp_path, key, monkeypatch):
    _up, _rel, setup, install, ticket = staged(tmp_path, key, monkeypatch)
    hooks = Hooks(install)
    with pytest.raises(pu.VerifyError):
        pu.apply_ticket(ticket, public_key=pub(Ed25519PrivateKey.generate()), hooks=hooks, current="1.1.0")
    assert hooks.log == []


# ------------------------------------------------------------ 검토 FAIL 재현: 백업이 확인되기 전에는 기존 exe 를 지우지 않는다

def listing_of(directory):
    return json.loads((directory / "backup.json").read_text())["files"]


@pytest.mark.parametrize("damage", ["missing_exe", "missing_dll", "changed_dll", "no_previous_folder", "no_listing", "extra_junk_listing"])
def test_damaged_or_missing_backup_means_nothing_is_installed_and_nothing_is_deleted(tmp_path, key, monkeypatch, damage):
    """검토 재현(review-restore.log): 복사본이 없을 때 예전 코드는 설치 폴더의 기존 exe 를 지웠다."""
    _up, _rel, setup, install, ticket = staged(tmp_path, key, monkeypatch)
    directory = setup.parent
    backup = directory / "previous"
    if damage == "missing_exe":
        (backup / pu.EXE_NAME).unlink()
    elif damage == "missing_dll":
        (backup / "_internal" / "core.dll").unlink()
    elif damage == "changed_dll":
        (backup / "_internal" / "core.dll").write_bytes(b"tampered")
    elif damage == "no_previous_folder":
        shutil.rmtree(backup)
    elif damage == "no_listing":
        (directory / "backup.json").unlink()
    else:
        (directory / "backup.json").write_text("{not json")
    before = {p.relative_to(install).as_posix(): p.read_bytes() for p in install.rglob("*") if p.is_file()}
    hooks = Hooks(install, new_files={pu.EXE_NAME: b"MZnew"})
    assert apply(ticket, key, hooks) == "unchanged"
    assert "setup" not in hooks.log
    after = {p.relative_to(install).as_posix(): p.read_bytes() for p in install.rglob("*") if p.is_file()}
    assert after == before  # 기존 exe 포함, 설치 폴더의 파일이 하나도 지워지거나 바뀌지 않았다
    assert hooks.log[-1] == ("relaunch", False, False)


def test_restore_refuses_a_backup_that_does_not_match_and_deletes_nothing(tmp_path, key, monkeypatch):
    """설치가 이미 진행된 뒤에 복사본이 깨진 걸 알게 돼도, 되돌리기는 설치 폴더의 파일을 지우지 않는다."""
    _up, _rel, setup, install, ticket = staged(tmp_path, key, monkeypatch)
    backup = setup.parent / "previous"

    class BreakBackupDuringSetup(Hooks):
        def run_setup(self, setup_file, install_dir, log):
            (backup / pu.EXE_NAME).write_bytes(b"MZ-corrupted-after-the-start-check")
            return super().run_setup(setup_file, install_dir, log)

    hooks = BreakBackupDuringSetup(install, new_files={pu.EXE_NAME: b"MZnew-exe", "new-only.dll": b"n"}, probe_ok=False)
    assert apply(ticket, key, hooks) == "restore_failed"
    assert (install / pu.EXE_NAME).read_bytes() == b"MZnew-exe"  # 지워지지 않고 그대로 남아 있다
    assert (install / "new-only.dll").exists() and (install / "_internal" / "core.dll").exists()
    assert read_state_file(tmp_path)["notice"] == "failed"


def test_restore_replaces_files_in_place_without_deleting_the_exe_first(tmp_path, key, monkeypatch):
    _up, _rel, setup, install, ticket = staged(tmp_path, key, monkeypatch)
    seen = []
    real_replace = pu.os.replace

    def spy(src, dst):
        seen.append((Path(dst).name, Path(dst).exists()))
        return real_replace(src, dst)

    monkeypatch.setattr(pu.os, "replace", spy)
    hooks = Hooks(install, new_files={pu.EXE_NAME: b"MZBAD"}, probe_ok=False)
    assert apply(ticket, key, hooks) == "rolled_back"
    assert (pu.EXE_NAME, True) in seen  # 실행 파일은 지워진 자리에 새로 복사된 게 아니라, 있는 파일 위에 바꿔치기됐다
    assert (install / pu.EXE_NAME).read_bytes() == b"MZold-exe"


def test_copy_that_differs_from_the_install_is_never_handed_to_the_helper(tmp_path, key, monkeypatch):
    """복사가 조용히 일부만 됐거나 바뀌면 도우미를 띄우지 않고 앱은 그대로 켜 둔다."""
    up, release, setup, install = prepared(tmp_path, key, monkeypatch)
    real_copytree = pu.shutil.copytree

    def lossy(src, dst, **kw):
        monkeypatch.setattr(pu.shutil, "copytree", real_copytree)  # 안쪽 폴더 복사는 진짜로 하고, 맨 위에서 한 번만 일부를 빠뜨린다
        real_copytree(src, dst, **kw)
        (Path(dst) / "_internal" / "core.dll").unlink()

    monkeypatch.setattr(pu.shutil, "copytree", lossy)
    started = []
    with pytest.raises(pu.UpdateError) as exc:
        up.launch_helper(setup, release, install / pu.EXE_NAME, popen=lambda *a, **k: started.append(1))
    assert exc.value.code == "backup_bad" and started == []
    assert not (setup.parent / "previous").exists()
    assert (install / pu.EXE_NAME).read_bytes() == b"MZold-exe"


# ------------------------------------------------------------ 검토 FAIL 재현: 도우미도 실행 직전 스스로 검증한다

def test_helper_trusts_its_own_version_not_the_one_written_in_the_ticket(tmp_path, key, monkeypatch):
    """표에 'current' 를 낮게 적어도(되돌리기 공격) 도우미는 자기 버전을 쓴다."""
    _up, _rel, setup, install, ticket = staged(tmp_path, key, monkeypatch)
    data = json.loads(ticket.read_text())
    data["current"] = "0.0.1"
    ticket.write_text(json.dumps(data))
    hooks = Hooks(install, new_files={pu.EXE_NAME: b"MZnew"})
    with pytest.raises(pu.VerifyError) as exc:
        apply(ticket, key, hooks, current="1.2.0")  # 도우미 자신이 이미 1.2.0 이면 1.2.0 서명은 새 버전이 아니다
    assert exc.value.code == "not_newer" and hooks.log == []


def test_helper_rejects_a_manifest_older_than_the_highest_version_already_seen(tmp_path, key, monkeypatch):
    _up, _rel, setup, install, ticket = staged(tmp_path, key, monkeypatch)
    state = read_state_file(tmp_path)
    state["highest"] = "1.5.0"
    (tmp_path / "publisher" / "state.json").write_text(json.dumps(state))
    hooks = Hooks(install, new_files={pu.EXE_NAME: b"MZnew"})
    with pytest.raises(pu.VerifyError) as exc:
        apply(ticket, key, hooks)
    assert exc.value.code == "replay" and hooks.log == []


def test_helper_refuses_to_run_when_the_cache_folder_was_swapped_for_a_junction(tmp_path, key, monkeypatch):
    _up, _rel, setup, install, ticket = staged(tmp_path, key, monkeypatch)
    hooks = Hooks(install, new_files={pu.EXE_NAME: b"MZnew"})
    monkeypatch.setattr(pu, "is_reparse", lambda p: Path(p).name.startswith("verified-"))
    with pytest.raises(pu.UpdateError) as exc:
        apply(ticket, key, hooks)
    assert exc.value.code == "unsafe_install" and hooks.log == []


def test_junction_inside_the_install_is_refused_before_anything_is_copied(tmp_path, key, monkeypatch):
    up, release, setup, install = prepared(tmp_path, key, monkeypatch)
    real = pu.is_reparse
    monkeypatch.setattr(pu, "is_reparse", lambda p: Path(p).name == "core.dll" or real(p))
    started = []
    with pytest.raises(pu.UpdateError) as exc:
        up.launch_helper(setup, release, install / pu.EXE_NAME, popen=lambda *a, **k: started.append(1))
    assert exc.value.code == "unsafe_install" and started == [] and not (setup.parent / "previous").exists()


def test_junction_inside_the_backup_stops_the_helper_before_setup_runs(tmp_path, key, monkeypatch):
    _up, _rel, setup, install, ticket = staged(tmp_path, key, monkeypatch)
    real = pu.is_reparse
    monkeypatch.setattr(pu, "is_reparse", lambda p: (Path(p).name == "core.dll" and "previous" in Path(p).parts) or real(p))
    hooks = Hooks(install, new_files={pu.EXE_NAME: b"MZnew"})
    assert apply(ticket, key, hooks) == "unchanged"
    assert "setup" not in hooks.log and (install / pu.EXE_NAME).read_bytes() == b"MZold-exe"


def test_helper_that_is_not_the_verified_copy_refuses_to_work(monkeypatch, tmp_path):
    monkeypatch.setattr(pu.sys, "frozen", True, raising=False)
    monkeypatch.setattr(pu.sys, "executable", str(tmp_path / "somewhere-else" / pu.EXE_NAME))
    with pytest.raises(pu.UpdateError) as exc:
        pu._self_check(tmp_path / "verified-x")
    assert exc.value.code == "helper"
    monkeypatch.setattr(pu.sys, "executable", str(tmp_path / "verified-x" / "previous" / pu.EXE_NAME))
    pu._self_check(tmp_path / "verified-x")


def test_install_volume_needs_room_too_when_it_is_a_different_disk(tmp_path, key, monkeypatch):
    up, release, setup, install = prepared(tmp_path, key, monkeypatch)
    monkeypatch.setattr(up, "_volume", lambda p: "c:" if str(p).startswith(str(tmp_path / "publisher")) else "d:")
    up._free_space = lambda p: 10**9 if str(p).startswith(str(tmp_path / "publisher")) else 10  # 설치 쪽 디스크만 가득 참
    started = []
    with pytest.raises(pu.UpdateError) as exc:
        up.launch_helper(setup, release, install / pu.EXE_NAME, popen=lambda *a, **k: started.append(1))
    assert exc.value.code == "disk_full" and started == []
    with pytest.raises(pu.UpdateError) as exc:
        up.ensure_space(release, install)
    assert exc.value.code == "disk_full"


# ------------------------------------------------------------ 캐시 정리

def test_cache_keeps_two_verified_folders_and_leaves_foreign_ones_alone(tmp_path, key, monkeypatch):
    fresh_now(monkeypatch)
    data = make_setup()
    _rel, routes = routes_for(data, key)
    up = updater(tmp_path, key, Net(routes))
    root = tmp_path / "publisher"
    for i in range(4):
        d = root / f"verified-{i}"
        d.mkdir(parents=True)
        (d / pu.ASSET_NAME).write_bytes(data)
        pu.atomic_json(d / "manifest.json", json.loads(signed(body_for(data), key)))
        os.utime(d, (NOW + i, NOW + i))
    foreign = root / "verified-foreign"
    foreign.mkdir()
    (foreign / "keep.txt").write_text("mine")
    up.prune_cache()
    left = sorted(p.name for p in root.glob("verified-*"))
    assert "verified-foreign" in left and len([n for n in left if n != "verified-foreign"]) == 2


def test_old_backups_are_dropped_after_the_update(tmp_path, key):
    root = tmp_path / "publisher"
    (root / "verified-1" / "previous" / "_internal").mkdir(parents=True)
    (root / "verified-1" / pu.ASSET_NAME).write_bytes(b"MZ")
    updater(tmp_path, key, Net({})).drop_old_backups()
    assert not (root / "verified-1" / "previous").exists() and (root / "verified-1" / pu.ASSET_NAME).exists()


# ------------------------------------------------------------ 진행 관리(중복 클릭·취소)

def collect():
    events = []
    return events, lambda state, info: events.append((state, info))


def test_session_runs_to_ready_and_hands_off(tmp_path, key, monkeypatch):
    fresh_now(monkeypatch)
    data = make_setup(8192)
    rel, routes = routes_for(data, key)
    up = updater(tmp_path, key, Net(routes))
    install = make_install(tmp_path)
    events, cb = collect()
    session = pu.UpdateSession(up, install / pu.EXE_NAME, cb, run_async=False)
    monkeypatch.setattr(up, "launch_helper", lambda *a, **k: None)
    assert session.start() is True
    assert [e[0] for e in events if e[0] != "downloading"] == ["checking", "ready"]
    assert session.start() is False  # 준비된 뒤 또 누르면 무시
    assert session.confirm_install() is True
    assert events[-1][0] == "handed_off" and session.confirm_install() is False


def test_double_click_while_downloading_starts_only_one_job(tmp_path, key, monkeypatch):
    fresh_now(monkeypatch)
    data = make_setup(8192)
    rel, routes = routes_for(data, key)
    net = Net(routes)
    up = updater(tmp_path, key, net)
    install = make_install(tmp_path)
    events, cb = collect()
    session = pu.UpdateSession(up, install / pu.EXE_NAME, cb, run_async=True)
    gate = __import__("threading").Event()
    real = up.download

    def slow(*a, **k):
        gate.wait(5)
        return real(*a, **k)

    up.download = slow
    assert session.start() is True
    results = [session.start() for _ in range(5)]
    gate.set()
    session._thread.join(5)
    assert results == [False] * 5
    assert net.opened.count(pu.CHANNEL_URL) == 1 and net.opened.count(rel.url) == 1


def test_session_cancel_leaves_no_files_and_allows_a_retry(tmp_path, key, monkeypatch):
    fresh_now(monkeypatch)
    data = make_setup(1024 * 1024)
    rel, routes = routes_for(data, key)
    up = updater(tmp_path, key, Net(routes))
    install = make_install(tmp_path)
    events, cb = collect()
    session = pu.UpdateSession(up, install / pu.EXE_NAME, cb, run_async=False)
    real = up.download

    def cancel_midway(release, cancelled, on_progress, install_dir):
        session.cancel()
        return real(release, cancelled=cancelled, on_progress=on_progress, install_dir=install_dir)

    up.download = cancel_midway
    session.start()
    assert events[-1][0] == "cancelled" and list((tmp_path / "publisher").glob("verified-*")) == []
    up.download = real
    assert session.start() is True and events[-1][0] == "ready"


def test_session_reports_easy_failure_text_and_stays_retryable(tmp_path, key, monkeypatch):
    fresh_now(monkeypatch)
    net = Net({pu.CHANNEL_URL: urllib.error.URLError("no dns")})
    up = updater(tmp_path, key, net)
    install = make_install(tmp_path)
    events, cb = collect()
    session = pu.UpdateSession(up, install / pu.EXE_NAME, cb, run_async=False)
    up.open_url = lambda url, timeout=15.0: (_ for _ in ()).throw(urllib.error.URLError("no dns"))
    session.start()
    state, info = events[-1]
    assert state == "failed" and info["code"] == "offline" and "인터넷" in info["message"]
    assert session.start() is True


def test_portable_or_dev_run_cannot_start_an_in_app_update(tmp_path, key):
    events, cb = collect()
    session = pu.UpdateSession(updater(tmp_path, key, Net({})), None, cb, run_async=False)
    session.start()
    assert events[-1][0] == "failed" and events[-1][1]["code"] == "not_installed"
    assert pu.installed_executable() is None  # 개발·시험 실행은 설치판이 아니다


def test_endless_download_is_cut_off_right_after_the_promised_size(tmp_path, key, monkeypatch):
    fresh_now(monkeypatch)
    data = make_setup(8192)
    rel, routes = routes_for(data, key)

    class Endless(FakeResponse):
        served_total = 0

        def read(self, n=-1):
            Endless.served_total += n
            return b"Z" * n

    class EndlessNet(Net):
        def __call__(self, url, timeout=15.0):
            self.opened.append(url)
            return Endless(b"") if url == rel.url else FakeResponse(self.routes[url])

    up = updater(tmp_path, key, EndlessNet(routes))
    release = up.check()
    with pytest.raises(pu.VerifyError) as exc:
        up.download(release)
    assert exc.value.code == "bad_size" and Endless.served_total <= len(data) + 512 * 1024
    assert list((tmp_path / "publisher").glob("verified-*")) == []


def test_empty_public_key_is_refused_by_the_manifest_check_itself(key):
    with pytest.raises(pu.VerifyError) as exc:
        pu.verify_manifest(signed(body_for(make_setup()), key), "1.1.0", public_key="", now=NOW)
    assert exc.value.code == "no_key"


# ------------------------------------------------------------ 검토 FAIL 재현: 취소와 '확인 끝' 이 겹쳐도 한쪽으로만 끝난다

def test_cancel_during_the_final_file_check_ends_cancelled_not_ready(tmp_path, key, monkeypatch):
    """검토 재현(review-cancel.log): 마지막 파일 확인 중에 취소하면 예전에는 ready 로 남아 창이 다시 시작을 거부했다."""
    fresh_now(monkeypatch)
    data = make_setup(8192)
    rel, routes = routes_for(data, key)
    up = updater(tmp_path, key, Net(routes))
    install = make_install(tmp_path)
    events, cb = collect()
    session = pu.UpdateSession(up, install / pu.EXE_NAME, cb, run_async=False)
    real = up.download

    def download_then_cancel_at_the_very_end(*a, **k):
        path = real(*a, **k)
        session.cancel()  # 받기·확인이 끝난 바로 그 순간에 사용자가 취소를 눌렀다
        return path

    up.download = download_then_cancel_at_the_very_end
    session.start()
    assert events[-1][0] == "cancelled" and session.state == "cancelled"
    assert not list((tmp_path / "publisher").glob("verified-*"))  # 받은 파일도 남기지 않는다
    up.download = real
    assert session.start() is True and session.state == "ready"  # 다시 시작할 수 있다


def test_cancel_after_ready_is_final_and_restartable(tmp_path, key, monkeypatch):
    fresh_now(monkeypatch)
    data = make_setup(8192)
    rel, routes = routes_for(data, key)
    up = updater(tmp_path, key, Net(routes))
    events, cb = collect()
    session = pu.UpdateSession(up, make_install(tmp_path) / pu.EXE_NAME, cb, run_async=False)
    session.start()
    session.cancel()
    assert session.state == "cancelled" and session.confirm_install() is False
    assert session.start() is True


def test_session_remembers_the_last_state_for_a_reopened_window(tmp_path, key, monkeypatch):
    fresh_now(monkeypatch)
    data = make_setup(8192)
    rel, routes = routes_for(data, key)
    up = updater(tmp_path, key, Net(routes))
    events, cb = collect()
    session = pu.UpdateSession(up, make_install(tmp_path) / pu.EXE_NAME, cb, run_async=False)
    session.start()
    assert session.state == "ready" and session.last_info == {"version": "1.2.0"}


def test_precheck_that_fails_keeps_the_session_ready_and_starts_no_helper(tmp_path, key, monkeypatch):
    fresh_now(monkeypatch)
    data = make_setup(8192)
    rel, routes = routes_for(data, key)
    up = updater(tmp_path, key, Net(routes))
    events, cb = collect()
    session = pu.UpdateSession(up, make_install(tmp_path) / pu.EXE_NAME, cb, run_async=False)
    launched = []
    up.launch_helper = lambda *a, **k: launched.append(1)
    session.start()
    assert session.confirm_install(precheck=lambda: False) is False
    assert launched == [] and session.state == "ready" and events[-1][0] == "blocked" and events[-1][1]["code"] == "save_failed"
    assert session.confirm_install(precheck=lambda: True) is True and launched == [1]


def test_abort_handoff_stops_the_waiting_helper_and_goes_back_to_ready(tmp_path, key, monkeypatch):
    fresh_now(monkeypatch)
    data = make_setup(8192)
    rel, routes = routes_for(data, key)
    up = updater(tmp_path, key, Net(routes))
    events, cb = collect()
    session = pu.UpdateSession(up, make_install(tmp_path) / pu.EXE_NAME, cb, run_async=False)
    proc = FakeProc()
    up.launch_helper = lambda *a, **k: proc
    session.start()
    session.confirm_install()
    assert events[-1][0] == "handed_off" and session.helper is proc
    session.abort_handoff()
    assert proc.terminated and session.state == "ready" and events[-1][0] == "blocked"


# ------------------------------------------------------------ 만료·파일 없음은 오류 대신 조용한 '다운로드 페이지 열기'

def test_probe_is_ok_only_when_the_signed_list_points_at_the_announced_version(tmp_path, key, monkeypatch):
    fresh_now(monkeypatch)
    data = make_setup(8192)
    _rel, routes = routes_for(data, key)
    up = updater(tmp_path, key, Net(routes))
    assert up.probe("1.2.0") == "ok"
    assert up.probe("1.3.0") == "not_ready"  # 안내는 1.3.0 인데 서명은 1.2.0
    assert up.probe() == "ok"


@pytest.mark.parametrize("routes_fn,code", [
    (lambda data, key: {}, "no_channel"),
    (lambda data, key: {pu.CHANNEL_URL: signed(body_for(data, issued=NOW - 400 * 86400, expires=NOW - 35 * 86400), key)}, "expired"),
    (lambda data, key: {pu.CHANNEL_URL: b"not json"}, "bad_manifest"),
    (lambda data, key: {pu.CHANNEL_URL: signed(body_for(data), Ed25519PrivateKey.generate())}, "bad_signature"),
    (lambda data, key: {pu.CHANNEL_URL: urllib.error.URLError("dns")}, "offline"),
])
def test_probe_never_raises_it_only_says_why_not(tmp_path, key, monkeypatch, routes_fn, code):
    fresh_now(monkeypatch)
    data = make_setup(8192)
    up = updater(tmp_path, key, Net(routes_fn(data, key)))
    assert up.probe("1.2.0") == code


def test_a_manifest_signed_for_a_year_is_accepted_for_a_year_and_not_a_day_longer(key):
    data = make_setup()
    issued = NOW
    year = 365 * 86400
    ok = pu.verify_manifest(signed(body_for(data, issued=issued, expires=issued + year), key), "1.1.0", public_key=pub(key), now=NOW + year - 60)
    assert ok.version == "1.2.0"
    with pytest.raises(pu.VerifyError) as exc:
        pu.verify_manifest(signed(body_for(data, issued=issued, expires=issued + year), key), "1.1.0", public_key=pub(key), now=NOW + year + 60)
    assert exc.value.code == "expired"


# ------------------------------------------------------------ 설치판 판별 (제거 프로그램 번호가 달라도 설치판)

@pytest.mark.parametrize("names,kind", [
    (["unins000.exe", "unins000.dat"], "installed"),
    (["unins001.exe", "unins001.dat"], "installed"),  # Inno 가 번호를 올려 둔 경우
    ([], "portable"),
    (["unins000.exe"], "portable"),  # .dat 짝이 없으면 설치판이 아니다
])
def test_install_kind_reads_the_uninstaller_pair_whatever_its_number(tmp_path, monkeypatch, names, kind):
    folder = tmp_path / "App"
    folder.mkdir()
    exe = folder / pu.EXE_NAME
    exe.write_bytes(b"MZ")
    for name in names:
        (folder / name).write_bytes(b"x")
    monkeypatch.setattr(pu.os, "name", "nt")
    monkeypatch.setattr(pu.sys, "frozen", True, raising=False)
    monkeypatch.setattr(pu.sys, "executable", str(exe))
    monkeypatch.setattr(pu, "TRIAL", False)
    assert pu.install_kind() == kind
    assert (pu.installed_executable() is not None) == (kind == "installed")


def test_trial_build_is_never_installed_kind(tmp_path, monkeypatch):
    monkeypatch.setattr(pu, "TRIAL", True)
    assert pu.install_kind() == "trial" and pu.installed_executable() is None


def test_app_specific_values_live_in_one_small_file():
    """다른 앱으로 옮길 때 새로 쓰는 파일은 update_product.py 하나뿐이고, 공용 파일에는 앱 이름이 박혀 있지 않다."""
    from app import update_product

    root = Path(pu.__file__).parent
    shared = (root / "publisher_update.py").read_text(encoding="utf-8")
    assert {"PRODUCT", "REPOSITORY", "ASSET_NAME", "EXE_NAME", "CHANNEL_URL", "PUBLIC_KEY"} <= set(vars(update_product))
    for literal in ("SsakKimchiWindowSplit", "ssakssak-window-split", "gyqls051-arch"):
        assert literal not in shared.replace("{PRODUCT}", ""), literal
    assert pu.PRODUCT == update_product.PRODUCT and pu.ASSET_NAME == update_product.ASSET_NAME
