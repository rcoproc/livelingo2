"""
stt_filter.py
=============
Drop or strip common Whisper/Groq STT hallucinations on near-silent or tail audio.
"""

import re
import unicodedata

import numpy as np

# Whole-chunk phrases (chunk is only hallucination).
# Includes Whisper silence-tails: goodbye/goodnight after real speech + room noise.
_HALLUCINATION_PATTERNS = (
    r"^legenda(?:s)?\s+por\b",
    r"^subtitle(?:s)?\s+by\b",
    r"^subtitulado\s+por\b",
    r"^translated\s+by\b",
    r"^traduzido\s+por\b",
    r"^caption(?:s)?\s+by\b",
    r"^obrigad[oa]\s+por\s+assistir",
    r"^thanks?\s+for\s+watching",
    r"^inscreva-se\b",
    r"^subscribe\b",
    r"^amara\.org\b",
    r"^www\.",
    r"^http",
    r"^\s*\.+\s*$",
    r"^you$",
    r"^thank you\.?$",
    r"^obrigad[oa]\.?$",
    r"^silence\.?$",
    r"^music\.?$",
    r"^applause\.?$",
    r"^\[.*\]$",
    # Farewells / outro (very common on quiet tails + fan/AC noise)
    r"^good\s*bye\.?$",
    r"^goodbye\.?$",
    r"^good[\s\-]*bye\.?$",
    r"^good\s*night\.?$",
    r"^goodnight\.?$",
    r"^good[\s\-]*night\.?$",
    r"^bye(?:[\s\-]*bye)?\.?$",
    r"^bye\s+bye\.?$",
    r"^see\s+you(?:\s+(?:later|soon|tomorrow|next\s+time))?\.?$",
    r"^see\s+ya\.?$",
    r"^have\s+a\s+(?:nice|good)\s+day\.?$",
    r"^the\s+end\.?$",
    r"^so\s+long\.?$",
    r"^farewell\.?$",
    # Bare PT greeting. Whole chunk only — "E aí, vai encarar?" stays.
    # whisper-large-v3-turbo emits this on room noise / silence.
    r"^e\s*ai[.!?…]*$",
    r"^eai[.!?…]*$",
    r"^legenda(?:s)?\s+pela\s+comunidade\b",
    r"^transcricao\s+e\s+legenda(?:s)?\b",
    r"^boa\s+noite\.?$",
    r"^bom\s+dia\.?$",
    r"^boa\s+tarde\.?$",
    r"^ate\s+logo\.?$",
    r"^ate\s+mais\.?$",
    r"^tchau\.?$",
    r"^adeus\.?$",
    r"^adios\.?$",
    r"^buenas\s+noches\.?$",
    r"^buenos\s+dias\.?$",
    r"^hasta\s+luego\.?$",
    r"^hasta\s+pronto\.?$",
    r"^au\s+revoir\.?$",
    r"^bonne\s+nuit\.?$",
)

# Trailing credit tails Whisper appends after real speech (often after silence).
# Narrow on purpose: short credit suffix only. Do NOT strip normal speech that
# happens to contain "traduzido por" / "subscribe to" mid-sentence.
# Name part: up to ~5 short tokens (credits are rarely longer).
_CREDIT_NAME = r"\S+(?:\s+\S+){0,4}"
_END = r"[.!?…]*\s*$"
_TAIL_STRIP_PATTERNS = (
    rf"[\s.,;:!?…\-–—]+legenda(?:s)?\s+por\s+{_CREDIT_NAME}{_END}",
    rf"[\s.,;:!?…\-–—]+subtitle(?:s)?\s+by\s+{_CREDIT_NAME}{_END}",
    rf"[\s.,;:!?…\-–—]+subtitulado\s+por\s+{_CREDIT_NAME}{_END}",
    # English credit only ("Translated by Foo"). Skip "traduzido por …" here —
    # too easy to eat real PT speech like "foi traduzido por nosso time".
    rf"[\s.,;:!?…\-–—]+translated\s+by\s+{_CREDIT_NAME}{_END}",
    rf"[\s.,;:!?…\-–—]+caption(?:s)?\s+by\s+{_CREDIT_NAME}{_END}",
    rf"[\s.,;:!?…\-–—]+obrigad[oa]\s+por\s+assistir{_END}",
    rf"[\s.,;:!?…\-–—]+thanks?\s+for\s+watching{_END}",
    rf"[\s.,;:!?…\-–—]+inscreva-se(?:\s+no\s+canal)?{_END}",
    rf"[\s.,;:!?…\-–—]+subscribe(?:\s+to\s+(?:my|the)\s+channel)?{_END}",
    r"[\s.,;:!?…\-–—]+amara\.org\b.*$",
    # Lonely farewell tail after real speech (silence hallucination)
    rf"[\s.,;:!?…\-–—]+good[\s\-]*bye{_END}",
    rf"[\s.,;:!?…\-–—]+good[\s\-]*night{_END}",
    rf"[\s.,;:!?…\-–—]+bye(?:[\s\-]*bye)?{_END}",
    rf"[\s.,;:!?…\-–—]+see\s+you(?:\s+(?:later|soon|tomorrow))?{_END}",
    rf"[\s.,;:!?…\-–—]+boa\s+noite{_END}",
    rf"[\s.,;:!?…\-–—]+tchau{_END}",
    rf"[\s.,;:!?…\-–—]+buenas\s+noches{_END}",
    rf"[\s.,;:!?…\-–—]+au\s+revoir{_END}",
    rf"[\s.,;:!?…\-–—]+bonne\s+nuit{_END}",
)

# "Legenda Adriana Zanotto" / "Legend: Ada Jones" — a name credit with no
# function word. "legenda do filme" and "a legenda ficou boa" stay.
_CREDIT_PREFIX = r"(?:legenda(?:s)?|legend(?:s)?|subtitle(?:s)?)"
_CREDIT_STOPWORDS = frozenset(
    {
        "a",
        "o",
        "os",
        "as",
        "um",
        "uma",
        "uns",
        "umas",
        "de",
        "do",
        "da",
        "dos",
        "das",
        "em",
        "no",
        "na",
        "nos",
        "nas",
        "por",
        "para",
        "pra",
        "pro",
        "que",
        "e",
        "ou",
        "com",
        "sem",
        "se",
        "nao",
        "sim",
        "bem",
        "mal",
        "muito",
        "pouco",
        "mais",
        "menos",
        "ficou",
        "fica",
        "esta",
        "esse",
        "essa",
        "isso",
        "foi",
        "era",
        "ser",
        "sao",
        "vai",
        "vou",
        "tem",
        "ter",
        "sobre",
        "como",
        "quando",
        "onde",
        "porque",
        "qual",
        "pela",
        "pelo",
        "pelos",
        "pelas",
        "automatica",
        "automatico",
        "automaticas",
        "automaticos",
        "youtube",
        "video",
        "filme",
        "jogo",
        "canal",
        "windows",
        "teams",
        "zoom",
        "live",
        "errada",
        "errado",
        "certa",
        "certo",
        "boa",
        "bom",
        "ruim",
        "the",
        "of",
        "and",
        "to",
        "for",
        "from",
        "with",
        "on",
        "in",
        "at",
        "by",
        "as",
        "if",
        "or",
        "not",
        "this",
        "that",
        "it",
        "are",
        "is",
        "was",
        "were",
        "be",
    }
)


def _normalize(text):
    text = unicodedata.normalize("NFKD", (text or "").strip().lower())
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def _is_subtitle_name_credit(normalized):
    """True when the whole line is "Legenda/Legend/Subtitle" plus a bare name."""
    match = re.match(
        rf"^{_CREDIT_PREFIX}(?:\s*[:.\-])?\s+(.+?)\s*$",
        normalized or "",
    )
    if not match:
        return False
    rest = match.group(1).strip().strip(".,;:!?…")
    tokens = rest.split()
    if not 1 <= len(tokens) <= 4:
        return False
    if any(tok in _CREDIT_STOPWORDS for tok in tokens):
        return False
    return all(re.fullmatch(r"[a-z]{2,}", tok) for tok in tokens)


def is_hallucination(text):
    """Return True if the entire transcript is a known silence-hallucination phrase."""
    normalized = _normalize(text)
    if not normalized:
        return True
    for pattern in _HALLUCINATION_PATTERNS:
        if re.search(pattern, normalized, re.IGNORECASE):
            return True
    return _is_subtitle_name_credit(normalized)


def strip_hallucinations(text):
    """
    Remove trailing hallucination phrases from a transcript that still has
    real speech before them.

    Pure credit-only lines are left to is_hallucination() / pipeline — this
    function only peels a suffix when a non-empty speech prefix remains.
    """
    cleaned = (text or "").strip()
    if not cleaned:
        return ""
    if is_hallucination(cleaned):
        return ""

    changed = True
    while changed:
        changed = False
        for pattern in _TAIL_STRIP_PATTERNS:
            match = re.search(pattern, cleaned, flags=re.IGNORECASE | re.UNICODE)
            if not match:
                continue
            # Only strip when there is real content before the credit tail.
            prefix = cleaned[: match.start()].strip().rstrip(".,;:!?… ")
            if not prefix:
                continue
            cleaned = prefix
            changed = True
            break
        else:
            tail = re.search(
                rf"[\s.,;:!?…\-–—]+({_CREDIT_PREFIX}\b.+)$",
                cleaned,
                flags=re.IGNORECASE | re.UNICODE,
            )
            if tail:
                prefix = cleaned[: tail.start()].strip().rstrip(".,;:!?… ")
                if prefix and _is_subtitle_name_credit(_normalize(tail.group(1))):
                    cleaned = prefix
                    changed = True

    if is_hallucination(cleaned):
        return ""
    return cleaned.strip()


def clean_transcript(text, config=None):
    """
    Strip embedded hallucination tails from STT text.

    Returns (cleaned_text, was_modified).
    """
    if config is not None and not getattr(config, "STT_HALLUCINATION_FILTER", True):
        return (text or "").strip(), False
    original = (text or "").strip()
    cleaned = strip_hallucinations(original)
    return cleaned, cleaned != original


def segment_skip_reason(no_speech_prob, avg_logprob, compression_ratio, config=None):
    """Why a Whisper segment should be dropped, or None to keep it.

    Same rule as upstream Whisper: a high compression ratio is a loop, and a
    high no-speech probability drops the segment unless the text logprob is
    still strong. Missing fields keep the segment.
    """
    if config is not None and not getattr(config, "STT_HALLUCINATION_FILTER", True):
        return None

    def _float(value):
        if value is None:
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    compression = _float(compression_ratio)
    no_speech = _float(no_speech_prob)
    logprob = _float(avg_logprob)
    compression_max = (
        float(getattr(config, "STT_COMPRESSION_RATIO_MAX", 2.4) or 2.4)
        if config
        else 2.4
    )
    no_speech_min = (
        float(getattr(config, "STT_NO_SPEECH_PROB", 0.6) or 0.6) if config else 0.6
    )
    logprob_floor = (
        float(getattr(config, "STT_LOGPROB_THRESHOLD", -1.0) or -1.0)
        if config
        else -1.0
    )
    if compression is not None and compression > compression_max:
        return "compression_ratio"
    if no_speech is not None and no_speech > no_speech_min:
        if logprob is None or logprob < logprob_floor:
            return "no_speech"
    return None


def text_from_segments(segments, config=None):
    """Join segment texts, skipping silence and low-confidence ones."""
    parts = []
    for seg in segments or []:
        if isinstance(seg, dict):
            text = seg.get("text") or ""
            no_speech = seg.get("no_speech_prob")
            logprob = seg.get("avg_logprob")
            compression = seg.get("compression_ratio")
        else:
            text = getattr(seg, "text", "") or ""
            no_speech = getattr(seg, "no_speech_prob", None)
            logprob = getattr(seg, "avg_logprob", None)
            compression = getattr(seg, "compression_ratio", None)
        if segment_skip_reason(no_speech, logprob, compression, config):
            continue
        parts.append(text)
    return "".join(parts).strip()


def audio_rms(audio):
    if audio is None or len(audio) == 0:
        return 0.0
    block = np.asarray(audio, dtype=np.float64)
    return float(np.sqrt(np.mean(np.square(block))))


def transcript_discard_reason(audio, text, config=None):
    """
    Why STT text should be dropped, or None to keep.

    Phrase blocklist (goodbye / legenda por / …) always applies.

    Low-energy heuristic is **strict** — only near-silence + ultra-short text
    (1–2 words). Quiet real speech like "E aí, vai encarar?" (4 words) must
    never die here: older defaults (max_words=6, max_sec=2.5, rms=0.01) ate
    short PT/EN clauses on soft USB mics.
    """
    if config is not None and not getattr(config, "STT_HALLUCINATION_FILTER", True):
        return None

    text = (text or "").strip()
    if not text:
        return "texto vazio"
    if is_hallucination(text):
        return "frase de alucinação (blocklist)"

    if audio is None or not isinstance(audio, np.ndarray):
        return None

    rms = audio_rms(audio)
    words = len(text.split())
    duration = len(audio) / float(
        getattr(config, "SAMPLE_RATE", 16000) if config else 16000
    )

    # Real multi-word speech / questions — never energy-drop
    if words >= 3:
        return None
    if any(ch in text for ch in "?!¿¡"):
        return None
    if len(text) >= 18:
        return None

    min_rms = float(getattr(config, "STT_MIN_RMS", 0.004) or 0.004) if config else 0.004
    max_words = (
        int(getattr(config, "STT_LOW_ENERGY_MAX_WORDS", 2) or 2) if config else 2
    )
    max_duration = (
        float(getattr(config, "STT_LOW_ENERGY_MAX_SEC", 1.2) or 1.2) if config else 1.2
    )
    max_words = max(1, min(6, max_words))
    max_duration = max(0.4, min(3.0, max_duration))

    if rms < min_rms and duration < max_duration and words <= max_words:
        return (
            f"baixa energia (rms={rms:.4f}<{min_rms:.3f}, "
            f"{words} palavra(s), {duration:.1f}s)"
        )

    return None


def should_discard_transcript(audio, text, config=None):
    """
    Discard STT output that is likely a silence hallucination.

    Uses phrase blocklist plus optional low-energy + short-text heuristics.
    """
    return transcript_discard_reason(audio, text, config) is not None
