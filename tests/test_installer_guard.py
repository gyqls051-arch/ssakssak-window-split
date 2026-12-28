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
    from app import update_product

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert update_product.install_kind() == "trial"  # 시험용 빌드는 설치판으로 취급하지 않아 앱 안 업데이트가 꺼진다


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


# ---------------------------------------------------------------- 설치 프로그램이 파일 교체를 맡는다 (FIX-2)

def _iss_text():
    return (ROOT / "installer.iss").read_text(encoding="utf-8")


def test_installer_does_not_delete_the_old_internal_folder_before_copying():
    """검토 재현(REVIEW-2): 설치 전에 _internal 을 지워서 도중에 실패하면 옛 앱도 새 앱도 못 켰다."""
    text = _iss_text()
    assert "[InstallDelete]" not in text
    assert not re.search(r'^\s*Type:\s*filesandordirs;\s*Name:\s*"\{app\}\\_internal"', text, re.M)
    assert "ssPostInstall" in text and "keep-list.txt" in text and "installer_owned_files.iss" in text
    assert "SweepStale" not in text and "DelTree" not in text and "RemoveDir(" not in text
    assert "#include \"installer_owned_files.iss\"" in text
    owned = (ROOT / "installer_owned_files.iss").read_text(encoding="utf-8-sig")
    for token in ("SSAK_PACKAGE_LIST_NAME", ".ssak-package-files.txt", "WriteOwnedManifest", "RemoveOwnedInstalledFiles", "SaveStringsToUTF8File", "LowerCase(GetSHA256OfFile(Full)) = Hash", "# ssak-owned-v1"):
        assert token in owned, token
    assert '#if !FileExists("dist\\SsakKimchiWindowSplit\\.ssak-package-files.txt")' in text  # 이 목록이 없으면 제거해도 앱 파일이 남는다
    assert '#if !FileExists("dist\\SsakKimchiWindowSplit\\keep-list.txt")' in text and "#error" in text  # 목록이 없으면 빌드가 실패한다


def test_installer_relaunches_the_app_after_an_in_app_update_and_keeps_the_start_menu_name():
    text = _iss_text()
    assert "{param:RELAUNCH|}" in text and "'--minimized'" in text
    run = text.split("[Run]", 1)[1].split("[Code]", 1)[0]
    assert "Check:" not in run and "--minimized" not in run  # [Run] 은 Inno 가 완료 표시보다 먼저 돌리므로 다시 켜기는 [Code] 가 한다
    step = text.split("procedure CurStepChanged", 1)[1]
    assert step.index("SaveStringToFile") < step.index("RelaunchApp();")  # 완료 표시를 쓴 다음에 앱을 켠다
    assert 'Name: "{autoprograms}\\{#MyAppName}"' in text  # 시작 메뉴 이름은 그대로
    assert "skipifsilent" in text  # 사용자가 직접 설치할 때의 '지금 실행'은 그대로


def test_keep_list_script_lists_every_file_under_internal(tmp_path):
    sys.path.insert(0, str(ROOT / "scripts"))
    import make_keep_list

    app = tmp_path / "SsakKimchiWindowSplit"
    (app / "_internal" / "PySide6" / "plugins").mkdir(parents=True)
    for i in range(make_keep_list.MIN_ENTRIES):
        (app / "_internal" / f"f{i}.dll").write_bytes(b"x")
    (app / "_internal" / "PySide6" / "plugins" / "Q.DLL").write_bytes(b"x")
    out = make_keep_list.make_keep_list(app)
    lines = out.read_text(encoding="utf-8").splitlines()
    assert out.name == "keep-list.txt" and "pyside6\\plugins\\q.dll" in lines and "f0.dll" in lines
    assert len(lines) == make_keep_list.MIN_ENTRIES + 1
    (app / "_internal" / "f0.dll").unlink()
    for i in range(1, make_keep_list.MIN_ENTRIES):
        (app / "_internal" / f"f{i}.dll").unlink()
    with pytest.raises(SystemExit):  # 거의 빈 결과로는 목록을 만들지 않는다(잘못 만든 목록으로 정리하지 않게)
        make_keep_list.make_keep_list(app)


def test_build_and_release_make_the_keep_list_before_compiling_the_installer():
    build = (ROOT / "scripts" / "build_setup.py").read_text(encoding="utf-8")
    assert build.index("make_keep_list.py") < build.index("run(iscc)")
    workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert workflow.index("make_keep_list.py") < workflow.index("ISCC.exe") and workflow.index("Package portable onedir ZIP") < workflow.index("make_keep_list.py")


def test_in_app_update_installer_waits_for_the_app_to_leave_before_the_mutex_check():
    """실제 조용한 설치 시험(FIX-2): 앱이 아직 떠 있으면 AppMutex 검사가 곧바로 취소로 끝났다. 앱 안 업데이트일 때만 최대 60초 기다린다."""
    text = _iss_text()
    body = text.split("function InitializeSetup", 1)[1].split("end;", 1)[0] + text.split("function InitializeSetup", 1)[1].split("procedure RelaunchApp", 1)[0]
    assert "AppMutex={#MyAppMutex}" in text and "CheckForMutexes('{#MyAppMutex}')" in body
    assert "{param:RELAUNCH|}" in body and "60000" in body


def test_installer_writes_the_completion_marker_only_at_the_very_end_and_clears_it_at_the_start():
    """REVIEW-3: 완료 표시는 모든 파일과 옛 파일 정리 뒤 맨 끝에만 쓰고, 설치를 시작할 때 지운다(반쯤 설치된 폴더에 옛 표시가 남지 않게)."""
    from app import update_product

    text = _iss_text()
    assert update_product.INSTALL_MARKER == "install-complete.txt" and "install-complete.txt" in text
    step = text.split("procedure CurStepChanged", 1)[1]
    assert step.index("ssInstall") < step.index("DeleteFile") < step.index("SaveStringToFile")
    assert "SweepStale" not in step
    assert "SaveStringToFile(ExpandConstant('{app}\\install-complete.txt'), '{#MyAppVersion}', False)" in step
    assert "[UninstallDelete]" not in text
    assert step.index("WriteOwnedManifest") > step.index("SaveStringToFile") and step.index("WriteOwnedManifest") < step.index("RelaunchApp();")
    files = text.split("[Files]", 1)[1].split("[Registry]", 1)[0]
    sources = [line for line in files.splitlines() if line.startswith("Source:")]
    assert len(sources) == 4 and all("uninsneveruninstall" in line for line in sources)


def test_installer_version_matches_the_app_version_so_the_marker_can_be_compared():
    from app import APP_VERSION

    assert f'#define MyAppVersion "{APP_VERSION}"' in _iss_text()


def test_setup_arguments_live_in_the_product_file_and_keep_the_error_window_visible():
    from app import update_product

    assert "/SUPPRESSMSGBOXES" not in update_product.SETUP_ARGS and "/SILENT" in update_product.SETUP_ARGS
    assert update_product.RELAUNCH_FLAG.format("normal") == "/RELAUNCH=normal"
    shared = (ROOT / "app" / "publisher_update.py").read_text(encoding="utf-8")
    for literal in ("/SILENT", "/SUPPRESSMSGBOXES", "/CLOSEAPPLICATIONS", "/RELAUNCH"):
        assert literal not in shared, literal

def test_install_path_guard_checks_reparse_points_and_foreign_folders():
    assert '#include "installer_path_guard.iss"' in _iss_text()
    guard = (ROOT / 'installer_path_guard.iss').read_text(encoding='utf-8-sig')
    for fn in ('PathChainHasReparse', 'TreeHasReparse', 'IsSystemDir', 'InstalledByUs', 'CheckInstallDir', 'NextButtonClick', 'PrepareToInstall'):
        assert f'function {fn}' in guard, fn
    for token in ('GetFileAttributesW', 'FILE_ATTRIBUTE_REPARSE_POINT', 'PathSame(', 'DirHasEntries', 'CheckInstallDir('):
        assert token in guard, token
    assert guard.count('CheckInstallDir(') >= 3  # 정의 + NextButtonClick + PrepareToInstall
