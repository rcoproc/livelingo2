"""Markdown export shared by the terminal and the web page."""

from __future__ import annotations

import config as cfg
from livelingo.session_export import SessionExportError, export_session_markdown


def test_export_writes_captions_voice_audio_and_synonyms(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cfg, "GROQ_API_KEY", "")

    class Pipe:
        translator = object()

        def get_full_transcript(self):
            return [
                (
                    1,
                    "hello there",
                    "olá",
                    "",
                    {
                        "source": "livecaptions",
                        "caption_source_lang": "en",
                        "caption_target_lang": "pt",
                    },
                ),
                (2, "bom dia", "good morning", "", {}),
            ]

        def get_synonyms(self):
            return [("fast", "rápido")]

        def get_audio_path_map(self):
            return {2: "audio/2.wav"}

    filename, body = export_session_markdown(Pipe(), "Entrevista Ruby", notes=False)
    written = (tmp_path / filename).read_text(encoding="utf-8")
    assert written == body
    assert body.startswith("# Entrevista Ruby\n")
    assert "### [LC 1] LiveCaptions (EN→BR) · entrada" in body
    assert "**Caption (EN):** hello there" in body
    assert "### [Chunk 2] LiveLingo VOZ" in body
    assert "**Áudio:** `audio/2.wav`" in body
    assert "### FAST" in body
    assert "rápido" in body
    assert "**Total de frases:** 2" in body
    assert "**LiveCaptions (entrada):** 1" in body
    assert "**Total de sinônimos consultados:** 1" in body
    assert "GROQ" not in body
    assert "API_KEY" not in body


def test_export_refuses_an_empty_session(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    class Pipe:
        def get_full_transcript(self):
            return []

    try:
        export_session_markdown(Pipe(), "Vazio", notes=False)
    except SessionExportError as exc:
        assert "Nenhuma frase" in str(exc)
    else:
        raise AssertionError("empty session should not export")
