"""Default entry is the local page. --tui opens the Textual UI."""

from __future__ import annotations

import sys
from unittest.mock import MagicMock

import pytest


def _stub_native_deps() -> None:
    stubs = (
        "sounddevice",
        "faster_whisper",
        "ctranslate2",
        "av",
        "tokenizers",
        "edge_tts",
        "deep_translator",
        "groq",
        "uiautomation",
        "pycaw",
        "comtypes",
        "cv2",
        "mediapipe",
        "pyvirtualcam",
        "onnxruntime",
    )
    for name in stubs:
        sys.modules.setdefault(name, MagicMock())
    fw = sys.modules["faster_whisper"]
    if not hasattr(fw, "WhisperModel"):
        fw.WhisperModel = MagicMock()


@pytest.fixture(scope="module")
def main_mod():
    _stub_native_deps()
    import main as main_mod

    return main_mod


def test_page_is_the_default(main_mod, monkeypatch):
    monkeypatch.setattr(main_mod.cfg, "UI_MODE", "web")
    assert main_mod._resolved_ui_mode([]) == "web"
    assert main_mod._cli_wants_web([]) is True


def test_tui_flag_opens_textual(main_mod, monkeypatch):
    monkeypatch.setattr(main_mod.cfg, "UI_MODE", "web")
    assert main_mod._resolved_ui_mode(["--tui"]) == "tui"
    assert main_mod._resolved_ui_mode(["20261130_session", "--tui"]) == "tui"
    assert main_mod._cli_wants_web(["--tui"]) is False


def test_web_flag_overrides_a_tui_setting(main_mod, monkeypatch):
    monkeypatch.setattr(main_mod.cfg, "UI_MODE", "tui")
    assert main_mod._resolved_ui_mode(["--web"]) == "web"


def test_last_ui_flag_wins(main_mod, monkeypatch):
    monkeypatch.setattr(main_mod.cfg, "UI_MODE", "web")
    assert main_mod._resolved_ui_mode(["--web", "--tui"]) == "tui"
    assert main_mod._resolved_ui_mode(["--tui", "--web"]) == "web"


def test_ui_mode_env_still_selects_classic(main_mod, monkeypatch):
    monkeypatch.setattr(main_mod.cfg, "UI_MODE", "classic")
    assert main_mod._resolved_ui_mode([]) == "classic"


def test_help_documents_the_tui_flag(main_mod):
    import inspect

    source = inspect.getsource(main_mod._print_cli_help)
    assert "--tui" in source
    assert "--last" in source
    assert "This is the default." in source


def test_last_is_not_a_session_id(main_mod):
    assert main_mod._parse_cli_session_arg(["--last"]) is None
    assert main_mod._parse_cli_session_arg(["livelingo", "--last", "--tui"]) is None
    assert main_mod._cli_wants_last(["--last"]) is True
    assert main_mod._cli_wants_last(["--tui"]) is False


def test_explicit_session_wins_over_last(main_mod):
    assert main_mod._parse_cli_session_arg(["--last", "abc123"]) == "abc123"
    assert main_mod._cli_resume_target(["--last", "abc123"]) == "abc123"
    assert main_mod._cli_resume_target(["--session", "abc123", "--last"]) == "abc123"


def test_last_opens_the_session_last_used(main_mod, tmp_path, monkeypatch):
    monkeypatch.setattr(main_mod.db, "DB_PATH", str(tmp_path / "cli.db"))
    main_mod.db.init_db()
    main_mod.db.create_session("older", "Entrevista")
    main_mod.db.create_session("newer", "Nova")
    main_mod.db.mark_session_used("newer", when="2026-01-02 00:00:00")
    main_mod.db.mark_session_used("older", when="2026-06-01 00:00:00")
    assert main_mod._cli_resume_target(["--last"]) == "older"
    assert main_mod._cli_resume_target(["--last", "--web"]) == "older"
    assert main_mod._cli_resume_target([]) is None


def test_last_with_no_sessions_returns_none(main_mod, tmp_path, monkeypatch):
    monkeypatch.setattr(main_mod.db, "DB_PATH", str(tmp_path / "empty.db"))
    main_mod.db.init_db()
    assert main_mod._cli_resume_target(["--last"]) is None
