"""LiveCaptions translation: failover + no silent English echo."""

from __future__ import annotations

import time
from types import SimpleNamespace
from unittest.mock import MagicMock


def test_build_caption_translator_uses_failover_when_llm():
    from livelingo.failover import FailoverTranslator
    from livelingo.livecaptions import build_caption_translator

    cfg = SimpleNamespace(
        TRANSLATION_ENGINE="llm",
        TRANSLATION_FALLBACK="google",
        GROQ_API_KEY="test-key",
        GROQ_MODEL="llama-3.1-8b-instant",
        LLM_TIMEOUT=5,
        LOW_LATENCY=False,
        SOURCE_LANG="en",
        TARGET_LANG="pt",
        CIRCUIT_FAIL_THRESHOLD=3,
        CIRCUIT_COOLDOWN_S=60,
        FAILOVER_MAX_RETRIES=1,
        FAILOVER_RETRY_SLEEP_S=0.01,
        FAILOVER_LOG=False,
    )
    tr = build_caption_translator(cfg, "en", "pt")
    assert isinstance(tr, FailoverTranslator)
    assert tr.secondary is not None


def test_translate_with_cache_flags_same_text_as_error():
    from livelingo.livecaptions import CaptionService

    cfg = SimpleNamespace(
        LIVE_CAPTIONS_SOURCE_LANG="en",
        LIVE_CAPTIONS_TARGET_LANG="pt",
        LIVE_CAPTIONS_INVERT_LANGS=True,
        SOURCE_LANG="pt",
        TARGET_LANG="en",
        TRANSLATION_ENGINE="google",
        TRANSLATION_FALLBACK="google",
        GROQ_API_KEY="",
        PHRASE_CACHE=False,
        PHRASE_CACHE_LOG=False,
        VERBOSE=False,
        LIVE_CAPTIONS_LOG=True,
    )
    svc = CaptionService(cfg, log_to_ui=False)
    # Echo primary + secondary + force one-shot path to also echo → ERROR
    svc.translator = SimpleNamespace(translate=lambda t: t, secondary=None)
    svc.phrase_cache = None

    # Patch one-shot Google to also echo so we hit the ERROR branch
    class _EchoTr:
        def translate(self, text):
            return text

    from livelingo import translate as tr_mod

    old = tr_mod.Translator
    tr_mod.Translator = lambda proxy: _EchoTr()  # type: ignore
    try:
        out, hit = svc._translate_with_cache("Hello everyone here today")
    finally:
        tr_mod.Translator = old
    assert hit is False
    assert out.startswith("[ERROR]")
    assert "mesmo texto" in out.lower() or "sem tradução" in out.lower()


def test_do_translate_live_retries_google_on_llm_echo(monkeypatch):
    from livelingo.livecaptions import CaptionService

    cfg = SimpleNamespace(
        LIVE_CAPTIONS_SOURCE_LANG="en",
        LIVE_CAPTIONS_TARGET_LANG="pt",
        LIVE_CAPTIONS_INVERT_LANGS=True,
        SOURCE_LANG="pt",
        TARGET_LANG="en",
        TRANSLATION_ENGINE="llm",
        TRANSLATION_FALLBACK="google",
        GROQ_API_KEY="x",
        PHRASE_CACHE=False,
        PHRASE_CACHE_LOG=False,
        VERBOSE=False,
        LIVE_CAPTIONS_LOG=True,
        GROQ_MODEL="x",
        LLM_TIMEOUT=5,
        LOW_LATENCY=False,
    )
    svc = CaptionService(cfg, log_to_ui=False)
    svc._caption_src, svc._caption_tgt = "en", "pt"
    google = SimpleNamespace(translate=lambda t: "Olá a todos aqui hoje")
    llm = SimpleNamespace(translate=lambda t: t, secondary=google)
    svc.translator = llm
    monkeypatch.setattr("livelingo.ui.warn", lambda *a, **k: None)
    out = svc._do_translate_live("Hello everyone here today")
    assert out == "Olá a todos aqui hoje"


def test_live_caption_block_always_has_translated_line():
    from livelingo import ui

    captured = []

    def sink(kind, text, panel="main"):
        captured.append((kind, text, panel))

    prev = ui.get_log_sink()
    try:
        ui.set_log_sink(sink)
        ui.live_caption_block(1, "Only English caption", "")
    finally:
        ui.set_log_sink(prev)

    body = "\n".join(t for _, t, p in captured if p == "lc")
    assert "Only English caption" in body
    assert "sem tradução" in body.lower() or "Translated" in body or "[!]" in body


_WINDOWS_PT = (
    "Neste vídeo, mostrarei 30 maneiras práticas de usar o ChatGPT "
    "para economizar tempo, ganhar dinheiro e melhorar sua vida."
)


def _caption_cfg(**extra):
    data = dict(
        LIVE_CAPTIONS_SOURCE_LANG="en",
        LIVE_CAPTIONS_TARGET_LANG="pt",
        LIVE_CAPTIONS_INVERT_LANGS=True,
        SOURCE_LANG="pt",
        TARGET_LANG="en",
        TRANSLATION_ENGINE="google",
        TRANSLATION_FALLBACK="google",
        GROQ_API_KEY="",
        PHRASE_CACHE=False,
        PHRASE_CACHE_LOG=False,
        VERBOSE=False,
        LIVE_CAPTIONS_LOG=True,
    )
    data.update(extra)
    return SimpleNamespace(**data)


def test_portuguese_windows_caption_skips_translator():
    from livelingo.livecaptions import CaptionService

    svc = CaptionService(_caption_cfg(), log_to_ui=False)
    svc.phrase_cache = None

    def _boom(text):
        raise AssertionError(text)

    svc.translator = SimpleNamespace(translate=_boom, secondary=None)
    svc._google_block_until = time.monotonic() + 100
    svc._handle_pending_caption("partial", _WINDOWS_PT)
    assert svc._open_direct is True
    assert svc._open_tgt == _WINDOWS_PT
    assert svc._last_translated == _WINDOWS_PT
    assert svc._last_original == _WINDOWS_PT
    assert svc._last_translate_engine == "windows"


def test_swapped_pair_translates_english_into_portuguese(monkeypatch):
    from livelingo import ui
    from livelingo.livecaptions import CaptionService

    svc = CaptionService(_caption_cfg(), log_to_ui=False)
    svc.phrase_cache = None
    svc.cfg.LIVE_CAPTIONS_SOURCE_LANG = "pt"
    svc.cfg.LIVE_CAPTIONS_TARGET_LANG = "en"
    wrong = []
    svc._direction_translators = {
        ("en", "pt"): SimpleNamespace(
            translate=lambda t: wrong.append(("right", t)) or "Seis dos meus bots",
            secondary=None,
        )
    }
    svc.translator = SimpleNamespace(
        translate=lambda t: wrong.append(("wrong", t)) or t,
        secondary=None,
    )
    warns = []
    monkeypatch.setattr(ui, "warn", lambda *a, **k: warns.append(" ".join(map(str, a))))
    rows = []

    def sink(n, heard, translated, panel="lc"):
        rows.append((heard, translated))

    ui.set_caption_sink(sink)
    try:
        svc._handle_pending_caption("partial", _SHOT)
    finally:
        ui.set_caption_sink(None)

    assert ("wrong", _SHOT) not in wrong
    assert ("right", _SHOT) in wrong
    assert rows[-1][0] == _SHOT
    assert rows[-1][1] == "Seis dos meus bots"
    assert not any("pt→en" in w for w in warns)


def test_voice_swap_leaves_captions_on_en_pt():
    from livelingo.livecaptions import CaptionService

    svc = CaptionService(
        _caption_cfg(
            SOURCE_LANG="en",
            TARGET_LANG="pt",
            LIVE_CAPTIONS_SOURCE_LANG="",
            LIVE_CAPTIONS_TARGET_LANG="",
        ),
        log_to_ui=False,
    )
    svc.phrase_cache = None
    called = []
    svc.translator = SimpleNamespace(
        translate=lambda t: called.append(t) or "Olá a todos aqui hoje",
        secondary=None,
    )
    svc._handle_pending_caption("partial", "Hello everyone here today")
    assert (svc._caption_src, svc._caption_tgt) == ("en", "pt")
    assert (svc._active_cap_src, svc._active_cap_tgt) == ("en", "pt")
    assert called == ["Hello everyone here today"]


def test_english_caption_still_calls_translator():
    from livelingo.livecaptions import CaptionService

    svc = CaptionService(_caption_cfg(), log_to_ui=False)
    svc.phrase_cache = None
    called = []
    svc.translator = SimpleNamespace(
        translate=lambda t: called.append(t) or "Olá a todos aqui hoje",
        secondary=None,
    )
    svc._handle_pending_caption("partial", "Hello everyone here today")
    assert called == ["Hello everyone here today"]
    assert svc._open_direct is False
    assert svc._last_original == "Hello everyone here today"
    assert svc._last_translated == "Olá a todos aqui hoje"


def test_pause_hides_the_windows_window_and_resume_brings_it_back():
    from livelingo.livecaptions import CaptionService

    svc = CaptionService(_caption_cfg(), log_to_ui=False)
    svc._reader = MagicMock()
    svc.pause()
    svc._reader.hide.assert_called_once()
    assert svc.is_paused() is True
    svc.resume()
    svc._reader.restore.assert_called_once()
    assert svc.is_paused() is False


def test_resume_leaves_a_configured_park_alone():
    from livelingo.livecaptions import CaptionService

    svc = CaptionService(
        _caption_cfg(LIVE_CAPTIONS_HIDE_WINDOW=True), log_to_ui=False
    )
    svc._reader = MagicMock()
    svc.resume()
    svc._reader.restore.assert_not_called()


def test_english_caption_stays_blocked_during_google_pause():
    from livelingo import ui
    from livelingo.livecaptions import CaptionService

    svc = CaptionService(_caption_cfg(), log_to_ui=False)
    called = []
    svc.translator = SimpleNamespace(
        translate=lambda t: called.append(t) or "olá",
        secondary=None,
    )
    rows = []

    def sink(n, heard, translated, panel="lc"):
        rows.append((heard, translated, panel))

    ui.set_caption_sink(sink)
    try:
        svc._google_block_until = time.monotonic() + 100
        svc._handle_pending_caption("partial", "Hello everyone here today")
    finally:
        ui.set_caption_sink(None)
    assert called == []
    assert svc._last_original == "Hello everyone here today"
    assert svc._open_src == "Hello everyone here today"
    assert rows == [("Hello everyone here today", "", "lc")]


def test_commit_direct_portuguese_skips_cache_and_english_slot(monkeypatch):
    from livelingo.livecaptions import CaptionService

    svc = CaptionService(_caption_cfg(), log_to_ui=True)
    cache = MagicMock()
    cache.enabled = True
    svc.phrase_cache = cache
    svc.pipeline = None
    svc.session_id = None
    coach = MagicMock()
    svc.interview_coach = coach
    logged = []

    def fake_block(n, src, tgt, from_cache=None):
        logged.append((src, tgt))

    monkeypatch.setattr("livelingo.ui.live_caption_block", fake_block)
    monkeypatch.setattr("livelingo.ui.dim", lambda *a, **k: None)
    monkeypatch.setattr("livelingo.ui.warn", lambda *a, **k: None)
    svc._handle_pending_caption("stable", _WINDOWS_PT)
    cache.store.assert_not_called()
    assert logged == [(_WINDOWS_PT, _WINDOWS_PT)]
    coach.maybe_handle.assert_not_called()


def test_windows_portuguese_grows_in_place_on_the_page():
    from livelingo import ui
    from livelingo.livecaptions import CaptionService

    svc = CaptionService(_caption_cfg(), log_to_ui=True)
    svc.phrase_cache = None
    rows = []

    def sink(n, heard, translated, panel="lc"):
        rows.append((n, heard, translated, panel))

    ui.set_caption_sink(sink)
    try:
        short = "Então bora começar esse durante muito tempo"
        long = (
            short
            + ". A gente teve essa corrida dos agentes de código nas últimas semanas"
        )
        other = (
            "Você tem um prompt para cada pessoa e todos estarão vinculados "
            "na descrição agora mesmo"
        )
        svc._handle_pending_caption("partial", short)
        svc._handle_pending_caption("partial", long)
        svc._handle_pending_caption("partial", other)
    finally:
        ui.set_caption_sink(None)

    assert [row[0] for row in rows[:2]] == [rows[0][0], rows[0][0]]
    assert rows[1][1] == long
    assert rows[1][2] == long
    assert rows[1][3] == "lc"
    assert rows[2][0] != rows[0][0]
    assert rows[2][1] == other
    assert rows[2][2] == other


def test_web_caption_row_replaces_while_the_line_grows():
    from livelingo.web_ui import WebHub

    hub = WebHub(MagicMock(), lambda *a, **k: None, None, token="t", port=1)
    short = "Então Bora"
    long = (
        "Então bora começar esse durante muito tempo. "
        "A gente teve essa corrida dos agentes de código"
    )
    hub.on_caption_pair(14, short, short, "lc")
    hub.on_caption_pair(14, long, long, "lc")
    pairs = hub.pairs_snapshot()
    assert len(pairs) == 1
    assert pairs[0]["n"] == "14"
    assert pairs[0]["panel"] == "lc"
    assert pairs[0]["heard"] == long
    assert pairs[0]["translated"] == long


_SHOT = (
    "Six of my bots had eight routines between them and everyone of them ran"
)


def _drain(svc):
    items = []
    while True:
        try:
            items.append(svc._pending.get_nowait())
        except Exception:
            return items


def test_scrape_shows_before_translate_and_keeps_the_replaced_paragraph():
    from livelingo import ui
    from livelingo.livecaptions import CaptionService

    svc = CaptionService(_caption_cfg(), log_to_ui=False)
    svc.phrase_cache = None
    called = []
    svc.translator = SimpleNamespace(
        translate=lambda t: called.append(t) or "tradução",
        secondary=None,
    )
    rows = []

    def sink(n, heard, translated, panel="lc"):
        rows.append((n, heard, translated, panel))

    other = "Please open the inbox and read the first message aloud"
    ui.set_caption_sink(sink)
    try:
        svc._ingest_caption_text(_SHOT, 0, "", 1.2, 50)
        assert called == []
        assert rows[-1][1] == _SHOT
        first_n = rows[-1][0]
        svc._ingest_caption_text(other, 0, _SHOT, 1.2, 50)
    finally:
        ui.set_caption_sink(None)

    assert called == []
    assert any(row[1] == _SHOT for row in rows)
    assert rows[-1][1] == other
    assert rows[-1][0] != first_n
    queued = " ".join(item[1] for item in _drain(svc))
    assert _SHOT in queued
    assert other in queued


def test_false_period_growth_stays_on_one_row():
    from livelingo import ui
    from livelingo.livecaptions import CaptionService

    svc = CaptionService(_caption_cfg(), log_to_ui=False)
    svc.phrase_cache = None
    svc.translator = SimpleNamespace(translate=lambda t: "x", secondary=None)
    rows = []

    def sink(n, heard, translated, panel="lc"):
        rows.append((n, heard, translated))

    ui.set_caption_sink(sink)
    try:
        svc._ingest_caption_text("The item.", 0, "", 1.2, 50)
        svc._ingest_caption_text(
            "The item that we discussed yesterday", 0, "The item.", 1.2, 50
        )
    finally:
        ui.set_caption_sink(None)

    assert rows
    assert {row[0] for row in rows} == {rows[0][0]}
    assert "discussed" in rows[-1][1]


def test_source_is_painted_before_translate_returns():
    from livelingo import ui
    from livelingo.livecaptions import CaptionService

    svc = CaptionService(_caption_cfg(), log_to_ui=False)
    svc.phrase_cache = None
    rows = []
    seen = []

    def sink(n, heard, translated, panel="lc"):
        rows.append((n, heard, translated))

    def translate(text):
        seen.append(list(rows))
        return "Seis dos meus bots tinham oito rotinas"

    svc.translator = SimpleNamespace(translate=translate, secondary=None)
    ui.set_caption_sink(sink)
    try:
        svc._handle_pending_caption("partial", _SHOT)
    finally:
        ui.set_caption_sink(None)

    assert seen and seen[0][0][1] == _SHOT
    assert seen[0][0][2] == ""
    assert rows[-1][1] == _SHOT
    assert rows[-1][2].startswith("Seis dos meus bots")


def test_late_short_translation_does_not_shrink_the_row():
    from livelingo import ui
    from livelingo.livecaptions import CaptionService

    svc = CaptionService(_caption_cfg(), log_to_ui=False)
    svc.phrase_cache = None
    svc.translator = SimpleNamespace(
        translate=lambda t: "texto traduzido",
        secondary=None,
    )
    rows = []

    def sink(n, heard, translated, panel="lc"):
        rows.append((n, heard, translated))

    short = "Six of my bots had eight routines"
    ui.set_caption_sink(sink)
    try:
        svc._ingest_caption_text(_SHOT, 0, "", 1.2, 50)
        n = svc._open_n
        svc._handle_pending_caption("partial", short, n)
    finally:
        ui.set_caption_sink(None)

    assert svc._open_src == _SHOT
    assert rows[-1][0] == n
    assert rows[-1][1] == _SHOT
    assert rows[-1][2] == "texto traduzido"


def test_portuguese_scrape_shows_without_the_translator():
    from livelingo import ui
    from livelingo.livecaptions import CaptionService

    svc = CaptionService(_caption_cfg(), log_to_ui=False)
    svc.phrase_cache = None
    called = []
    svc.translator = SimpleNamespace(
        translate=lambda t: called.append(t),
        secondary=None,
    )
    rows = []

    def sink(n, heard, translated, panel="lc"):
        rows.append((heard, translated))

    ui.set_caption_sink(sink)
    try:
        svc._ingest_caption_text(_WINDOWS_PT, 0, "", 1.2, 50)
    finally:
        ui.set_caption_sink(None)

    assert called == []
    assert rows[-1] == (_WINDOWS_PT, _WINDOWS_PT)


def test_commit_error_still_logs_pair(monkeypatch):
    from livelingo.livecaptions import CaptionService

    cfg = SimpleNamespace(
        LIVE_CAPTIONS_SOURCE_LANG="en",
        LIVE_CAPTIONS_TARGET_LANG="pt",
        LIVE_CAPTIONS_INVERT_LANGS=True,
        SOURCE_LANG="pt",
        TARGET_LANG="en",
        TRANSLATION_ENGINE="google",
        GROQ_API_KEY="",
        PHRASE_CACHE=False,
        LIVE_CAPTIONS_LOG=True,
        VERBOSE=False,
    )
    svc = CaptionService(cfg, log_to_ui=True)
    logged = []

    def fake_block(n, src, tgt, from_cache=None):
        logged.append((n, src, tgt))

    monkeypatch.setattr("livelingo.ui.live_caption_block", fake_block)
    monkeypatch.setattr("livelingo.ui.warn", lambda *a, **k: None)

    svc._open_src = "Hello from the meeting"
    svc._open_tgt = "[ERROR] rate limit"
    svc._open_from_cache = False
    svc._last_logged_src = ""
    svc._commit_open_to_log()
    assert logged
    assert logged[0][1] == "Hello from the meeting"
    assert logged[0][2].startswith("[ERROR]")
