"""Suggestions for the typed enew line. The translator is not involved."""

from __future__ import annotations

import json
import shutil
import subprocess

from livelingo.enew_predict import (
    LANG_ALIASES,
    LANG_CODES,
    PREDICT_JS,
    PT_WORDS,
    apply_enew,
    is_lang_token,
    lexicon_from_heard,
    suggest,
)
from livelingo.web_page import coach_html, meeting_html


def test_prefix_uses_session_words_before_the_fixed_list():
    got = suggest("enew bom", ["Bom dia equipe", "bom dia a todos"])
    assert got
    assert got[0].casefold() == "bom"
    assert all(word.casefold().startswith("bom") for word in got)
    assert "dia" not in [word.casefold() for word in got]


def test_space_offers_the_next_session_word():
    got = suggest("enew bom ", ["bom dia equipe", "bom dia pessoal"])
    assert got[0].casefold() == "dia"
    assert got[1].casefold() == "equipe"


def test_language_code_is_not_part_of_the_text():
    assert suggest("enew ES", ["bom dia"]) == []
    assert suggest("enew english", ["bom dia"]) == []
    got = suggest("enew ES bom", ["bom dia equipe"])
    assert got[0].casefold() == "bom"
    assert apply_enew("enew ES bo", "bom") == "enew ES bom "


def test_other_commands_stay_closed():
    phrases = ["bom dia"]
    assert suggest("g", phrases) == []
    assert suggest("gg", phrases) == []
    assert suggest("e248", phrases) == []
    assert suggest("enewx bom", phrases) == []


def test_empty_session_uses_the_fixed_list_and_apply_keeps_a_space():
    assert suggest("enew ", []) == list(PT_WORDS[:5])
    assert suggest("enew eu", [])[0] == "eu"
    assert apply_enew("enew bom ", "dia") == "enew bom dia "
    assert len(PT_WORDS) == len({word.casefold() for word in PT_WORDS})


def test_lang_tokens_follow_the_enew_codes():
    assert is_lang_token("ES")
    assert is_lang_token("english")
    assert is_lang_token("pt-BR")
    assert is_lang_token("de")
    assert not is_lang_token("bom")
    assert not is_lang_token("do")
    assert not is_lang_token("FRANCE")
    assert not is_lang_token("então")


def test_archive_ranks_after_the_open_session():
    got = suggest("enew c", ["caminho curto"], archive=["Casa", "casa", "caminho"])
    folded = [word.casefold() for word in got]
    assert folded[0] == "caminho"
    assert folded.index("caminho") < folded.index("casa")
    assert "Casa" in got
    assert suggest("enew ca", ["bom dia"], archive=["Casa"])[0] == "Casa"
    capped = lexicon_from_heard(["alfa beta", "alfa beta", "alfa"], limit=1)
    assert capped == ["alfa"]


def test_sqlite_heard_words_from_every_session(tmp_db):
    from livelingo import db

    db.create_session("old", "antiga")
    db.create_session("now", "atual")
    db.insert_chunk("old", 1, "a casa é grande", "the household remains", "")
    db.insert_chunk("old", 2, "essa casa nova", "that household stays", "")
    db.insert_chunk("now", 1, "caminho curto", "short path", "")
    words = lexicon_from_heard(db.load_all_heard_texts())
    folded = [word.casefold() for word in words]
    assert folded.index("casa") < folded.index("caminho")
    assert "household" not in folded
    assert "remains" not in folded
    assert "a" not in folded
    ranked = suggest("enew c", ["caminho curto"], archive=words)
    assert ranked[0].casefold() == "caminho"
    assert "casa" in [word.casefold() for word in ranked]
    assert "household" not in [word.casefold() for word in ranked]
    assert suggest("enew ca", ["bom dia"], archive=words)[0].casefold() == "casa"


def test_page_shows_the_strip_and_coach_does_not():
    page = meeting_html("tok")
    coach = coach_html("tok")
    assert 'id="suggest"' in page
    assert "enewSuggestions" in page
    assert "archiveWords" in page
    assert 'enewSuggestions(input.value || "", heardPhrases(), archiveWords)' in page
    assert "Palavras previstas" in page
    assert "ArrowRight" in page
    assert "Enter traduz" in page
    form = page[page.find('<form id="cmd-form">') : page.find("</form>")]
    assert 'id="suggest"' not in form
    assert 'id="suggest"' not in coach
    assert "<button" not in coach


def test_page_script_matches_the_python_rules():
    if shutil.which("node") is None:
        return
    cases = [
        ("enew bom", ["Bom dia equipe", "bom dia a todos"], None),
        ("enew bom ", ["bom dia equipe", "bom dia pessoal"], None),
        ("enew ES", ["bom dia"], None),
        ("enew ES bom", ["bom dia equipe"], None),
        ("gg", ["bom dia"], None),
        ("enew ", [], None),
        ("enew eu", [], None),
        ("enew ", ["olá olá olá", "bom"], None),
        ("enew ca", ["caminho curto"], ["Casa", "caminho"]),
        ("enew c", ["caminho curto"], ["Casa", "casa", "caminho"]),
        ("enew caminho ", ["caminho da obra"], ["Casa"]),
    ]
    expect = [
        {
            "line": line,
            "phrases": phrases,
            "archive": list(archive or []),
            "words": suggest(line, phrases, archive=archive),
        }
        for line, phrases, archive in cases
    ]
    applied = apply_enew("enew ES bo", "bom")
    script = """
const PT_WORDS = %s;
const LANG_ALIASES = %s;
const LANG_CODES = %s;
%s
const cases = %s;
const out = cases.map((row) => ({
  line: row.line,
  words: enewSuggestions(row.line, row.phrases, row.archive)
}));
out.push({apply: enewApply("enew ES bo", "bom")});
process.stdout.write(JSON.stringify(out));
""" % (
        json.dumps(list(PT_WORDS), ensure_ascii=False),
        json.dumps(LANG_ALIASES, ensure_ascii=False),
        json.dumps(sorted(LANG_CODES), ensure_ascii=False),
        PREDICT_JS,
        json.dumps(expect, ensure_ascii=False),
    )
    result = subprocess.run(
        ["node", "-e", script],
        check=True,
        capture_output=True,
        text=True,
    )
    got = json.loads(result.stdout)
    for row, item in zip(expect, got[:-1]):
        assert item["words"] == row["words"]
    assert got[-1]["apply"] == applied
