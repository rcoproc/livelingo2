"""
session_export.py
=================
Write one session transcript as Markdown. The terminal command ``c`` and the
web command ``c`` both use this so the file has the same shape.
"""

from __future__ import annotations

import datetime
import re
import unicodedata

import config as cfg

from . import db, ui

_WORD_COUNT_STOP = frozenset({"e", "a", "ou", "para", "ao", "à"})
_VOWELS_PT = set("aeiouáéíóúâêôãõàäëïöüýy")


class SessionExportError(Exception):
    """The session cannot be written."""


def _display_lang_label(code: str) -> str:
    """Short label: pt → BR, otherwise the upper code."""
    c = (code or "?").lower().strip()
    if "-" in c:
        c = c.split("-", 1)[0]
    if c in ("pt", "por", "pt-br", "pt_br"):
        return "BR"
    return (c or "?").upper()


def _unpack(entry):
    if not entry:
        return None, "", "", "", {}
    chunk_num = entry[0]
    heard = entry[1] if len(entry) > 1 else ""
    translated = entry[2] if len(entry) > 2 else ""
    created_at = entry[3] if len(entry) > 3 else ""
    timing = entry[4] if len(entry) > 4 else {}
    if not isinstance(timing, dict):
        timing = {}
    return chunk_num, heard or "", translated or "", created_at or "", timing


def _lang_pair(timing, *, is_lc: bool):
    if is_lc and isinstance(timing, dict):
        source = timing.get("caption_source_lang") or timing.get("source_lang") or ""
        target = timing.get("caption_target_lang") or timing.get("target_lang") or ""
        if source and target:
            return _display_lang_label(source), _display_lang_label(target)
    return (
        _display_lang_label(getattr(cfg, "SOURCE_LANG", "?")),
        _display_lang_label(getattr(cfg, "TARGET_LANG", "?")),
    )


def _syllables(word: str) -> int:
    text = unicodedata.normalize("NFC", (word or "").lower())
    text = re.sub(r"[^a-zàáâãäèéêëìíîïòóôõöùúûüçýÿ]", "", text)
    if not text:
        return 0
    count = 0
    previous = False
    for ch in text:
        vowel = ch in _VOWELS_PT
        if vowel and not previous:
            count += 1
        previous = vowel
    return count if count > 0 else 1


def _content_words(texts) -> int:
    total = 0
    for text in texts:
        for raw in re.findall(r"[A-Za-zÀ-ÿ]+(?:'[A-Za-zÀ-ÿ]+)?", text or ""):
            key = unicodedata.normalize("NFC", raw.lower())
            plain = "".join(
                ch
                for ch in unicodedata.normalize("NFD", key)
                if not unicodedata.combining(ch)
            )
            if key in _WORD_COUNT_STOP or plain in _WORD_COUNT_STOP:
                continue
            if _syllables(key) > 1:
                total += 1
    return total


def _slug(title: str) -> str:
    normalized = (
        unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode("ascii")
    )
    slug = re.sub(r"[^\w\s-]", "", normalized.lower())
    slug = re.sub(r"[-\s]+", "-", slug).strip("-_")
    return slug or "sessao"


def summary_available() -> bool:
    """True when a Groq key is configured. The key itself is never returned."""
    return bool(getattr(cfg, "GROQ_API_KEY", ""))


def _summary(pipeline, full_trans, *, notes: bool, on_progress=None) -> str:
    if not getattr(cfg, "GROQ_API_KEY", ""):
        if notes:
            ui.warn(
                "Note: AI summary disabled (requires GROQ_API_KEY to be set in .env)."
            )
        return ""
    if notes:
        ui.info("Analyzing transcription and generating AI executive summary...")
    from livelingo.llm import LLMTranslator

    summary_generator = getattr(pipeline, "translator", None)
    if not hasattr(summary_generator, "generate_meeting_summary"):
        summary_generator = LLMTranslator(cfg)
    transcript_full = "\n".join(f"- {_unpack(entry)[1]}" for entry in full_trans)
    try:
        text = summary_generator.generate_meeting_summary(
            transcript_full, on_progress=on_progress
        )
    except TypeError:
        text = summary_generator.generate_meeting_summary(transcript_full)
    except Exception as exc:
        ui.error(f"Could not generate AI summary: {exc}")
        return ""
    return text or ""


def summarize_transcript(pipeline, full_trans, on_progress=None) -> str:
    """Groq executive summary. Empty when there is no key or the call fails."""
    return _summary(pipeline, full_trans, notes=False, on_progress=on_progress)


def write_session_markdown(
    pipeline,
    title: str,
    *,
    summary_text: str = "",
    transcript=None,
) -> tuple[str, str]:
    """
    Write ``YYYY-MM-DD_slug.md`` in the working directory.

    ``transcript`` freezes the rows. The web page writes once without the
    summary, then again when the summary arrives.
    """
    title = (title or "").strip()
    if not title:
        raise SessionExportError("Informe o título do arquivo.")
    if transcript is None:
        try:
            full_trans = list(pipeline.get_full_transcript() or [])
        except Exception as exc:
            raise SessionExportError(f"Exportação: {exc}") from exc
    else:
        full_trans = list(transcript)
    if not full_trans:
        raise SessionExportError("Nenhuma frase nesta sessão para exportar.")

    date_str = datetime.date.today().strftime("%Y-%m-%d")
    filename = f"{date_str}_{_slug(title)}.md"
    try:
        synonyms = list(pipeline.get_synonyms() or [])
    except Exception:
        synonyms = []
    try:
        audio_map = dict(pipeline.get_audio_path_map() or {})
    except Exception:
        audio_map = {}

    parts: list[str] = [f"# {title}\n\n"]
    if summary_text:
        parts.append(f"{summary_text}\n\n---\n\n")
    parts.append("## 💬 Transcrição Detalhada\n\n")
    parts.append(
        "> **LC** = LiveCaptions (entrada · faixa superior) · "
        "**VOZ** = LiveLingo mic + áudio TTS\n\n"
    )

    lc_entries = []
    voz_entries = []
    for entry in full_trans:
        chunk_num, heard, translated, _created_at, timing = _unpack(entry)
        is_lc = db.is_livecaptions_timing(timing)
        source, target = _lang_pair(timing, is_lc=is_lc)
        if is_lc:
            lc_entries.append(entry)
            parts.append(
                f"### [LC {chunk_num}] LiveCaptions ({source}→{target}) · entrada\n\n"
            )
            parts.append(f"**Caption ({source}):** {heard}\n\n")
            parts.append(f"**Translated ({target}):** {translated}\n\n")
        else:
            voz_entries.append(entry)
            parts.append(
                f"### [Chunk {chunk_num}] LiveLingo VOZ "
                f"({source}→{target}) · mic+áudio\n\n"
            )
            parts.append(f"**{target}:** {translated}\n\n")
            parts.append(f"**{source}:** {heard}\n\n")
            audio_path = audio_map.get(chunk_num, "")
            if audio_path:
                parts.append(f"**Áudio:** `{audio_path}`\n\n")

    if lc_entries:
        parts.append("---\n\n## 📥 Anexo — só LiveCaptions (entrada)\n\n")
        for entry in lc_entries:
            num, heard, translated, _, timing = _unpack(entry)
            source, target = _lang_pair(timing, is_lc=True)
            parts.append(f"- **[LC {num}]** ({source}) {heard}\n")
            parts.append(f"  - ({target}) {translated}\n")
        parts.append("\n")
    if voz_entries:
        parts.append("---\n\n## 🎙️ Anexo — só LiveLingo VOZ (mic+áudio)\n\n")
        for entry in voz_entries:
            num, heard, translated, _, timing = _unpack(entry)
            source, target = _lang_pair(timing, is_lc=False)
            parts.append(f"- **[Chunk {num}]** ({source}) {heard}\n")
            parts.append(f"  - ({target}) {translated}\n")
        parts.append("\n")

    if synonyms:
        parts.append("## 📚 Vocabulário e Sinônimos Consultados\n\n")
        for word, explanation in synonyms:
            parts.append(f"### {str(word).upper()}\n")
            parts.append(f"{explanation}\n\n")

    word_count = _content_words(_unpack(entry)[1] for entry in full_trans)
    parts.append("---\n")
    parts.append(f"**Total de frases:** {len(full_trans)}\n")
    parts.append(f"**LiveCaptions (entrada):** {len(lc_entries)}\n")
    parts.append(f"**LiveLingo VOZ (mic+áudio):** {len(voz_entries)}\n")
    parts.append(f"**Total de sinônimos consultados:** {len(synonyms)}\n")
    parts.append(
        "**Total de palavras** (fonte; >1 sílaba; "
        f"sem e/a/ou/para/ao/à): {word_count}\n"
    )
    body = "".join(parts)
    try:
        with open(filename, "w", encoding="utf-8") as handle:
            handle.write(body)
    except Exception as exc:
        raise SessionExportError(f"Error saving share file: {exc}") from exc
    return filename, body


def export_session_markdown(pipeline, title: str, *, notes: bool = True) -> tuple[str, str]:
    """Terminal export: summary first, then one Markdown file."""
    title = (title or "").strip()
    if not title:
        raise SessionExportError("Informe o título do arquivo.")
    try:
        full_trans = list(pipeline.get_full_transcript() or [])
    except Exception as exc:
        raise SessionExportError(f"Exportação: {exc}") from exc
    summary_text = _summary(pipeline, full_trans, notes=notes) if full_trans else ""
    return write_session_markdown(
        pipeline, title, summary_text=summary_text, transcript=full_trans
    )
