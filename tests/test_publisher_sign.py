"""서명 도구(scripts/publisher_sign.py) 시험. 진짜 열쇠는 만들지도 읽지도 않고 시험용 임시 열쇠만 쓴다."""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("cryptography")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import publisher_sign as ps  # noqa: E402
from app import publisher_update as pu  # noqa: E402

SOURCE = "b" * 40


@pytest.fixture(autouse=True)
def small(monkeypatch):
    monkeypatch.setattr(pu, "MIN_SIZE", 1024)


def setup_file(tmp_path, size=4096, name="SsakKimchiWindowSplit-Setup.exe"):
    path = tmp_path / name
    path.write_bytes(b"MZ" + b"q" * (size - 2))
    return path


def test_tool_output_is_accepted_by_the_app_check(tmp_path):
    key, pub = ps.new_keypair()
    setup = setup_file(tmp_path)
    manifest = ps.make_manifest(setup, "1.2.0", SOURCE, key, now=1_800_000_000)
    release = pu.verify_manifest(manifest, "1.1.0", public_key=pub, now=1_800_000_100)
    assert release.version == "1.2.0" and release.size == setup.stat().st_size
    pu.verify_file(setup, release)
    with pytest.raises(pu.VerifyError):  # 다른 열쇠로는 거부
        pu.verify_manifest(manifest, "1.1.0", public_key=ps.new_keypair()[1], now=1_800_000_100)


@pytest.mark.parametrize("version,source", [("1.2", SOURCE), ("1.2.0", "xyz"), ("1.2.0", "B" * 40), ("v1.2.0", SOURCE)])
def test_tool_refuses_odd_inputs(tmp_path, version, source):
    key, _ = ps.new_keypair()
    with pytest.raises((ValueError, pu.VerifyError)):
        ps.make_manifest(setup_file(tmp_path), version, source, key)


def test_tool_refuses_a_file_that_is_not_a_program(tmp_path):
    key, _ = ps.new_keypair()
    bad = tmp_path / "x.exe"
    bad.write_bytes(b"hello" * 1000)
    with pytest.raises(ValueError):
        ps.make_manifest(bad, "1.2.0", SOURCE, key)


def test_sign_command_reads_the_key_from_the_environment_and_writes_the_channel_file(tmp_path, monkeypatch, capsys):
    key, pub = ps.new_keypair()
    monkeypatch.setenv(ps.SECRET_NAME, ps.private_b64(key))
    out = tmp_path / "updates" / "stable.json"
    assert ps.main(["sign", "--setup", str(setup_file(tmp_path)), "--version", "1.2.0", "--source", SOURCE, "--out", str(out)]) == 0
    release = pu.verify_manifest(pu.canonical(json.loads(out.read_text())), "1.1.0", public_key=pub)
    assert release.version == "1.2.0"
    assert ps.private_b64(key) not in capsys.readouterr().out  # 개인키는 화면에 나오지 않는다


def test_keygen_fills_only_an_empty_public_key_and_never_prints_the_private_key(tmp_path, capsys):
    src = tmp_path / "publisher_update.py"
    src.write_text('X = 1\nPUBLIC_KEY = ""\nY = 2\n', encoding="utf-8")
    assert ps.main(["keygen", "--patch", str(src)]) == 0
    out = capsys.readouterr()
    filled = [line for line in src.read_text().splitlines() if line.startswith("PUBLIC_KEY")][0]
    pub = filled.split('"')[1]
    assert len(pub) == 64 and pub in out.out and "비밀" not in out.out
    assert ps.main(["keygen", "--patch", str(src)]) == 1  # 이미 채워져 있으면 덮어쓰지 않는다
    assert pub in src.read_text()


def test_dpapi_backup_is_not_plain_text(tmp_path, capsys):
    if sys.platform != "win32":
        pytest.skip("DPAPI 는 Windows 전용")
    backup = tmp_path / "ops" / "key.dpapi"
    src = tmp_path / "p.py"
    src.write_text('PUBLIC_KEY = ""\n')
    assert ps.main(["keygen", "--patch", str(src), "--backup", str(backup)]) == 0
    blob = backup.read_bytes()
    assert len(blob) > 40 and not any(len(part) == 44 and part.isascii() for part in blob.split(b"\x00"))


def test_workflow_signs_only_with_a_configured_secret_and_checks_the_release_hash():
    text = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "update-channel.yml").read_text(encoding="utf-8")
    assert "SSAK_SPLIT_UPDATE_KEY" in text and "skip" in text
    assert "sha256sum -c" in text and "SsakKimchiWindowSplit-Setup.exe" in text
    assert "echo $SSAK" not in text and "set -x" not in text  # 비밀값을 로그에 찍는 줄이 없다


def test_the_shipped_public_key_slot_is_empty_until_the_owner_fills_it():
    assert pu.PUBLIC_KEY == ""
