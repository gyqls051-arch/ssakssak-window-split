"""설정 영속화·잠금 보호·단위 복구(M16), 경로·UNC·AUMID·권한·Qt환경 격리(M9/M10/m10), 뮤텍스(m11/M19), 계정 격리 테스트."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from unittest.mock import patch

import pytest

from app import MUTEX_NAME
from app.hotkeys import GlobalHotkeyManager, parse_hotkey_string
from app.models import AppConfig, NormRect, WindowRule
from app.storage import (
    is_safe_https_url,
    load_config,
    save_config,
    validate_aumid,
    validate_executable_path,
)
from app.switcher import build_clean_launch_env, safe_launch_executable
from app.win32_api import ERROR_ALREADY_EXISTS, NamedMutex


def test_config_roundtrip_and_korean_paths_and_empty_hotkeys(tmp_path: Path) -> None:
    cfg_path = tmp_path / "한글 폴더" / "config.json"
    cfg = AppConfig(theme="light", minimize_others_on_switch=True, popup_hotkey="")
    cfg.ensure_nine_slots()
    slot1 = cfg.get_slot(1)
    slot1.name = "편집 모드 (프리미어)"
    slot1.hotkey = ""  # m15: 빈 단축키 = 사용 안 함
    slot1.set_rules_for_topology(
        "2모니터",
        [
            WindowRule(
                app_label="프리미어 프로",
                exe_name="Adobe Premiere Pro.exe",
                exe_path="C:\\Program Files\\Adobe\\Adobe Premiere Pro.exe",
                rect=NormRect(0.0, 0.0, 0.5, 1.0),
            )
        ],
    )
    save_config(cfg, cfg_path)
    loaded = load_config(cfg_path)
    assert loaded.recovered_from_corrupt is False
    assert loaded.read_locked is False
    assert loaded.config.theme == "light"
    assert loaded.config.popup_hotkey == ""
    assert loaded.config.get_slot(1).hotkey == ""
    assert loaded.config.get_slot(2).hotkey == "Ctrl+Alt+2"
    assert loaded.config.minimize_others_on_switch is True
    assert loaded.config.get_slot(1).name == "편집 모드 (프리미어)"
    assert len(loaded.config.get_slot(1).rules_for_topology("2모니터")) == 1


def test_title_with_half_an_emoji_is_saved_and_read_back(tmp_path: Path) -> None:
    """이모지 중간에서 잘린 창 제목(짝 없는 서로게이트)이 있어도 설정이 저장되고 제목이 그대로 되읽힌다."""
    cfg_path = tmp_path / "config.json"
    cfg = AppConfig()
    title = "단체 채팅방 \ud83d"
    cfg.get_slot(1).set_rules_for_topology("1모니터", [WindowRule("메신저", "chat.exe", title_hint=title)])

    save_config(cfg, cfg_path)
    res = load_config(cfg_path)

    assert res.recovered_from_corrupt is False
    assert res.config.get_slot(1).rules_for_topology("1모니터")[0].title_hint == title
    assert [p.name for p in tmp_path.iterdir()] == ["config.json"]


def test_config_saved_with_a_bom_is_not_treated_as_corrupt(tmp_path: Path) -> None:
    """편집기가 앞에 BOM 을 붙여 저장한 설정도 그대로 읽고, 작업공간을 초기화하지 않는다."""
    cfg_path = tmp_path / "config.json"
    cfg = AppConfig()
    cfg.get_slot(1).set_rules_for_topology("1모니터", [WindowRule("메모장", "notepad.exe")])
    save_config(cfg, cfg_path)
    cfg_path.write_bytes(b"\xef\xbb\xbf" + cfg_path.read_bytes())

    res = load_config(cfg_path)

    assert res.recovered_from_corrupt is False
    assert res.config.get_slot(1).active_rule_count("1모니터") == 1
    assert [p.name for p in tmp_path.iterdir()] == ["config.json"]


@pytest.mark.parametrize(
    "text",
    ["[" * 200_000, '{"launch_timeout_sec": 1' + "0" * 400 + "}"],
    ids=["nesting", "number"],
)
def test_unreadable_numbers_and_nesting_recover_instead_of_crashing(tmp_path: Path, text: str) -> None:
    """괄호가 끝없이 겹치거나 수가 너무 커도 시작이 막히지 않고, 원본을 백업한 뒤 기본 설정으로 켜진다."""
    cfg_path = tmp_path / "config.json"
    cfg_path.write_text(text, encoding="utf-8")

    res = load_config(cfg_path)

    assert res.recovered_from_corrupt is True
    assert Path(res.backup_path).read_text(encoding="utf-8") == text


def test_layout_key_with_odd_digits_does_not_crash() -> None:
    slot = AppConfig().get_slot(1)
    slot.set_rules_for_topology("²모니터", [WindowRule("메모장", "notepad.exe")])
    assert slot.active_rule_count("2모니터") == 1


@pytest.mark.parametrize("busy_times, saved", [(2, True), (99, False)])
def test_save_waits_out_a_short_lock_but_reports_a_lasting_one(tmp_path: Path, busy_times: int, saved: bool) -> None:
    """백신이 설정 파일을 잠깐 잡고 있으면 다시 해서 저장하고, 계속 잠겨 있으면 원본을 두고 오류를 알린다."""
    cfg_path = tmp_path / "config.json"
    save_config(AppConfig(theme="light"), cfg_path)
    real_replace, calls = os.replace, []

    def _replace(src, dst) -> None:
        calls.append(src)
        if len(calls) <= busy_times:
            raise PermissionError(13, "in use")
        real_replace(src, dst)

    with patch("app.storage.os.replace", _replace), patch("app.storage.time.sleep"):
        if saved:
            save_config(AppConfig(theme="dark"), cfg_path)
        else:
            with pytest.raises(PermissionError):
                save_config(AppConfig(theme="dark"), cfg_path)

    assert load_config(cfg_path).config.theme == ("dark" if saved else "light")
    assert [p.name for p in tmp_path.iterdir()] == ["config.json"]


def test_corrupt_config_creates_bak_and_recovers(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    cfg_path.write_text("{broken json!!!", encoding="utf-8")

    res = load_config(cfg_path)
    assert res.recovered_from_corrupt is True
    assert res.save_locked is False
    assert res.backup_path != ""
    assert Path(res.backup_path).exists()
    assert Path(res.backup_path).read_text(encoding="utf-8") == "{broken json!!!"
    assert len(res.config.slots) == 9

    res2 = load_config(cfg_path)
    assert res2.recovered_from_corrupt is False


def test_m16_transient_oserror_does_not_overwrite_config(tmp_path: Path) -> None:
    """M16: PermissionError(백신/동기화 잠금) 시 기존 config.json을 절대 덮어쓰지 않고 save_locked=True 반환."""
    cfg_path = tmp_path / "config.json"
    original = '{"theme":"light","slots":[{"slot_id":1,"name":"중요 슬롯"}]}'
    cfg_path.write_text(original, encoding="utf-8")

    with patch.object(Path, "read_text", side_effect=PermissionError("locked by antivirus")):
        res = load_config(cfg_path, retries=2, retry_delay=0.0)

    assert res.read_locked is True
    assert res.save_locked is True
    assert res.recovered_from_corrupt is False
    assert cfg_path.read_text(encoding="utf-8") == original


def test_m16_corrupt_backup_failure_does_not_overwrite_config(tmp_path: Path) -> None:
    """M16: JSON 손상 시 .bak 백업이 실패하면 기존 파일을 덮어쓰지 않는다."""
    cfg_path = tmp_path / "config.json"
    cfg_path.write_text("{broken", encoding="utf-8")

    with patch.object(shutil, "copy2", side_effect=PermissionError("cannot backup")):
        res = load_config(cfg_path)

    assert res.recovered_from_corrupt is False
    assert res.save_locked is True
    assert cfg_path.read_text(encoding="utf-8") == "{broken"


def test_m16_partial_field_corruption_preserves_healthy_slots(tmp_path: Path) -> None:
    """M16: slot_id: null 같은 부분 필드 손상이 있어도 정상 슬롯과 규칙을 통째로 날리지 않는다."""
    cfg_path = tmp_path / "config.json"
    data = {
        "theme": "dark",
        "slots": [
            {"slot_id": None, "name": "복구된 1번"},
            {
                "slot_id": 2,
                "name": "정상 개발 모드",
                "layouts_by_topology": {
                    "1모니터": [
                        {"app_label": "VS Code", "exe_name": "Code.exe", "rect": {"x": 0, "y": 0, "w": 0.5, "h": 1}},
                        "not-a-dict",
                    ]
                },
            },
        ],
    }
    cfg_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    res = load_config(cfg_path)
    assert res.recovered_from_corrupt is False
    assert res.save_locked is False
    # n10: 일부 손상된 규칙("not-a-dict")을 버리기 전에 .bak 백업이 먼저 생성되어야 함
    assert res.backup_path != ""
    assert Path(res.backup_path).exists()
    assert "not-a-dict" in Path(res.backup_path).read_text(encoding="utf-8")
    assert res.config.get_slot(1).name == "복구된 1번"
    assert res.config.get_slot(2).name == "정상 개발 모드"
    assert len(res.config.get_slot(2).rules_for_topology("1모니터")) == 1


def test_n10_clean_config_creates_no_backup_and_partial_backup_failure_locks_save(tmp_path: Path) -> None:
    """n10: 정상 설정 로드는 .bak를 만들지 않고, 부분 손상 시 백업 실패하면 save_locked=True로 유실 방지."""
    clean_path = tmp_path / "clean.json"
    cfg = AppConfig()
    cfg.ensure_nine_slots()
    save_config(cfg, clean_path)
    res_clean = load_config(clean_path)
    assert res_clean.backup_path == ""
    assert list(tmp_path.glob("clean.json*.bak")) == []

    partial_path = tmp_path / "partial.json"
    partial_path.write_text(
        json.dumps({"slots": [{"slot_id": 1, "layouts_by_topology": {"1모니터": ["broken-rule"]}}]}),
        encoding="utf-8",
    )
    with patch.object(shutil, "copy2", side_effect=PermissionError("no write")):
        res_fail = load_config(partial_path)
    assert res_fail.backup_path == ""
    assert res_fail.save_locked is True


def test_validate_executable_path_blocks_unsafe_and_unc_targets(tmp_path: Path) -> None:
    """m10: UNC(\\\\server\\...), \\\\?\\, 상대경로, .., .bat, 예약어 차단."""
    fake_exe = tmp_path / "sample.exe"
    fake_exe.write_bytes(b"MZ")
    fake_bat = tmp_path / "evil.bat"
    fake_bat.write_text("echo hi", encoding="utf-8")

    ok, _ = validate_executable_path(str(fake_exe))
    assert ok is True

    for bad in [
        "",
        "relative\\app.exe",
        str(tmp_path / ".." / "sample.exe"),
        str(fake_bat),
        "C:\\Windows\\CON.exe",
        str(tmp_path / "missing.exe"),
        f"{fake_exe}\x00.txt",
        r"\\localhost\C$\Windows\notepad.exe",
        r"//1.2.3.4/share/evil.exe",
        r"\\?\C:\Windows\notepad.exe",
        r"\\.\C:\Windows\notepad.exe",
    ]:
        ok_bad, msg = validate_executable_path(bad)
        assert ok_bad is False, f"should block: {bad}"
        assert msg != ""


def test_m9_aumid_validation_and_safe_launch() -> None:
    assert validate_aumid("Microsoft.WindowsCalculator_8wekyb3d8bbwe!App") is True
    assert validate_aumid("Claude_pzs8sxrjxfjjc!Claude") is True
    for bad in ["", "NoBangHere", "bad space!App", "evil&calc!App", "a..b!App", "a!b\x00"]:
        assert validate_aumid(bad) is False

    captured: dict = {}

    def _fake_popen(cmd, shell=True, env=None, cwd=None):
        captured["cmd"] = cmd
        captured["shell"] = shell
        captured["env"] = env
        captured["cwd"] = cwd
        return object()

    ok, err = safe_launch_executable(
        exe_path=r"C:\Program Files\WindowsApps\Claude_1.0_x64__abc\app\Claude.exe",
        aumid="Claude_abc!App",
        popen_factory=_fake_popen,
        is_elevated_fn=lambda: False,
    )
    assert ok is True, err
    assert captured["shell"] is False
    assert captured["cmd"][0].lower().endswith("explorer.exe")
    assert captured["cmd"][1] == r"shell:AppsFolder\Claude_abc!App"
    # n9: 스토어 앱/AUMID 실행 시 사용자 홈 폴더를 cwd로 지정
    assert captured["cwd"] == str(Path.home())


def test_m10_clean_launch_env_strips_qt_and_meipass() -> None:
    """M10: 자식 프로세스에 QT_PLUGIN_PATH/QML2_IMPORT_PATH/_MEIPASS가 새어 나가지 않는다."""
    base = {
        "QT_PLUGIN_PATH": r"C:\Temp\_MEI123\PySide6\plugins",
        "QML2_IMPORT_PATH": r"C:\Temp\_MEI123\PySide6\qml",
        "QT_QPA_PLATFORM_PLUGIN_PATH": r"C:\Temp\_MEI123\platforms",
        "PATH": r"C:\Temp\_MEI123;C:\Temp\_MEI123\PySide6;C:\Windows\System32",
        "USERPROFILE": r"C:\Users\Test",
    }
    cleaned = build_clean_launch_env(base_env=base, meipass=r"C:\Temp\_MEI123")
    assert "QT_PLUGIN_PATH" not in cleaned
    assert "QML2_IMPORT_PATH" not in cleaned
    assert "QT_QPA_PLATFORM_PLUGIN_PATH" not in cleaned
    assert "_MEI123" not in cleaned["PATH"]
    assert r"C:\Windows\System32" in cleaned["PATH"]


def test_safe_launch_enforces_shell_false_and_blocks_when_elevated(tmp_path: Path) -> None:
    """M19(1) & m10: shell=False 강제 및 관리자 권한 실행 시 자동 실행 차단."""
    fake_exe = tmp_path / "app with space.exe"
    fake_exe.write_bytes(b"MZ")
    captured: dict = {}

    def _fake_popen(cmd, shell=True, env=None, cwd=None):
        captured["cmd"] = cmd
        captured["shell"] = shell
        captured["env"] = env
        captured["cwd"] = cwd
        return object()

    ok, err = safe_launch_executable(
        str(fake_exe),
        popen_factory=_fake_popen,
        is_elevated_fn=lambda: False,
    )
    assert ok is True, err
    assert captured["shell"] is False
    assert captured["cmd"] == [str(fake_exe)]
    assert isinstance(captured["env"], dict)
    # n9: 일반 exe 실행 시 실행 파일 폴더를 cwd로 지정해 설치 폴더 잠김 방지
    assert captured["cwd"] == str(fake_exe.parent)

    # 관리자 권한 실행 중에는 자동 실행 차단
    ok_admin, err_admin = safe_launch_executable(
        str(fake_exe),
        popen_factory=_fake_popen,
        is_elevated_fn=lambda: True,
    )
    assert ok_admin is False
    assert "관리자 권한" in err_admin


def test_m19_single_instance_mutex_local_and_duplicate_detection() -> None:
    """m11 & M19(12): Local\\ 뮤텍스 사용 및 ERROR_ALREADY_EXISTS 시 False 반환."""
    assert MUTEX_NAME.startswith("Local\\")
    m = NamedMutex(MUTEX_NAME)
    with patch("app.win32_api._kernel32.CreateMutexW", return_value=12345), \
         patch("ctypes.get_last_error", return_value=ERROR_ALREADY_EXISTS):
        assert m.acquire() is False
        assert m.already_exists is True


def test_m19_hotkey_unregister_all_releases_every_registered_id() -> None:
    """M19(5): 종료 시 등록된 모든 전역 단축키를 UnregisterHotKey로 해제."""
    mgr = GlobalHotkeyManager()
    unregistered: list[int] = []
    with patch("app.win32_api._user32.RegisterHotKey", return_value=1), \
         patch("app.win32_api._user32.UnregisterHotKey", side_effect=lambda _h, hid: unregistered.append(hid) or 1):
        conflicts = mgr.reload({1: "Ctrl+Alt+1", 2: "Ctrl+Alt+2"}, "Ctrl+Alt+Space")
        assert conflicts == []
        mgr.unregister_all()
    assert set(unregistered) == {1, 2, 9001}


def test_https_only_url_validation() -> None:
    assert is_safe_https_url("https://www.offcut.dev/") is True
    assert is_safe_https_url("https://github.com/gyqls051-arch/ssakssak-window-split/releases") is True
    for bad in [
        "http://www.offcut.dev/",
        "javascript:alert(1)",
        "file:///C:/Windows/win.ini",
        "https://user:pass@example.com/",
        "https://example.com/a b",
        "https://example.com/\nfoo",
        "",
        None,
    ]:
        assert is_safe_https_url(bad) is False, f"should reject: {bad!r}"


def test_hotkey_parser() -> None:
    assert parse_hotkey_string("Ctrl+Alt+1") is not None
    assert parse_hotkey_string("Ctrl+Alt+Space") is not None
    assert parse_hotkey_string("Win+Shift+F5") is not None
    assert parse_hotkey_string("1") is None
    assert parse_hotkey_string("Ctrl+Alt+") is None
    assert parse_hotkey_string("Ctrl+Alt+InvalidKey") is None


def test_account_isolation_no_forbidden_personal_id() -> None:
    forbidden = "rlag" + "yqls051"
    project_root = Path(__file__).resolve().parent.parent
    for path in project_root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in {".git", "__pycache__", "build", "dist", ".venv"} for part in path.parts):
            continue
        if path.suffix.lower() in {".py", ".md", ".txt", ".json", ".yml", ".yaml", ".spec", ".iss"}:
            text = path.read_text(encoding="utf-8", errors="ignore")
            assert forbidden not in text.lower(), f"Forbidden identifier found in {path}"
