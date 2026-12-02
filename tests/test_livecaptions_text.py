"""Unit tests for LiveCaptions pure text helpers (no Windows UIA)."""

from __future__ import annotations

from types import SimpleNamespace

from livelingo.livecaptions import (
    caption_direction,
    caption_is_ready_portuguese,
    caption_lang_pair,
    caption_lines_to_show,
    caption_payload,
    caption_rate_blocked,
    is_same_utterance,
    is_windows,
    looks_like_english,
    looks_like_portuguese,
    preprocess_captions,
    replace_newlines,
    shorten_display,
    text_similarity,
    uia_available,
)

_SHOT = (
    "Six of my bots had eight routines between them and everyone of them ran"
)

_WINDOWS_PT = (
    "Neste vídeo, mostrarei 30 maneiras práticas de usar o ChatGPT "
    "para economizar tempo, ganhar dinheiro e melhorar sua vida."
)


def test_is_windows_bool():
    assert isinstance(is_windows(), bool)


def test_uia_available_false_on_linux():
    if not is_windows():
        assert uia_available() is False


def test_caption_lang_pair_stays_en_pt_when_voice_swaps():
    cfg = SimpleNamespace(
        SOURCE_LANG="pt",
        TARGET_LANG="en",
        LIVE_CAPTIONS_INVERT_LANGS=True,
        LIVE_CAPTIONS_SOURCE_LANG="",
        LIVE_CAPTIONS_TARGET_LANG="",
    )
    assert caption_lang_pair(cfg) == ("en", "pt")
    cfg.SOURCE_LANG, cfg.TARGET_LANG = "en", "pt"
    assert caption_lang_pair(cfg) == ("en", "pt")
    cfg.LIVE_CAPTIONS_INVERT_LANGS = False
    assert caption_lang_pair(cfg) == ("en", "pt")


def test_caption_lang_pair_explicit_override():
    cfg = SimpleNamespace(
        SOURCE_LANG="pt",
        TARGET_LANG="en",
        LIVE_CAPTIONS_INVERT_LANGS=True,
        LIVE_CAPTIONS_SOURCE_LANG="fr",
        LIVE_CAPTIONS_TARGET_LANG="de",
    )
    assert caption_lang_pair(cfg) == ("fr", "de")


def test_text_similarity_identical_and_prefix():
    assert text_similarity("Hello", "Hello") == 1.0
    assert text_similarity("Hello world", "Hello") == 1.0
    assert text_similarity("", "") == 1.0
    assert text_similarity("a", "") == 0.0


def test_is_same_utterance_growth():
    assert is_same_utterance("The item.", "The item that we discussed") is True
    assert is_same_utterance("Completely different", "Other topic here") is False


def test_preprocess_and_newlines():
    out = preprocess_captions("Hello\nworld")
    assert isinstance(out, str)
    assert "Hello" in out or "world" in out
    joined = replace_newlines("Short\nNext", byte_threshold=1000)
    assert "—" in joined or "Short" in joined


def test_shorten_display_trims_long():
    long = "First. " + ("word " * 200)
    short = shorten_display(long, max_byte_length=40)
    assert len(short.encode("utf-8")) <= len(long.encode("utf-8"))


def test_windows_portuguese_caption_is_detected():
    assert looks_like_portuguese(_WINDOWS_PT) is True
    assert looks_like_portuguese("Não") is True
    assert looks_like_portuguese("Neste") is True
    assert looks_like_portuguese("Obrigado pelo convite") is True


def test_english_caption_is_not_portuguese():
    assert looks_like_portuguese("Hello everyone here today") is False
    assert looks_like_portuguese("The item that we discussed yesterday") is False
    assert looks_like_portuguese("Welcome to São Paulo today everyone") is False
    assert looks_like_portuguese("OK") is False
    assert looks_like_portuguese("Sim") is False
    assert (
        looks_like_portuguese(
            "Hola en este video mostraré treinta maneras de ahorrar tiempo"
        )
        is False
    )
    assert (
        looks_like_portuguese(
            "Dans cette vidéo je vais vous montrer trente façons"
        )
        is False
    )


def test_portuguese_block_is_the_whole_window():
    full = (
        "Então bora começar esse durante muito tempo. "
        "A gente teve essa corrida dos agentes de código nas últimas semanas."
    )
    tail = "A gente teve essa corrida dos agentes de código nas últimas semanas."
    assert caption_payload(full, tail, "pt") == full
    assert (
        caption_payload("Hello everyone here today. Next sentence", "Next sentence", "pt")
        == "Next sentence"
    )


def test_ready_portuguese_requires_portuguese_target():
    assert caption_is_ready_portuguese(_WINDOWS_PT, "pt") is True
    assert caption_is_ready_portuguese(_WINDOWS_PT, "pt-BR") is True
    assert caption_is_ready_portuguese(_WINDOWS_PT, "en") is False
    assert caption_is_ready_portuguese("Hello everyone here today", "pt") is False


def test_english_caption_is_not_sent_portuguese_to_english():
    assert caption_direction("pt", "en", _SHOT) == ("en", "pt")
    assert caption_direction("pt", "en", "Also sixty four gigs.") == ("en", "pt")
    assert caption_direction("en", "pt", _SHOT) == ("en", "pt")
    assert caption_direction("pt", "en", _WINDOWS_PT) == ("pt", "en")
    assert looks_like_english(_SHOT) is True
    assert looks_like_english(_WINDOWS_PT) is False


def test_caption_lines_keep_the_windows_sentence():
    assert caption_lines_to_show(_SHOT, "pt") == [_SHOT]


def test_caption_lines_keep_every_finished_sentence():
    full = (
        "Like is there a new email since last time that check is really light. "
        "When there is a new lead the listings bot only wakes up now"
    )
    lines = caption_lines_to_show(full, "pt")
    assert lines[0].startswith("Like is there a new email")
    assert lines[1].startswith("When there is a new lead")
    assert len(lines) == 2


def test_caption_lines_collapse_a_false_period():
    full = "The item. The item that we discussed yesterday"
    assert caption_lines_to_show(full, "pt") == [
        "The item that we discussed yesterday"
    ]


def test_caption_lines_keep_a_portuguese_block_whole():
    assert caption_lines_to_show(_WINDOWS_PT, "pt") == [_WINDOWS_PT]


def test_google_cooldown_does_not_block_windows_portuguese():
    assert (
        caption_rate_blocked(
            now=10.0,
            block_until=30.0,
            text=_WINDOWS_PT,
            target_lang="pt",
        )
        is False
    )
    assert (
        caption_rate_blocked(
            now=10.0,
            block_until=30.0,
            text="Hello everyone here today",
            target_lang="pt",
        )
        is True
    )
    assert (
        caption_rate_blocked(
            now=40.0,
            block_until=30.0,
            text="Hello everyone here today",
            target_lang="pt",
        )
        is False
    )
