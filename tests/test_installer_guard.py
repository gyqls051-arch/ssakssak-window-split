"""시험 설치가 실제로 쓰는 설치본을 건드리지 못하게 막는 장치 시험 (installer.iss · build_setup.py · 시험용 표식)."""

from __future__ import annotations

import importlib
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
ISS = (ROOT / "installer.iss").read_text(encoding="utf-8")
PUBLIC_ID = "8F54A3E1-9F67-4B8D-A90E-7D6C4A19E3B2"


def split_iss():
    head, rest = ISS.split("#ifdef TRIAL", 1)
    trial, public = rest.split("#else", 1)
    public = public.split("#endif", 1)[0]
    return trial, public


def defs(block):
    return dict(re.findall(r'#define (\w+) "([^"]*)"', block))


def test_public_app_id_lives_only_in_the_public_branch_and_is_unchanged():
    trial, public = split_iss()
    assert ISS.count(PUBLIC_ID) == 1 and PUBLIC_ID in public and PUBLIC_ID not in trial
    # AppId·공개 파일 이름·설치 폴더는 바뀌면 안 된다
    pub = defs(public)
    assert pub["MyAppIdValue"] == "{{" + PUBLIC_ID + "}"
    assert pub["MyOutputName"] == "SsakKimchiWindowSplit-Setup" and pub["MyAppDirName"] == "WindowSplit"
    assert pub["MyAppName"] == "싹싹창분할" and pub["MyRunValue"] == "SsakKimchiWindowSplit"


def test_trial_branch_differs_in_every_shared_name():
    trial, public = split_iss()
    t, p = defs(trial), defs(public)
    for key in ("MyAppName", "MyAppIdValue", "MyAppDirName", "MyAppMutex", "MyOutputName", "MyRunValue", "MyAppUserModelID"):
        assert t[key] != p[key], key
    assert "시험" in t["MyAppName"] and "TRIAL" in t["MyOutputName"]


def test_setup_section_uses_only_the_variables():
    setup = ISS.split("[Setup]", 1)[1].split("[Languages]", 1)[0]
    assert "AppId={#MyAppIdValue}" in setup and "AppMutex={#MyAppMutex}" in setup
    assert "OutputBaseFilename={#MyOutputName}" in setup and "{#MyAppDirName}" in setup
    assert "{{8F54" not in setup and "WindowSplit\n" not in setup


def test_trial_does_not_create_a_desktop_icon_by_default():
    assert re.search(r'#ifdef TRIAL\s*\nName: "desktopicon".*Flags: unchecked', ISS)


def test_one_start_menu_shortcut_only_and_it_has_the_search_word():
    icons = ISS.split("[Icons]", 1)[1].split("[Run]", 1)[0]
    lines = [l for l in icons.splitlines() if l.startswith("Name:")]
    assert len(lines) == 2 and sum("{autoprograms}" in l for l in lines) == 1  # 시작 메뉴 1 + 바탕화면 1
    assert all("창분할" in l for l in lines) and "{#MyAppName}" in lines[0]


def load_flavor(monkeypatch, flavor):
    flavor_file = ROOT / "app" / "_flavor.py"
    existed = flavor_file.exists()
    try:
        if flavor:
            flavor_file.write_text(f'FLAVOR = "{flavor}"\n', encoding="utf-8")
        for name in [n for n in sys.modules if n == "app" or n.startswith("app.")]:
            monkeypatch.delitem(sys.modules, name, raising=False)
        return importlib.import_module("app")
    finally:
        if not existed:
            flavor_file.unlink(missing_ok=True)


def test_release_flavor_keeps_every_public_name(monkeypatch):
    app = load_flavor(monkeypatch, None)
    assert app.TRIAL is False and app.APP_NAME == "싹싹창분할"
    assert app.MUTEX_NAME == "Local\\SsakKimchi_WindowSplit_SingleInstance_v1"
    assert app.APP_USER_MODEL_ID == "SsakKimchi.WindowSplit" and app.CONFIG_FOLDER_NAME == "WindowSplit"
    assert app.AUTOSTART_VALUE_NAME == "SsakKimchiWindowSplit" and app.IPC_SERVER_NAME == "SSAKKIMCHI_WINDOWSPLIT_IPC_v1"


def test_trial_flavor_shares_nothing_with_the_real_install(monkeypatch):
    real = load_flavor(monkeypatch, None)
    real_names = (real.MUTEX_NAME, real.IPC_SERVER_NAME, real.APP_USER_MODEL_ID, real.CONFIG_FOLDER_NAME, real.AUTOSTART_VALUE_NAME)
    trial = load_flavor(monkeypatch, "trial")
    trial_names = (trial.MUTEX_NAME, trial.IPC_SERVER_NAME, trial.APP_USER_MODEL_ID, trial.CONFIG_FOLDER_NAME, trial.AUTOSTART_VALUE_NAME)
    assert trial.TRIAL is True and "시험" in trial.APP_NAME
    assert all(a != b for a, b in zip(real_names, trial_names))
    # 시험용 이름은 설치 스크립트의 시험용 값과 같아야 한다(실행 잠금·바로가기 식별자·자동 실행 값)
    t = defs(split_iss()[0])
    assert t["MyAppMutex"].replace("\\\\", "\\") == trial.MUTEX_NAME
    assert t["MyAppUserModelID"] == trial.APP_USER_MODEL_ID and t["MyRunValue"] == trial.AUTOSTART_VALUE_NAME
    assert t["MyAppDirName"] == trial.CONFIG_FOLDER_NAME


def test_trial_build_never_updates_itself_from_the_public_release(monkeypatch):
    load_flavor(monkeypatch, "trial")
    from app import publisher_update as pu

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert pu.installed_executable() is None


def test_flavor_marker_is_not_tracked_and_a_public_build_refuses_a_leftover():
    assert "app/_flavor.py" in (ROOT / ".gitignore").read_text(encoding="utf-8")
    sys.path.insert(0, str(ROOT / "scripts"))
    import build_setup

    marker = ROOT / "app" / "_flavor.py"
    marker.write_text('FLAVOR = "trial"\n', encoding="utf-8")
    try:
        with pytest.raises(SystemExit) as exc:
            build_setup.check_release_allowed()
        assert "_flavor.py" in str(exc.value)
    finally:
        marker.unlink(missing_ok=True)


def test_public_build_refuses_a_commit_without_the_version_tag(monkeypatch):
    sys.path.insert(0, str(ROOT / "scripts"))
    import build_setup

    answers = {("status", "--porcelain"): "", ("rev-parse", "HEAD"): "a" * 40}
    monkeypatch.setattr(build_setup, "git", lambda *a: answers.get(a, "b" * 40))
    with pytest.raises(SystemExit) as exc:
        build_setup.check_release_allowed()
    assert "태그" in str(exc.value)
    monkeypatch.setattr(build_setup, "git", lambda *a: "" if a[0] == "status" else "c" * 40)
    answers2 = {("status", "--porcelain"): "M x"}
    monkeypatch.setattr(build_setup, "git", lambda *a: answers2.get(a, "c" * 40))
    with pytest.raises(SystemExit) as exc:
        build_setup.check_release_allowed()
    assert "커밋하지 않은" in str(exc.value)


def test_default_build_is_the_trial_one():
    text = (ROOT / "scripts" / "build_setup.py").read_text(encoding="utf-8")
    assert 'ap.add_argument("--release"' in text and 'iscc.insert(1, "/DTRIAL=1")' in text
    assert "if not args.release:" in text


def test_release_workflow_has_the_leftover_check_and_builds_without_trial():
    wf = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "app/_flavor.py" in wf and "/DTRIAL" not in wf


def test_public_build_cannot_reuse_a_leftover_dist_folder(monkeypatch):
    """검토 재현: --release --skip-pyinstaller 는 남아 있던 시험용 dist 를 공개 AppId 설치 파일에 담을 수 있었다."""
    sys.path.insert(0, str(ROOT / "scripts"))
    import build_setup

    called = []
    monkeypatch.setattr(build_setup, "check_release_allowed", lambda: called.append("checked"))
    monkeypatch.setattr(build_setup, "run", lambda *a, **k: called.append("ran"))
    with pytest.raises(SystemExit) as exc:
        build_setup.main(["--release", "--skip-pyinstaller"])
    assert "skip-pyinstaller" in str(exc.value) and called == []
