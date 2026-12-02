"""
livecaptions.py
===============
Windows LiveCaptions scrape (UI Automation) → sentence queue → translate.

PoC inspired by LiveCaptions-Translator (C#): launch LiveCaptions.exe, read
AutomationId=CaptionsTextBlock, segment by EOS/idle/sync, push to TUI.

Requires: Windows 11 22H2+ with LiveCaptions, and ``uiautomation`` (optional
dep). Voice pipeline (mic→Whisper→TTS) is independent and keeps running.
"""

from __future__ import annotations

import platform
import queue
import re
import subprocess
import threading
import time
from typing import Callable, Optional

from . import ui

# --------------------------------------------------------------------------- #
# Constants (mirrors LiveCaptions-Translator TextUtil / Setting defaults)
# --------------------------------------------------------------------------- #
PROCESS_NAME = "LiveCaptions"
WINDOW_CLASS = "LiveCaptionsDesktopWindow"
CAPTIONS_AUTOMATION_ID = "CaptionsTextBlock"

PUNC_EOS = ".?!。？！"
PUNC_COMMA = ",，、—\n"
SHORT_THRESHOLD = 10
MEDIUM_THRESHOLD = 40
VERYLONG_THRESHOLD = 220

_RE_ACRONYM = re.compile(r"([A-Z])\s*\.\s*([A-Z])(?![A-Za-z]+)")
_RE_ACRONYM_WORDS = re.compile(r"([A-Z])\s*\.\s*([A-Z])(?=[A-Za-z]+)")
_RE_PUNC_SPACE = re.compile(r"\s*([.!?,])\s*")
_RE_CJ_PUNC = re.compile(r"\s*([。！？，、])\s*")


class LiveCaptionsError(Exception):
    """Launch / UIA / platform failure."""


def is_windows() -> bool:
    return platform.system() == "Windows"


def uia_available() -> bool:
    if not is_windows():
        return False
    try:
        import uiautomation  # noqa: F401

        return True
    except ImportError:
        return False


def caption_lang_pair(config) -> tuple[str, str]:
    """
    Source/target for Live Captions translation.

    The default is always English → Portuguese. The mic (Escuta) keeps
    SOURCE_LANG → TARGET_LANG, including a voice swap. Both
    LIVE_CAPTIONS_SOURCE_LANG and LIVE_CAPTIONS_TARGET_LANG override this.
    """
    src_o = (getattr(config, "LIVE_CAPTIONS_SOURCE_LANG", None) or "").strip()
    tgt_o = (getattr(config, "LIVE_CAPTIONS_TARGET_LANG", None) or "").strip()
    if src_o and tgt_o:
        return src_o.lower(), tgt_o.lower()
    return "en", "pt"


class _CfgLangProxy:
    """Config view with overridden SOURCE_LANG / TARGET_LANG (no global mutate)."""

    def __init__(self, base, source: str, target: str):
        object.__setattr__(self, "_base", base)
        object.__setattr__(self, "SOURCE_LANG", source)
        object.__setattr__(self, "TARGET_LANG", target)

    def __getattr__(self, name: str):
        return getattr(object.__getattribute__(self, "_base"), name)


def build_caption_translator(config, source: str, target: str):
    """
    Dedicated translator for captions (never shares mutable lang with voice).

    Mirrors voice HA: LLM primary + Google fallback when configured — otherwise
    Groq blips left LC with ``[ERROR]`` or the same English as Caption.
    """
    proxy = _CfgLangProxy(config, source, target)
    engine = (getattr(config, "TRANSLATION_ENGINE", "auto") or "auto").lower()
    if engine == "auto":
        engine = "llm" if getattr(config, "GROQ_API_KEY", "") else "google"
    fb = (getattr(config, "TRANSLATION_FALLBACK", "google") or "google").lower()
    want_google_fb = fb == "google"

    from .translate import Translator

    def _google():
        return Translator(proxy)

    if engine == "google" or (
        engine == "llm" and not getattr(config, "GROQ_API_KEY", "")
    ):
        return _google()

    if engine == "llm" and getattr(config, "GROQ_API_KEY", ""):
        from .llm import LLMTranslator

        primary = LLMTranslator(proxy)
        if want_google_fb:
            try:
                from .failover import FailoverTranslator

                return FailoverTranslator(
                    primary,
                    _google(),
                    proxy,
                    primary_name="llm",
                    secondary_name="google",
                )
            except Exception:
                return primary
        return primary

    return _google()


# --------------------------------------------------------------------------- #
# Text helpers (port of TextUtil + RegexPatterns)
# --------------------------------------------------------------------------- #
def _is_cj_char(ch: str) -> bool:
    if not ch:
        return False
    o = ord(ch)
    return (
        (0x4E00 <= o <= 0x9FFF)
        or (0x3400 <= o <= 0x4DBF)
        or (0x3000 <= o <= 0x303F)
        or (0x3040 <= o <= 0x309F)
        or (0x30A0 <= o <= 0x30FF)
        or (0x31F0 <= o <= 0x31FF)
    )


def _utf8_len(text: str) -> int:
    return len((text or "").encode("utf-8"))


def preprocess_captions(full_text: str) -> str:
    """Normalize LiveCaptions dump before sentence split."""
    t = full_text or ""
    t = _RE_ACRONYM.sub(r"\1\2", t)
    t = _RE_ACRONYM_WORDS.sub(r"\1 \2", t)
    t = _RE_PUNC_SPACE.sub(r"\1 ", t)
    t = _RE_CJ_PUNC.sub(r"\1", t)
    t = replace_newlines(t, MEDIUM_THRESHOLD)
    return t


def replace_newlines(text: str, byte_threshold: int) -> str:
    splits = (text or "").split("\n")
    out = []
    for i, part in enumerate(splits):
        part = part.strip()
        if i < len(splits) - 1 and part:
            last = part[-1]
            if _utf8_len(part) >= byte_threshold:
                part += "。" if _is_cj_char(last) else ". "
            else:
                part += "——" if _is_cj_char(last) else "—"
        out.append(part)
    return "".join(out)


def shorten_display(text: str, max_byte_length: int = VERYLONG_THRESHOLD) -> str:
    text = text or ""
    seps = PUNC_EOS + PUNC_COMMA
    while _utf8_len(text) >= max_byte_length:
        idx = -1
        for i, ch in enumerate(text):
            if ch in seps:
                idx = i
                break
        if idx < 0 or idx + 1 >= len(text):
            break
        text = text[idx + 1 :]
    return text


def _last_eos_index(text: str) -> int:
    """Index of last end-of-sentence punct, or -1."""
    last = -1
    for i, ch in enumerate(text):
        if ch in PUNC_EOS:
            last = i
    return last


def _ends_with_eos(text: str) -> bool:
    return bool(text) and text[-1] in PUNC_EOS


def _strip_trailing_punc(text: str) -> str:
    t = (text or "").strip()
    while t and t[-1] in (PUNC_EOS + PUNC_COMMA + " "):
        t = t[:-1].rstrip()
    return t


def _normalize_for_match(text: str) -> str:
    """Lowercase + collapse space + strip trailing punct (utterance id)."""
    t = " ".join((text or "").split()).strip().lower()
    return _strip_trailing_punc(t)


def text_similarity(a: str, b: str) -> float:
    """Prefix-friendly similarity (0..1), port of LCT TextUtil.Similarity."""
    a = _normalize_for_match(a)
    b = _normalize_for_match(b)
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    if a.startswith(b) or b.startswith(a):
        return 1.0
    # cheap char-level ratio (no full Levenshtein for long strings)
    if len(a) > 80 or len(b) > 80:
        # compare heads — growing captions share the start
        n = min(48, len(a), len(b))
        same = sum(1 for i in range(n) if a[i] == b[i])
        return same / max(n, 1)
    # Levenshtein on short strings
    la, lb = len(a), len(b)
    if la > lb:
        a, b = b, a
        la, lb = lb, la
    prev = list(range(la + 1))
    for j, cb in enumerate(b, 1):
        cur = [j]
        for i, ca in enumerate(a, 1):
            ins = cur[i - 1] + 1
            dele = prev[i] + 1
            sub = prev[i - 1] + (0 if ca == cb else 1)
            cur.append(min(ins, dele, sub))
        prev = cur
    dist = prev[la]
    return 1.0 - (dist / max(lb, 1))


def should_enqueue_caption(
    *,
    new_norm: str,
    last_norm: str,
    since_last_s: float,
    min_interval_s: float,
    blocked: bool = False,
) -> bool:
    """
    True when a caption line should hit the translator.

    Same normalized text (video paused, Live Captions repeating the last
    line, or only spaces/punctuation changed) is not a new request.
    ``blocked`` is the Google 429 cooldown.
    """
    if blocked or not new_norm:
        return False
    if new_norm == last_norm:
        return False
    if since_last_s < min_interval_s:
        return False
    return True


def is_same_utterance(prev: str, curr: str, threshold: float = 0.55) -> bool:
    """
    True if curr is a revision/growth of prev (LiveCaptions partial stream).

    Handles false mid-stream periods: "The item." → "The item that we…"
    """
    if not prev or not curr:
        return False
    if text_similarity(prev, curr) >= threshold:
        return True
    pa, ca = _normalize_for_match(prev), _normalize_for_match(curr)
    pw, cw = pa.split(), ca.split()
    if not pw or not cw:
        return False
    take = min(3, len(pw), len(cw))
    if pw[:take] != cw[:take]:
        return False
    # Same start + one is growth of the other (word count)
    return min(len(pw), len(cw)) >= take


# ã/õ are Portuguese. ç also appears in French, so it does not decide alone.
_PT_ONLY_LETTER = re.compile(r"[ãõ]")
_PT_ACCENT = re.compile(r"[áéíóúàâêôãõ]")
_PT_SUFFIX = re.compile(r"(?:ção|ções|mente|arei|aremos|avam)$", re.IGNORECASE)
_CAPTION_WORD = re.compile(r"[0-9A-Za-zÀ-ÿ]+")
# Closed class that is rare in English and in Spanish. Not a dictionary:
# a short unmarked fragment stays on the translator.
_PT_PROOF = frozenset(
    {
        "não",
        "nao",
        "você",
        "voce",
        "vocês",
        "voces",
        "neste",
        "nesta",
        "nesse",
        "nessa",
        "deste",
        "desta",
        "desse",
        "dessa",
        "naquele",
        "naquela",
        "naqueles",
        "naquelas",
        "também",
        "tambem",
        "isso",
        "obrigado",
        "obrigada",
        "então",
        "entao",
        "estão",
        "estao",
        "são",
        "sao",
        "uma",
        "seu",
        "sua",
        "seus",
        "suas",
        "meu",
        "minha",
        "meus",
        "minhas",
        "pelo",
        "pela",
        "pelos",
        "pelas",
        "numa",
        "dele",
        "dela",
        "deles",
        "delas",
        "nele",
        "nela",
        "aqui",
        "hoje",
        "ainda",
        "muito",
        "fazer",
        "feito",
        "nossa",
        "nosso",
        "nossas",
        "nossos",
        "gente",
        "vou",
        "vai",
        "vamos",
        "tem",
        "têm",
        "foi",
        "pode",
        "podem",
        "coisa",
        "coisas",
        "tudo",
        "todos",
        "todas",
        "maneira",
        "maneiras",
        "prática",
        "práticas",
        "pratica",
        "praticas",
    }
)
_EN_PROOF = frozenset(
    {
        "the",
        "and",
        "you",
        "that",
        "this",
        "with",
        "for",
        "from",
        "have",
        "has",
        "was",
        "were",
        "are",
        "but",
        "not",
        "what",
        "when",
        "where",
        "how",
        "they",
        "their",
        "your",
        "will",
        "would",
        "could",
        "should",
        "about",
        "there",
        "here",
        "just",
        "like",
        "hello",
        "thanks",
        "please",
        "today",
        "everyone",
        "welcome",
        "show",
        "going",
        "want",
        "because",
        "which",
        "into",
        "than",
        "then",
        "them",
        "these",
        "those",
        "our",
        "been",
        "can",
        "need",
        "who",
        "why",
        "yes",
        "yeah",
        "we",
        "he",
        "she",
        "to",
        "of",
        "in",
        "on",
        "is",
        "be",
        "an",
        "or",
        "if",
    }
)


def _caption_target_is_portuguese(lang: str) -> bool:
    code = (lang or "").strip().lower().replace("_", "-")
    return code == "pt" or code.startswith("pt-") or code == "br"


def looks_like_portuguese(text: str) -> bool:
    """
    True when a caption is already Portuguese.

    English (including an English line that only mentions São Paulo) stays
    False so it still goes through the translator. A short fragment with no
    Portuguese marker also stays False.
    """
    raw = text or ""
    words = [w.lower() for w in _CAPTION_WORD.findall(raw) if not w.isdigit()]
    if not words:
        return False
    pt = sum(1 for w in words if w in _PT_PROOF)
    en = sum(1 for w in words if w in _EN_PROOF)
    only_pt = _PT_ONLY_LETTER.search(raw) is not None
    if en >= 2 and pt == 0:
        return False
    if en >= 1 and pt == 0 and not only_pt:
        return False
    if only_pt and en == 0:
        return True
    if pt >= 2 and en == 0:
        return True
    if pt >= 1 and en == 0 and _PT_ACCENT.search(raw) and len(words) >= 2:
        return True
    if en == 0 and len(words) >= 4 and any(_PT_SUFFIX.search(w) for w in words):
        return True
    if pt >= 1 and en == 0 and len(words) == 1 and len(words[0]) >= 5:
        return True
    return False


def caption_is_ready_portuguese(text: str, target_lang: str) -> bool:
    """Windows text can replace a translation only when the target is Portuguese."""
    if not _caption_target_is_portuguese(target_lang):
        return False
    return looks_like_portuguese(text)


def _lang_code(lang: str) -> str:
    code = (lang or "").strip().lower().replace("_", "-")
    if code == "br" or code.startswith("pt"):
        return "pt"
    if code.startswith("en"):
        return "en"
    return code


def looks_like_english(text: str) -> bool:
    """True when a caption is English and not already Portuguese."""
    raw = text or ""
    if looks_like_portuguese(raw):
        return False
    words = [w.lower() for w in _CAPTION_WORD.findall(raw) if not w.isdigit()]
    if len(words) < 3:
        return False
    en = sum(1 for w in words if w in _EN_PROOF)
    if en >= 2:
        return True
    if en >= 1 and len(words) >= 5:
        return True
    return False


def caption_direction(src: str, tgt: str, text: str) -> tuple[str, str]:
    """
    Direction for this scraped line.

    The configured pair follows the voice swap. Windows often stays in
    English, so a pt→en pair would ask Groq to translate English into
    English and the page shows "devolveu o mesmo texto". A line that is
    not Portuguese is then translated en→pt. A real Portuguese line keeps
    the configured pair.
    """
    src_c = _lang_code(src)
    tgt_c = _lang_code(tgt)
    if not src_c or not tgt_c or src_c == tgt_c:
        return src, tgt
    if looks_like_portuguese(text):
        return src, tgt
    if tgt_c == "en" and src_c != "en":
        if looks_like_english(text) or _utf8_len(text or "") >= SHORT_THRESHOLD:
            return tgt, src
    return src, tgt


def caption_rate_blocked(
    *,
    now: float,
    block_until: float,
    text: str,
    target_lang: str,
) -> bool:
    """Google cooldown blocks API captions. Portuguese from Windows does not wait."""
    if now >= block_until:
        return False
    return not caption_is_ready_portuguese(text, target_lang)


# How often a growing Portuguese caption is pushed to the page.
# The longer wait is only for lines that still call Groq or Google.
_WINDOWS_PT_INTERVAL_S = 0.2


def caption_payload(full_text: str, latest: str, target_lang: str) -> str:
    """
    Text to show for this scrape.

    Windows Legenda Instantânea already in Portuguese is the whole block on
    screen. English captions stay on the last sentence, which is what the
    translator receives.
    """
    full = (full_text or "").strip()
    tail = (latest or "").strip()
    if caption_is_ready_portuguese(full, target_lang):
        return full
    return tail


_SENTENCE_BREAK = re.compile(r"(?<=[.!?。？！])\s+")


def _translation_landed(text: str) -> bool:
    """True when the other column already has a real translation."""
    cleaned = (text or "").strip()
    if not cleaned:
        return False
    if cleaned.startswith("[ERROR]") or cleaned.startswith("[!"):
        return False
    return True


def caption_lines_to_show(full_text: str, target_lang: str) -> list[str]:
    """
    Lines from one CaptionsTextBlock scrape.

    Portuguese from Windows is the whole block. English is each finished
    sentence plus the live tail. A false period ("The item." growing into
    "The item that we discussed") stays one line. A finished piece shorter
    than SHORT_THRESHOLD is dropped. The live tail stays when it has at
    least four characters, so a short start can still grow in place.
    """
    full = (full_text or "").strip()
    if not full:
        return []
    if caption_is_ready_portuguese(full, target_lang):
        return [full]
    parts = [p.strip() for p in _SENTENCE_BREAK.split(full) if p and p.strip()]
    if not parts:
        return []
    merged: list[str] = []
    for part in parts:
        if merged and is_same_utterance(merged[-1], part):
            if len(part) >= len(merged[-1]):
                merged[-1] = part
            continue
        merged.append(part)
    out: list[str] = []
    last = len(merged) - 1
    for index, part in enumerate(merged):
        limit = 4 if index == last else SHORT_THRESHOLD
        if _utf8_len(part) < limit:
            continue
        out.append(part)
    return out


# --------------------------------------------------------------------------- #
# Win32 helpers
# --------------------------------------------------------------------------- #
def _user32():
    import ctypes

    return ctypes.windll.user32


# SW_MINIMIZE parks the HWND at about (-32000, 0). Live Captions remembers
# that spot, so the next start flashes on screen and vanishes. UI Automation
# then loses CaptionsTextBlock and the sync loop used to taskkill + relaunch.
MINIMIZE_POISON = -30000
# Off-screen park that is NOT the minimize sentinel (UIA tree stays alive).
PARK_X, PARK_Y, PARK_W, PARK_H = -2400, 80, 640, 180
VISIBLE_X, VISIBLE_Y, VISIBLE_W, VISIBLE_H = 800, 600, 600, 200
_GWL_EXSTYLE = -20
_WS_EX_TOOLWINDOW = 0x00000080
_SW_RESTORE = 9
_SW_SHOW = 5


def rect_needs_onscreen_fix(x: int, y: int, width: int, height: int) -> bool:
    """True when the window is the minimize sentinel or too small to read."""
    if width < 100 or height < 100:
        return True
    if x <= MINIMIZE_POISON or y <= MINIMIZE_POISON:
        return True
    return False


def caption_window_action(
    x: int, y: int, width: int, height: int, *, hide: bool
) -> str:
    """Where the Live Captions window should sit.

    ``park`` — the caller asked to hide it. The off-screen park stays a
    deliberate hide, not a broken rectangle.
    ``restore`` — minimized, tiny, or parked far left (the old -2400 spot).
    Windows stops drawing Legenda Instantânea there, so the scrape goes empty.
    A normal left monitor (around -1920) is left alone.
    ``keep`` — already on a screen.
    """
    if hide:
        return "park"
    if rect_needs_onscreen_fix(x, y, width, height):
        return "restore"
    # The old hide used MoveWindow(-2400, 80, 640, 180). Match that size so a
    # real window on a monitor further left (x around -2560) is not pulled in.
    parked = (
        x <= -2200
        and abs(width - PARK_W) <= 80
        and abs(height - PARK_H) <= 40
    )
    if parked or y <= -2200:
        return "restore"
    return "keep"


def relaunch_decision(
    *,
    window_ok: bool,
    process_running: bool,
    elapsed_s: float,
    min_interval_s: float = 3.0,
) -> str:
    """
    What to do when the caption window is missing.

    ``ok`` — window is readable.
    ``reattach`` — process still up; find the HWND again, never taskkill.
    ``wait`` — process is gone but the last launch was too recent.
    ``relaunch`` — process is gone and the backoff elapsed.
    """
    if window_ok:
        return "ok"
    if process_running:
        return "reattach"
    if elapsed_s < min_interval_s:
        return "wait"
    return "relaunch"


def _clear_toolwindow(hwnd: int) -> None:
    """Drop WS_EX_TOOLWINDOW left by the old hide path."""
    if not hwnd:
        return
    user32 = _user32()
    ex = user32.GetWindowLongW(hwnd, _GWL_EXSTYLE)
    if ex & _WS_EX_TOOLWINDOW:
        user32.SetWindowLongW(hwnd, _GWL_EXSTYLE, ex & ~_WS_EX_TOOLWINDOW)


def _restore_if_iconic(hwnd: int) -> None:
    if not hwnd:
        return
    user32 = _user32()
    try:
        iconic = bool(user32.IsIconic(hwnd))
    except Exception:
        iconic = False
    if iconic:
        user32.ShowWindow(hwnd, _SW_RESTORE)


def _kill_livecaptions_processes() -> None:
    """Force-close any running LiveCaptions.exe (taskkill)."""
    if not is_windows():
        return
    try:
        subprocess.run(
            ["taskkill", "/F", "/IM", f"{PROCESS_NAME}.exe"],
            capture_output=True,
            timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception:
        pass


# --------------------------------------------------------------------------- #
# LiveCaptions UIA reader
# --------------------------------------------------------------------------- #
class LiveCaptionsReader:
    """Launch LiveCaptions and read CaptionsTextBlock via UI Automation."""

    def __init__(self):
        self._window = None  # uiautomation Control
        self._text_block = None
        self._pid: Optional[int] = None
        self._hidden = False
        self._last_spawn_t = 0.0

    @property
    def hwnd(self) -> int:
        w = self._window
        if w is None:
            return 0
        try:
            return int(w.NativeWindowHandle or 0)
        except Exception:
            return 0

    def launch(self, hide: bool = False, timeout_s: float = 15.0) -> None:
        """
        Attach to a running Live Captions window, or start one.

        Never taskkills a live process. Killing + SW_MINIMIZE was the
        open/close flicker and left the TUI strip without text.
        """
        if not is_windows():
            raise LiveCaptionsError("LiveCaptions only runs on Windows.")
        if not uia_available():
            raise LiveCaptionsError(
                "Pacote 'uiautomation' ausente. Instale: pip install uiautomation"
            )

        if self._reattach():
            self._prepare_window(hide)
            return

        if not self.process_running():
            self._spawn()
        # Process already up but HWND not visible yet (first paint / consent).
        # Wait. Do not spawn a second copy — Windows closes the duplicate.

        deadline = time.time() + timeout_s
        while time.time() < deadline:
            if self._reattach():
                self._prepare_window(hide)
                return
            time.sleep(0.15)
        raise LiveCaptionsError(
            f"Falha ao abrir janela LiveCaptions (ClassName={WINDOW_CLASS})."
        )

    def _spawn(self) -> None:
        """Start LiveCaptions.exe. Does not kill an existing instance."""
        self._last_spawn_t = time.monotonic()
        try:
            proc = subprocess.Popen(
                [PROCESS_NAME],
                shell=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self._pid = proc.pid
            return
        except FileNotFoundError:
            pass
        for candidate in (
            r"C:\Windows\System32\LiveCaptions.exe",
            r"C:\Windows\LiveCaptions.exe",
        ):
            try:
                proc = subprocess.Popen(
                    [candidate],
                    shell=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                self._pid = proc.pid
                return
            except FileNotFoundError:
                continue
        raise LiveCaptionsError(
            "LiveCaptions.exe não encontrado. "
            "Requer Windows 11 22H2+ com Live Captions."
        )

    def _reattach(self) -> bool:
        """Bind ``_window`` to the existing LiveCaptions HWND. No process kill."""
        if not uia_available():
            return False
        import uiautomation as auto

        window = None
        try:
            found = auto.WindowControl(ClassName=WINDOW_CLASS, searchDepth=1)
            if found.Exists(0, 0):
                window = found
        except Exception:
            window = None
        if window is None:
            try:
                root = auto.GetRootControl()
                for child in root.GetChildren():
                    try:
                        if (
                            getattr(child, "ClassName", "") == WINDOW_CLASS
                            or "Live Caption" in (child.Name or "")
                            or "Legendas" in (child.Name or "")
                        ):
                            if child.Exists(0, 0):
                                window = child
                                break
                    except Exception:
                        continue
            except Exception:
                window = None
        if window is None:
            return False
        self._window = window
        self._text_block = None
        return True

    def process_running(self) -> bool:
        """True when LiveCaptions.exe is in the process list (window may be hidden)."""
        if not is_windows():
            return False
        try:
            result = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq LiveCaptions.exe", "/NH"],
                capture_output=True,
                timeout=4,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            out = (result.stdout or b"").decode("utf-8", "replace").lower()
            return "livecaptions.exe" in out
        except Exception:
            return False

    def seconds_since_spawn(self) -> float:
        if not self._last_spawn_t:
            return 1e9
        return time.monotonic() - self._last_spawn_t

    def _window_rect(self):
        """Return (x, y, width, height) or None."""
        hwnd = self.hwnd
        if not hwnd:
            return None
        import ctypes
        from ctypes import wintypes

        class RECT(ctypes.Structure):
            _fields_ = [
                ("left", wintypes.LONG),
                ("top", wintypes.LONG),
                ("right", wintypes.LONG),
                ("bottom", wintypes.LONG),
            ]

        rect = RECT()
        if not _user32().GetWindowRect(hwnd, ctypes.byref(rect)):
            return None
        return (
            int(rect.left),
            int(rect.top),
            int(rect.right - rect.left),
            int(rect.bottom - rect.top),
        )

    def _fix_window_geometry(self) -> None:
        """
        Pull the window back only from the minimize sentinel or a tiny size.

        A merely negative X is the intentional off-screen park and must stay.
        """
        if self._hidden:
            return
        hwnd = self.hwnd
        got = self._window_rect()
        if not hwnd or got is None:
            return
        x, y, width, height = got
        if rect_needs_onscreen_fix(x, y, width, height):
            _user32().MoveWindow(
                hwnd, VISIBLE_X, VISIBLE_Y, VISIBLE_W, VISIBLE_H, True
            )

    def _prepare_window(self, hide: bool) -> None:
        """Undo a previous minimize, then park only when hide was asked."""
        self._text_block = None
        hwnd = self.hwnd
        if hwnd:
            try:
                _clear_toolwindow(hwnd)
                _restore_if_iconic(hwnd)
            except Exception:
                pass
        self._hidden = False
        self._fix_window_geometry()
        got = self._window_rect()
        if got is None:
            action = "park" if hide else "keep"
        else:
            action = caption_window_action(*got, hide=hide)
        if action == "park":
            self.hide()
        elif action == "restore":
            self.restore()
        else:
            self._hidden = False
        self._wait_text_block(4.0)

    def ensure_visible(self) -> None:
        """Bring a parked window back. An explicit [lc hide] stays parked."""
        if self._hidden:
            return
        got = self._window_rect()
        if not got:
            return
        if caption_window_action(*got, hide=False) == "restore":
            self.place_onscreen(focus=False)

    def _wait_text_block(self, timeout_s: float) -> bool:
        """True once CaptionsTextBlock answers. Does not relaunch."""
        deadline = time.time() + max(0.2, timeout_s)
        while time.time() < deadline:
            try:
                self.get_captions()
                return True
            except Exception:
                time.sleep(0.2)
        return False

    def hide(self) -> None:
        """Park off-screen. The process and the UIA text block stay alive."""
        hwnd = self.hwnd
        if not hwnd:
            return
        try:
            _clear_toolwindow(hwnd)
            _restore_if_iconic(hwnd)
            _user32().MoveWindow(hwnd, PARK_X, PARK_Y, PARK_W, PARK_H, True)
            self._hidden = True
        except Exception:
            pass

    def place_onscreen(self, *, focus: bool) -> None:
        """Move the window back. Focus only when the user asked to see it."""
        hwnd = self.hwnd
        if not hwnd and not self._reattach():
            return
        hwnd = self.hwnd
        if not hwnd:
            return
        try:
            _clear_toolwindow(hwnd)
            _restore_if_iconic(hwnd)
            user32 = _user32()
            user32.MoveWindow(
                hwnd, VISIBLE_X, VISIBLE_Y, VISIBLE_W, VISIBLE_H, True
            )
            user32.ShowWindow(hwnd, _SW_SHOW)
            if focus:
                user32.SetForegroundWindow(hwnd)
            self._hidden = False
        except Exception:
            pass

    def restore(self) -> None:
        self.place_onscreen(focus=True)

    def is_hidden(self) -> bool:
        return self._hidden

    def alive(self) -> bool:
        """True when the bound window still exists. Rebinds once if the cache died."""
        w = self._window
        if w is not None:
            try:
                if bool(w.Exists(0, 0)):
                    return True
            except Exception:
                pass
        return self._reattach()

    def get_captions(self) -> str:
        """Return current captions text (Name of CaptionsTextBlock)."""
        if not self.alive():
            raise LiveCaptionsError("LiveCaptions window gone")
        import uiautomation as auto

        if self._text_block is None:
            try:
                self._text_block = self._window.TextControl(
                    AutomationId=CAPTIONS_AUTOMATION_ID
                )
                if not self._text_block.Exists(0.5, 0.1):
                    # Broader search
                    self._text_block = auto.TextControl(
                        searchFromControl=self._window,
                        AutomationId=CAPTIONS_AUTOMATION_ID,
                    )
            except Exception as exc:
                self._text_block = None
                raise LiveCaptionsError(f"CaptionsTextBlock: {exc}") from exc
        try:
            if not self._text_block.Exists(0, 0):
                self._text_block = None
                raise LiveCaptionsError("CaptionsTextBlock unavailable")
            name = self._text_block.Name
            return name or ""
        except LiveCaptionsError:
            raise
        except Exception as exc:
            self._text_block = None
            raise LiveCaptionsError(str(exc)) from exc

    def kill(self) -> None:
        self._window = None
        self._text_block = None
        _kill_livecaptions_processes()


# --------------------------------------------------------------------------- #
# CaptionService — sync + translate threads
# --------------------------------------------------------------------------- #
DisplayCallback = Callable[[dict], None]
# dict keys: status, original, translated, original_live, error, paused


class CaptionService:
    """
    Background LiveCaptions → translate → on_display(dict).

    ``on_display`` is called from worker threads; TUI must use call_from_thread.

    Uses a **dedicated** translator with caption language pair (default:
    inverted voice pair so EN captions → PT when voice is BR→EN).
    """

    def __init__(
        self,
        config,
        translator=None,
        on_display: Optional[DisplayCallback] = None,
        *,
        log_to_ui: bool = True,
        session_id: Optional[str] = None,
        phrase_cache=None,
        pipeline=None,
    ):
        self.cfg = config
        # `translator` arg kept for API compat; captions use dedicated instance.
        self._voice_translator = translator
        self.on_display = on_display
        self.log_to_ui = log_to_ui
        self.session_id = session_id
        self.phrase_cache = phrase_cache
        self.pipeline = pipeline

        self._reader = LiveCaptionsReader()
        self._stop = threading.Event()
        self._paused = False
        self._pending: queue.Queue = queue.Queue()
        self._threads: list[threading.Thread] = []
        self._lock = threading.Lock()
        self._started = False
        self._last_original = ""
        self._last_translated = ""
        self._last_live = ""
        self._status = "idle"
        self._error: Optional[str] = None
        self._caption_src, self._caption_tgt = caption_lang_pair(config)
        self.translator = build_caption_translator(
            config, self._caption_src, self._caption_tgt
        )
        # Utterance state: grow/revise one open block; log only when stable/final
        self._open_src = ""
        self._open_tgt = ""
        self._open_from_cache = False
        self._open_direct = False
        self._open_n = 0
        self._open_chunk = 0
        self._windows_persisted = False
        self._last_was_direct = False
        self._last_logged_src = ""
        self._last_logged_n = 0
        self._last_logged_chunk = 0
        self._lc_seq = 0
        self._last_partial_translate_t = 0.0
        self._lc_hold_norm = ""
        self._lc_hold_text = ""
        self._lc_hold_kind = "partial"
        self._lc_sent_norm = ""
        self._lc_sent_t = 0.0
        self._lc_stable_queued = False
        self._last_api_norm = ""
        self._caption_on_page = False
        self._needs_page_retry = False
        self._flushed_norms: list[str] = []
        self._flushed_set: set[str] = set()
        self._lc_sent_text = ""
        self._direction_translators: dict[tuple[str, str], object] = {}
        self._active_cap_src = ""
        self._active_cap_tgt = ""
        self._visible_check_t = 0.0
        self._google_block_until = 0.0
        self._local_chunk_cursor = 0  # fallback when no pipeline
        self._last_translate_s = 0.0
        self._last_translate_engine = "unknown"
        self._last_scrape_note = ""
        self._last_scrape_note_t = 0.0

    # -- public API -------------------------------------------------------- #
    def bind(
        self,
        *,
        session_id: Optional[str] = None,
        phrase_cache=None,
        pipeline=None,
    ) -> None:
        """Attach session / cache / pipeline after construction (main.py)."""
        if session_id is not None:
            self.session_id = session_id
        if phrase_cache is not None:
            self.phrase_cache = phrase_cache
        if pipeline is not None:
            self.pipeline = pipeline
            if self.session_id is None:
                self.session_id = getattr(pipeline, "session_id", None)
            if self.phrase_cache is None:
                self.phrase_cache = getattr(pipeline, "phrase_cache", None)
        self._warmup_caption_cache()

    def _warmup_caption_cache(self) -> None:
        """Load translation_pairs + LC chunks for caption lang pair into RAM.

        Also warms the **reverse** direction (e.g. PT→EN when LC is EN→PT)
        so inverted pairs stored from LC are available for voice HIT.
        """
        cache = self.phrase_cache
        if cache is None or not getattr(cache, "enabled", False):
            return
        try:
            src, tgt = caption_lang_pair(self.cfg)
            n = cache.warmup(src, tgt, chunk_origin="livecaptions")
            n_rev = 0
            if bool(getattr(self.cfg, "PHRASE_CACHE_LC_ALSO_REVERSE", True)):
                if (src or "").lower() != (tgt or "").lower():
                    # Reverse pairs live in translation_pairs (no LC chunk origin)
                    n_rev = cache.warmup(tgt, src, chunk_origin=None)
            if getattr(self.cfg, "PHRASE_CACHE_LOG", True) or getattr(
                self.cfg, "VERBOSE", False
            ):
                extra = f" · rev {tgt}→{src}: {n_rev}" if n_rev else ""
                ui.dim(
                    f"LC phrase cache warm-up {src}→{tgt}: {n} pair(s){extra}",
                    indent=0,
                    panel="app",
                )
        except Exception:
            pass

    def is_running(self) -> bool:
        return self._started and not self._stop.is_set()

    def is_paused(self) -> bool:
        return self._paused

    def set_display_callback(self, cb: Optional[DisplayCallback]) -> None:
        self.on_display = cb

    def start(self) -> None:
        if self._started:
            return
        if not getattr(self.cfg, "LIVE_CAPTIONS_ENABLED", True):
            self._emit(
                status="disabled",
                error="LIVE_CAPTIONS_ENABLED=false",
            )
            return
        if not is_windows():
            self._emit(status="error", error="Só Windows")
            return

        self._stop.clear()
        self._started = True
        self._status = "starting"
        self._emit(status="starting")

        t = threading.Thread(
            target=self._bootstrap,
            name="livecaptions-boot",
            daemon=True,
        )
        self._threads.append(t)
        t.start()

    def stop(self) -> None:
        self._stop.set()
        self._started = False
        try:
            self._commit_open_to_log()
        except Exception:
            pass
        try:
            hide = bool(getattr(self.cfg, "LIVE_CAPTIONS_HIDE_WINDOW", False))
            # Leave LiveCaptions running unless configured to kill.
            # When we are not hiding it, put the window back on screen so
            # quitting LiveLingo does not leave Legenda Instantânea parked.
            if bool(getattr(self.cfg, "LIVE_CAPTIONS_KILL_ON_EXIT", False)):
                self._reader.kill()
            elif not hide:
                self._reader.restore()
        except Exception:
            pass
        self._status = "stopped"
        self._emit(status="stopped")

    def pause(self) -> None:
        """Stop reading and take the Windows caption window off the screen."""
        self._paused = True
        try:
            self._commit_open_to_log()
        except Exception:
            pass
        try:
            self._reader.hide()
        except Exception:
            pass
        self._emit(status="paused", paused=True)

    def resume(self) -> None:
        """Read again. Bring the window back unless the user parks it on purpose."""
        hide_pref = bool(getattr(self.cfg, "LIVE_CAPTIONS_HIDE_WINDOW", False))
        if not hide_pref:
            try:
                self._reader.restore()
            except Exception:
                pass
        self._paused = False
        self._emit(status="running", paused=False, error=None)

    def toggle_pause(self) -> bool:
        if self._paused:
            self.resume()
        else:
            self.pause()
        return self._paused

    def show_window(self) -> None:
        try:
            self._reader.restore()
            self._emit(status=self._status)
        except Exception as exc:
            self._emit(status="error", error=str(exc))

    def hide_window(self) -> None:
        try:
            self._reader.hide()
            self._emit(status=self._status)
        except Exception as exc:
            self._emit(status="error", error=str(exc))

    def snapshot(self) -> dict:
        src, tgt = self._ensure_lang_pair()
        return {
            "status": self._status,
            "original": self._last_original,
            "translated": self._last_translated,
            "original_live": self._last_live,
            "error": self._error,
            "paused": self._paused,
            "running": self.is_running(),
            "hidden": self._reader.is_hidden(),
            "caption_source_lang": src,
            "caption_target_lang": tgt,
        }

    def _ensure_lang_pair(self) -> tuple[str, str]:
        """Refresh caption pair if voice [g] swap / config changed."""
        src, tgt = caption_lang_pair(self.cfg)
        if (src, tgt) != (self._caption_src, self._caption_tgt):
            self._caption_src, self._caption_tgt = src, tgt
            try:
                self.translator = build_caption_translator(self.cfg, src, tgt)
            except Exception:
                pass
        return src, tgt

    # -- internal ---------------------------------------------------------- #
    def _emit(self, **kwargs) -> None:
        data = self.snapshot()
        data.update(kwargs)
        if "original" in kwargs:
            self._last_original = kwargs["original"] or ""
        if "translated" in kwargs:
            self._last_translated = kwargs["translated"] or ""
        if "original_live" in kwargs:
            self._last_live = kwargs["original_live"] or ""
        if "status" in kwargs:
            self._status = kwargs["status"]
        if "error" in kwargs:
            self._error = kwargs["error"]
        if "paused" in kwargs:
            self._paused = bool(kwargs["paused"])
        cb = self.on_display
        if cb is not None:
            try:
                cb(data)
            except Exception:
                pass

    def _note_scrape(self, status: str, error: str) -> None:
        """Push a scrape/window error to the strip, at most once every 3s."""
        now = time.monotonic()
        key = f"{status}:{error}"
        if key == self._last_scrape_note and (now - self._last_scrape_note_t) < 3.0:
            return
        self._last_scrape_note = key
        self._last_scrape_note_t = now
        self._emit(status=status, error=error)

    def _bootstrap(self) -> None:
        hide = bool(getattr(self.cfg, "LIVE_CAPTIONS_HIDE_WINDOW", False))
        try:
            self._reader.launch(hide=hide)
        except Exception as exc:
            self._started = False
            self._emit(status="error", error=str(exc))
            ui.warn(f"LiveCaptions: {exc}", indent=0, panel="app")
            return

        self._status = "running"
        src, tgt = self._ensure_lang_pair()
        self._emit(status="running", error=None)
        pair = f"{src.upper()}→{tgt.upper()}"
        ui.info(
            f"LiveCaptions ON — scrape OK · traduz {pair} "
            "(legenda fixa; a escuta segue o par da voz).",
            indent=0,
            panel="app",
        )
        ui.dim(
            "Dica: idioma de fala no LiveCaptions (⚙️ Windows) deve bater com "
            f"LC source ({src}). A janela do Windows fica na tela, para a "
            "Legenda Instantânea continuar desenhando. "
            "[lc hide] estaciona · [lc show] traz de volta.",
            indent=0,
            panel="app",
        )
        ui.dim(
            "Legenda Instantânea já em português entra direto na tradução, "
            "sem Groq nem Google. Legenda em inglês continua no tradutor.",
            indent=0,
            panel="app",
        )

        t_sync = threading.Thread(
            target=self._sync_loop, name="livecaptions-sync", daemon=True
        )
        t_tr = threading.Thread(
            target=self._translate_loop, name="livecaptions-tr", daemon=True
        )
        self._threads.extend([t_sync, t_tr])
        t_sync.start()
        t_tr.start()

    def _sync_loop(self) -> None:
        """
        Scrape captions → pending queue.

        The page sees each scraped line before the translator returns.
        A paragraph Windows replaces is queued with its row number.

        Queue is coalesced in translate loop (latest wins for same lineage).
        """
        idle_count = 0
        original_caption = ""
        poll_ms = int(getattr(self.cfg, "LIVE_CAPTIONS_POLL_MS", 25) or 25)
        max_idle = int(getattr(self.cfg, "LIVE_CAPTIONS_MAX_IDLE", 50) or 50)
        sleep_s = max(0.01, poll_ms / 1000.0)
        partial_min_s = float(
            getattr(self.cfg, "LIVE_CAPTIONS_PARTIAL_INTERVAL_S", 0.7) or 0.7
        )

        while not self._stop.is_set():
            if self._paused:
                time.sleep(0.1)
                continue
            now_vis = time.monotonic()
            if now_vis >= self._visible_check_t:
                self._visible_check_t = now_vis + 2.0
                try:
                    self._reader.ensure_visible()
                except Exception:
                    pass
            try:
                if not self._reader.alive():
                    decision = relaunch_decision(
                        window_ok=False,
                        process_running=self._reader.process_running(),
                        elapsed_s=self._reader.seconds_since_spawn(),
                    )
                    if decision == "reattach":
                        # Process is up. taskkill here was the open/close loop.
                        self._note_scrape(
                            "running",
                            "LiveCaptions segue aberto, mas a janela sumiu "
                            "do UI Automation. Não vou reiniciar "
                            "(isso abria e fechava a barra). Use [lc show].",
                        )
                        time.sleep(1.0)
                        continue
                    if decision == "wait":
                        time.sleep(0.5)
                        continue
                    self._note_scrape(
                        "restarting",
                        "LiveCaptions fechou — abrindo de novo…",
                    )
                    try:
                        hide = bool(
                            getattr(self.cfg, "LIVE_CAPTIONS_HIDE_WINDOW", False)
                        )
                        self._reader.launch(hide=hide)
                        self._error = None
                        self._emit(status="running", error=None)
                    except Exception as exc:
                        self._note_scrape("error", str(exc))
                        time.sleep(2.0)
                    continue

                full_text = self._reader.get_captions()
            except LiveCaptionsError as exc:
                self._note_scrape("running", str(exc))
                time.sleep(0.2)
                continue
            except Exception as exc:
                self._note_scrape("running", str(exc))
                time.sleep(0.2)
                continue

            try:
                idle_count, original_caption = self._ingest_caption_text(
                    full_text,
                    idle_count,
                    original_caption,
                    partial_min_s,
                    max_idle,
                )
            except Exception as exc:
                self._note_scrape("running", str(exc))
            time.sleep(sleep_s)

    def _ingest_caption_text(
        self,
        full_text: str,
        idle_count: int,
        original_caption: str,
        partial_min_s: float,
        max_idle: int,
    ) -> tuple[int, str]:
        """Show the scrape now, and queue a paragraph the window replaces."""
        had_error = bool(self._error)
        if had_error:
            self._error = None

        if not full_text:
            if had_error:
                self._emit(status="running", error=None)
            return idle_count, original_caption

        full_text = preprocess_captions(full_text)
        lines = caption_lines_to_show(full_text, self._caption_tgt)
        if not lines:
            if had_error:
                self._emit(status="running", error=None)
            return idle_count, original_caption

        if caption_is_ready_portuguese(lines[0], self._caption_tgt):
            return self._ingest_portuguese_block(
                lines[0], idle_count, original_caption, max_idle
            )

        # Sentences Windows already closed must not wait for the live tail.
        for sentence in lines[:-1]:
            self._flush_caption_line(sentence)
        tail = lines[-1]
        if (
            self._open_src
            and not self._open_direct
            and not is_same_utterance(self._open_src, tail)
        ):
            self._flush_caption_line(self._open_src)

        self._preview_english(tail)
        norm = _normalize_for_match(tail)
        if norm != _normalize_for_match(original_caption):
            original_caption = tail
            idle_count = 0
            self._lc_stable_queued = False
        else:
            idle_count += 1
            original_caption = tail
        self._enqueue_live_translation(
            tail, idle_count, max_idle, partial_min_s
        )
        return idle_count, original_caption

    def _ingest_portuguese_block(
        self,
        text: str,
        idle_count: int,
        original_caption: str,
        max_idle: int,
    ) -> tuple[int, str]:
        """Portuguese from Windows is the translation. Paint it on this poll."""
        text = (text or "").strip()
        norm = _normalize_for_match(text)
        changed = bool(norm) and norm != _normalize_for_match(original_caption)
        if changed:
            original_caption = text
            idle_count = 0
            self._lc_stable_queued = False
            try:
                self._publish_windows_portuguese(text, final=False)
            except Exception:
                pass
        else:
            idle_count += 1
            original_caption = text
        now = time.monotonic()
        since = (now - self._lc_sent_t) if self._lc_sent_t else 1e9
        if norm and norm != self._lc_sent_norm and (
            changed or since >= _WINDOWS_PT_INTERVAL_S
        ):
            self._pending.put(("partial", text, int(self._open_n or 0)))
            self._lc_sent_norm = norm
            self._lc_sent_text = text
            self._lc_sent_t = now
            self._last_partial_translate_t = now
        elif (
            idle_count == max_idle
            and norm
            and norm == self._lc_sent_norm
            and not self._lc_stable_queued
        ):
            self._pending.put(("stable", text, int(self._open_n or 0)))
            self._lc_stable_queued = True
        return idle_count, original_caption

    def _preview_english(self, text: str) -> None:
        """Paint the scraped English line before Groq or Google return."""
        text = (text or "").strip()
        if _utf8_len(text) < 4:
            return
        same = (
            bool(self._open_n)
            and bool(self._open_src)
            and not self._open_direct
            and is_same_utterance(self._open_src, text)
        )
        if same and text == self._open_src and self._caption_on_page:
            return
        if same:
            if len(text) > len(self._open_src):
                self._open_src = text
            heard = self._open_src
            tgt = self._open_tgt if _translation_landed(self._open_tgt) else ""
        else:
            with self._lock:
                self._lc_seq += 1
                n = self._lc_seq
            self._open_n = n
            self._open_src = text
            self._open_tgt = ""
            self._open_direct = False
            self._open_from_cache = False
            self._open_chunk = 0
            self._windows_persisted = False
            self._caption_on_page = False
            heard = text
            tgt = ""
        blocked = time.monotonic() < self._google_block_until
        payload: dict = {
            "original": heard,
            "translated": tgt,
            "original_live": shorten_display(heard),
            "status": "error" if blocked else "running",
        }
        if not blocked:
            payload["error"] = None
        self._emit(**payload)
        # Preview must not set _last_api_norm. That flag means the API ran.
        self._paint_caption_row(heard, tgt, log=False, retry_if_hidden=True)

    def _flush_caption_line(self, text: str) -> None:
        """Keep a paragraph Windows replaced, and translate it on its own row."""
        text = (text or "").strip()
        norm = _normalize_for_match(text)
        if not norm or _utf8_len(text) < 4:
            return
        if norm in self._flushed_set:
            return
        if (
            self._open_n
            and self._open_src
            and not self._open_direct
            and is_same_utterance(self._open_src, text)
        ):
            if len(text) > len(self._open_src):
                self._open_src = text
            heard = self._open_src
            n = int(self._open_n)
            tgt = self._open_tgt if _translation_landed(self._open_tgt) else ""
            self._paint_caption_row(heard, tgt, log=False, retry_if_hidden=True)
            self._open_n = 0
            self._open_src = ""
            self._open_tgt = ""
            self._open_from_cache = False
            self._open_direct = False
            self._caption_on_page = False
            queued = heard
        else:
            with self._lock:
                self._lc_seq += 1
                n = self._lc_seq
            queued = text
            try:
                ui.caption_pair(n, text, "", panel="lc")
            except Exception:
                pass
        self._flushed_set.add(norm)
        self._flushed_norms.append(norm)
        if len(self._flushed_norms) > 80:
            self._flushed_norms = self._flushed_norms[-80:]
            self._flushed_set = set(self._flushed_norms)
        self._pending.put(("final", queued, n))

    def _enqueue_live_translation(
        self,
        text: str,
        idle_count: int,
        max_idle: int,
        partial_min_s: float,
    ) -> None:
        """First sight goes now. Growth waits out the partial interval."""
        text = (self._open_src or text or "").strip()
        norm = _normalize_for_match(text)
        n = int(self._open_n or 0)
        if not norm or not n or self._open_direct:
            return
        now = time.monotonic()
        since = (now - self._lc_sent_t) if self._lc_sent_t else 1e9
        same = bool(self._lc_sent_text) and is_same_utterance(
            self._lc_sent_text, text
        )
        if not same:
            self._pending.put(("partial", text, n))
            self._lc_sent_norm = norm
            self._lc_sent_text = text
            self._lc_sent_t = now
            self._lc_stable_queued = False
            self._last_partial_translate_t = now
            return
        if norm != self._lc_sent_norm and since >= partial_min_s:
            self._pending.put(("partial", text, n))
            self._lc_sent_norm = norm
            self._lc_sent_text = text
            self._lc_sent_t = now
            self._last_partial_translate_t = now
            return
        if (
            idle_count == max_idle
            and norm == self._lc_sent_norm
            and not self._lc_stable_queued
        ):
            self._pending.put(("stable", text, n))
            self._lc_stable_queued = True

    def _longer_heard(self, text: str) -> str:
        """A late short result must not replace a row that already grew."""
        current = (self._open_src or "").strip()
        incoming = (text or "").strip()
        if (
            current
            and is_same_utterance(incoming, current)
            and len(current) > len(incoming)
        ):
            return current
        return incoming

    def _translate_loop(self) -> None:
        """
        Translate captions for the strip; log Tradução **once per utterance**.

        - Coalesce queue → only latest text
        - Same growing utterance → update open block, no log spam
        - stable / new utterance / final → commit previous open as [LC n] block
        """
        while not self._stop.is_set():
            try:
                item = self._pending.get(timeout=0.15)
            except queue.Empty:
                continue
            if self._paused or self._stop.is_set():
                continue

            # Coalesce: drain queue, keep latest event (prefer stable/final).
            # A different utterance is put back with its pinned row number.
            kind, text, pinned_n = self._unpack_pending(item)
            best_kind, best_text, best_n = kind, text, pinned_n
            while True:
                try:
                    nxt = self._pending.get_nowait()
                except queue.Empty:
                    break
                k, t, n = self._unpack_pending(nxt)
                if not t:
                    continue
                if is_same_utterance(best_text, t) or not best_text:
                    if k in ("stable", "final"):
                        best_kind = k
                    if len(t) >= len(best_text) or not best_text:
                        best_text = t
                        if n:
                            best_n = n
                    elif n and not best_n:
                        best_n = n
                else:
                    self._pending.put((k, t, n))
                    break

            text = (best_text or "").strip()
            kind = best_kind
            if not text:
                continue
            try:
                self._handle_pending_caption(kind, text, best_n)
            except Exception as exc:
                self._note_scrape("running", str(exc))

    def _handle_pending_caption(
        self, kind: str, text: str, pinned_n: int = 0
    ) -> None:
        """
        Update the open caption. Portuguese from Windows is the translation.

        English still goes through the caption translator. The source line is
        painted before that call, on the row number pinned when it was scraped.
        The Google cooldown does not hold a line Windows already wrote in
        Portuguese, and it does not call the translator.
        """
        text = (text or "").strip()
        if not text:
            return
        _, tgt_lang = self._ensure_lang_pair()
        direct = caption_is_ready_portuguese(text, tgt_lang)
        norm = _normalize_for_match(text)
        if direct:
            # Already on the page. A later pause must not open a second row
            # and must not call the translator. If the first push missed the
            # page, the same line is sent again.
            if norm and norm == self._last_api_norm and self._caption_on_page:
                return
            if (
                self._open_src
                and not self._open_direct
                and not is_same_utterance(self._open_src, text)
            ):
                self._commit_open_to_log()
            self._publish_windows_portuguese(
                text, final=kind in ("stable", "final")
            )
            return
        if caption_rate_blocked(
            now=time.monotonic(),
            block_until=self._google_block_until,
            text=text,
            target_lang=tgt_lang,
        ):
            self._show_source_only(text)
            return

        if norm and norm == self._last_api_norm:
            # Frozen caption (paused video). Do not call the translator again.
            if kind == "stable" and (
                not pinned_n or not self._open_n or pinned_n == self._open_n
            ):
                try:
                    self._commit_open_to_log()
                except Exception:
                    pass
            return

        pinned = int(pinned_n or 0)
        translating_older = bool(
            pinned and self._open_n and pinned != self._open_n
        )
        # New utterance while we still have an open uncommitted block?
        # An older pinned row must not commit the paragraph now on screen.
        if not translating_older:
            if self._open_direct and self._open_src:
                self._persist_windows_line(close=True)
            elif self._open_src and not is_same_utterance(self._open_src, text):
                self._commit_open_to_log()

        # Preview already painted this source. Skip only when a real
        # translation is already on that same row.
        if (
            not translating_older
            and kind == "partial"
            and text == self._open_src
            and _translation_landed(self._open_tgt)
        ):
            return
        if (
            not translating_older
            and _normalize_for_match(text)
            == _normalize_for_match(self._last_logged_src)
            and kind in ("stable", "final")
        ):
            return

        if translating_older:
            n = pinned
            heard = text
            held = ""
        else:
            heard = self._longer_heard(text)
            n = pinned or int(self._open_n or 0)
            if not n:
                with self._lock:
                    self._lc_seq += 1
                    n = self._lc_seq
            self._open_n = n
            self._open_src = heard
            self._open_direct = False
            held = self._open_tgt if _translation_landed(self._open_tgt) else ""
            if not held:
                self._open_tgt = ""
            self._emit(original=heard, translated=held, status="translating")
        self._paint_on_n(n, heard, held)

        self._needs_page_retry = False
        self._last_api_norm = norm
        err_msg = None
        from_cache = False
        try:
            # Only consume [pc force] on stable commits (not mid-stream partials)
            translated, from_cache = self._translate_with_cache(
                text, allow_force=(kind == "stable")
            )
        except Exception as exc:
            from .translate import is_google_rate_limit

            err_msg = str(exc)
            if is_google_rate_limit(err_msg):
                backoff = float(
                    getattr(self.cfg, "LIVE_CAPTIONS_RATE_LIMIT_BACKOFF_S", 20)
                    or 20
                )
                self._google_block_until = time.monotonic() + backoff
                self._drain_pending()
                err_msg = (
                    f"Google limitou as legendas (máx. 5/s). "
                    f"Pausa de {backoff:.0f}s sem novas chamadas. "
                    "A mesma frase parada não será reenviada."
                )
            translated = f"[ERROR] {err_msg}"
            from_cache = False

        if not translating_older and self._open_n not in (0, n):
            translating_older = True
            heard = text
        if translating_older:
            self._finish_displaced(
                n,
                heard,
                translated or "",
                from_cache=bool(from_cache),
                err_msg=err_msg,
                kind=kind,
            )
            return

        heard = self._longer_heard(text)
        self._open_n = n
        self._open_src = heard
        self._open_tgt = translated
        self._open_from_cache = bool(from_cache)
        self._open_direct = False
        if err_msg is None:
            self._emit(
                original=heard,
                translated=translated,
                status="running",
                error=None,
            )
        else:
            self._emit(
                original=heard,
                translated=translated,
                status="error",
                error=err_msg,
            )
        self._paint_on_n(n, heard, translated or "")

        # Commit only on idle/stable — never on every growth/false EOS.
        # New utterance already committed previous open above.
        # Also commit errors so LC log shows Caption + [ERROR] (not Caption-only).
        if kind == "stable" or (
            err_msg is not None and kind in ("stable", "final")
        ):
            self._commit_open_to_log()

    def _paint_on_n(self, n: int, heard: str, translated: str) -> bool:
        """Paint one caption row. Does not allocate a new number."""
        if not n:
            return False
        try:
            delivered = ui.caption_pair(int(n), heard, translated or "", panel="lc")
        except Exception:
            delivered = False
        if self._open_n == n:
            self._caption_on_page = bool(delivered)
            self._needs_page_retry = not delivered
        return bool(delivered)

    def _finish_displaced(
        self,
        n: int,
        heard: str,
        translated: str,
        *,
        from_cache: bool,
        err_msg: Optional[str],
        kind: str,
    ) -> None:
        """Save a paragraph whose row is no longer the live one."""
        self._paint_on_n(n, heard, translated or "")
        if err_msg:
            try:
                ui.warn(
                    f"[LC {n}] falha ao traduzir caption — veja Translated/[ERROR]",
                    panel="app",
                )
            except Exception:
                pass
            return
        if kind not in ("stable", "final"):
            return
        try:
            self._persist_to_db(
                self._alloc_chunk_num(),
                heard,
                translated or "",
                from_cache=bool(from_cache),
            )
        except Exception as exc:
            ui.dim(f"[LC] persist: {exc}", panel="app")
        cache = self.phrase_cache
        if (
            cache is not None
            and getattr(cache, "enabled", False)
            and translated
            and not str(translated).startswith("[ERROR]")
            and not from_cache
        ):
            try:
                cap_src = self._active_cap_src or self._caption_src
                cap_tgt = self._active_cap_tgt or self._caption_tgt
                if not cap_src or not cap_tgt:
                    cap_src, cap_tgt = self._ensure_lang_pair()
                cache.store(cap_src, cap_tgt, heard, translated, from_force=False)
            except Exception:
                pass
        try:
            coach = None
            pipe = getattr(self, "pipeline", None)
            if pipe is not None:
                coach = getattr(pipe, "interview_coach", None)
            if coach is None:
                coach = getattr(self, "interview_coach", None)
            if translated and coach is not None and hasattr(coach, "maybe_handle"):
                coach.maybe_handle(n, heard, translated, force=False)
        except Exception:
            pass

    def _drain_pending(self) -> None:
        """Drop queued caption lines so a 429 is not followed by a burst."""
        while True:
            try:
                self._pending.get_nowait()
            except queue.Empty:
                break

    @staticmethod
    def _unpack_pending(item) -> tuple[str, str, int]:
        if isinstance(item, tuple) and len(item) >= 2:
            kind = str(item[0] or "partial")
            text = str(item[1] or "")
            try:
                n = int(item[2]) if len(item) >= 3 and item[2] else 0
            except (TypeError, ValueError):
                n = 0
            return kind, text, n
        return "partial", str(item or ""), 0

    def _translate_with_cache(
        self, text: str, *, allow_force: bool = False
    ) -> tuple[str, bool]:
        """
        Translate using **caption** lang pair only (strip EN→BR, not voice).

        Returns (translated_text, from_cache).
        Lookup uses phrase_cache keys caption_source→caption_target.
        Store happens only on stable commit (_commit_open_to_log).
        Also records last translate latency on ``self._last_translate_s`` for SQLite.
        """
        import time as _time

        self._ensure_lang_pair()
        text = (text or "").strip()
        src_lang, tgt_lang = caption_direction(
            self._caption_src, self._caption_tgt, text
        )
        self._active_cap_src = src_lang
        self._active_cap_tgt = tgt_lang
        if not text:
            self._last_translate_s = 0.0
            self._last_translate_engine = "unknown"
            return "", False

        cache = self.phrase_cache
        force_live = False
        if allow_force and cache is not None and getattr(cache, "enabled", False):
            try:
                force_live = bool(cache.consume_force_next())
            except Exception:
                force_live = False

        cache_hit = False
        translated = None
        t0 = _time.perf_counter()
        if cache is not None and getattr(cache, "enabled", False) and not force_live:
            try:
                cached = cache.lookup(src_lang, tgt_lang, text)
            except Exception:
                cached = None
            if cached:
                translated = cached
                cache_hit = True
                if getattr(self.cfg, "PHRASE_CACHE_LOG", True) or getattr(
                    self.cfg, "VERBOSE", False
                ):
                    ui.dim(
                        f"[LC] cache HIT · {src_lang}→{tgt_lang} · "
                        f'"{text[:48]}" → "{(translated or "")[:48]}"',
                        panel="app",
                    )

        if not cache_hit:
            translated = self._do_translate_live(
                text, src_lang=src_lang, tgt_lang=tgt_lang
            )
            if (
                (
                    getattr(self.cfg, "PHRASE_CACHE_LOG", True)
                    or getattr(self.cfg, "VERBOSE", False)
                )
                and cache is not None
                and getattr(cache, "enabled", False)
            ):
                ui.dim(
                    f"[LC] cache MISS · {src_lang}→{tgt_lang} (store on commit)",
                    panel="app",
                )
        elif translated and (src_lang or "").lower() != (tgt_lang or "").lower():
            # Bad cache entry (English stored as "PT") — ignore HIT and re-translate
            if _normalize_for_match(translated) == _normalize_for_match(text):
                ui.warn(
                    f"[LC] cache HIT ecoou o Caption — ignorando e re-traduzindo "
                    f"{src_lang}→{tgt_lang}",
                    panel="app",
                )
                cache_hit = False
                translated = self._do_translate_live(
                    text, src_lang=src_lang, tgt_lang=tgt_lang
                )

        self._last_translate_s = max(0.0, _time.perf_counter() - t0)
        try:
            from .failover import translator_engine_label

            self._last_translate_engine = (
                "cache" if cache_hit else translator_engine_label(self.translator)
            )
        except Exception:
            self._last_translate_engine = "cache" if cache_hit else "unknown"

        out = (translated or "").strip()
        # Same-language result when src≠tgt usually means the engine failed silently
        # (empty reply / echo). Prefer an explicit error over a fake "Translated".
        if out and (src_lang or "").lower() != (tgt_lang or "").lower():
            if _normalize_for_match(out) == _normalize_for_match(text):
                ui.warn(
                    f"[LC] tradução {src_lang}→{tgt_lang} devolveu o mesmo texto — "
                    f"verifique GROQ/rede ou LIVE_CAPTIONS_*_LANG",
                    panel="app",
                )
                return (
                    f"[ERROR] sem tradução ({src_lang}→{tgt_lang}; texto igual)",
                    False,
                )
        if not out:
            return (
                f"[ERROR] tradução vazia ({src_lang}→{tgt_lang})",
                False,
            )
        return out, cache_hit

    def _translator_for(self, src: str, tgt: str):
        """Translator for this direction. The voice swap pair stays put."""
        if (src, tgt) == (self._caption_src, self._caption_tgt):
            return self.translator
        cached = self._direction_translators.get((src, tgt))
        if cached is not None:
            return cached
        built = build_caption_translator(self.cfg, src, tgt)
        self._direction_translators[(src, tgt)] = built
        return built

    def _do_translate_live(
        self,
        text: str,
        *,
        src_lang: str = "",
        tgt_lang: str = "",
    ) -> str:
        """
        Live translate for LC. If the primary (often Groq) *succeeds* but echoes
        the English caption, force Google secondary — FailoverTranslator only
        switches on exceptions, not on bad successful replies.
        """
        if not src_lang or not tgt_lang:
            src_lang, tgt_lang = self._caption_src, self._caption_tgt
        tr = self._translator_for(src_lang, tgt_lang)
        if tr is None:
            raise RuntimeError("LC translator ausente")
        if not hasattr(tr, "translate"):
            raise RuntimeError("LC translator sem método translate")

        result = (tr.translate(text) or "").strip()
        langs_differ = (src_lang or "").lower() != (tgt_lang or "").lower()
        echoed = (
            langs_differ
            and result
            and _normalize_for_match(result) == _normalize_for_match(text)
        )
        if not echoed:
            return result

        # Force Google (or any secondary) when primary echoed the source
        secondary = getattr(tr, "secondary", None)
        if secondary is not None and hasattr(secondary, "translate"):
            try:
                ui.warn(
                    f"[LC] LLM ecoou Caption — tentando Google {src_lang}→{tgt_lang}",
                    panel="app",
                )
            except Exception:
                pass
            alt = (secondary.translate(text) or "").strip()
            if alt and _normalize_for_match(alt) != _normalize_for_match(text):
                return alt
            if alt:
                return alt

        # Last resort: dedicated Google client for caption pair
        try:
            from .translate import Translator

            proxy = _CfgLangProxy(self.cfg, src_lang, tgt_lang)
            alt = (Translator(proxy).translate(text) or "").strip()
            if alt and _normalize_for_match(alt) != _normalize_for_match(text):
                try:
                    ui.warn(
                        f"[LC] Google one-shot OK · {src_lang}→{tgt_lang}",
                        panel="app",
                    )
                except Exception:
                    pass
                return alt
        except Exception:
            pass
        return result

    def _alloc_chunk_num(self) -> int:
        """Session chunk_num shared with voice pipeline when possible."""
        pl = self.pipeline
        if pl is not None and hasattr(pl, "_alloc_chunk_num"):
            try:
                return int(pl._alloc_chunk_num())
            except Exception:
                pass
        # Fallback: DB max + local cursor
        sid = self.session_id
        if sid:
            try:
                from . import db

                base = db.next_session_chunk_num(sid)
            except Exception:
                base = 1
        else:
            base = 1
        with self._lock:
            self._local_chunk_cursor = max(self._local_chunk_cursor + 1, base)
            return self._local_chunk_cursor

    def _persist_to_db(
        self,
        chunk_num: int,
        original: str,
        translated: str,
        *,
        from_cache: bool,
        replace: bool = False,
    ) -> None:
        """
        Upsert chunks row + session transcript.

        timing_json marks source=livecaptions and caption lang pair (not voice).
        """
        active = (
            getattr(self, "_active_cap_src", "") or "",
            getattr(self, "_active_cap_tgt", "") or "",
        )
        if active[0] and active[1]:
            src_lang, tgt_lang = active
        else:
            src_lang, tgt_lang = self._ensure_lang_pair()
        timing = {
            "source": "livecaptions",
            "origin": "livecaptions",
            "caption_source_lang": src_lang,
            "caption_target_lang": tgt_lang,
            "translate_cache": bool(from_cache),
            "translate": float(getattr(self, "_last_translate_s", 0.0) or 0.0),
            "translate_engine": str(
                getattr(self, "_last_translate_engine", "")
                or ("cache" if from_cache else "unknown")
            ),
        }
        sid = self.session_id or getattr(self.pipeline, "session_id", None)
        pl = self.pipeline

        if pl is not None and hasattr(pl, "_persist_text_only") and sid:
            try:
                pl._persist_text_only(chunk_num, original, translated, timing=timing)
                self._remember_history(
                    chunk_num, original, translated, replace=replace
                )
                return
            except Exception as exc:
                ui.dim(f"[LC] pipeline persist falhou: {exc}", panel="app")

        if not sid:
            return
        try:
            from . import db

            db.upsert_chunk(
                sid,
                chunk_num,
                original,
                translated,
                "",
                timing=timing,
            )
        except Exception as exc:
            ui.warn(f"[LC] SQLite falhou: {exc}", panel="app")

    def _remember_history(
        self,
        chunk_num: int,
        original: str,
        translated: str,
        *,
        replace: bool,
    ) -> None:
        """Keep one history row per caption while the Windows text grows."""
        pl = self.pipeline
        if pl is None or not hasattr(pl, "history"):
            return
        row = (chunk_num, original, translated, "")
        with getattr(pl, "history_lock", threading.Lock()):
            hist = pl.history
            if replace:
                for idx, item in enumerate(hist):
                    if item and item[0] == chunk_num:
                        hist[idx] = row
                        return
            hist.append(row)

    def _windows_same_line(self, text: str) -> bool:
        """True when this scrape is still the caption already on the page."""
        if self._open_direct and self._open_src and self._open_chunk:
            return is_same_utterance(self._open_src, text)
        if (
            self._last_was_direct
            and self._last_logged_src
            and self._last_logged_chunk
            and is_same_utterance(self._last_logged_src, text)
        ):
            self._open_direct = True
            self._open_src = self._last_logged_src
            self._open_n = self._last_logged_n
            self._open_chunk = self._last_logged_chunk
            self._windows_persisted = True
            return True
        return False

    def _clear_windows_open(self) -> None:
        self._open_src = ""
        self._open_tgt = ""
        self._open_from_cache = False
        self._open_direct = False
        self._open_n = 0
        self._open_chunk = 0
        self._windows_persisted = False
        self._caption_on_page = False
        self._needs_page_retry = False

    def _paint_caption_row(
        self,
        heard: str,
        translated: str,
        *,
        log: bool,
        retry_if_hidden: bool,
    ) -> bool:
        """Push one caption row. Log only when the page sink did not take it."""
        if not self._open_n:
            self._lc_seq += 1
            self._open_n = self._lc_seq
            self._caption_on_page = False
        delivered = ui.caption_pair(self._open_n, heard, translated, panel="lc")
        logged = False
        if (
            log
            and not delivered
            and self.log_to_ui
            and bool(getattr(self.cfg, "LIVE_CAPTIONS_LOG", True))
        ):
            try:
                ui.live_caption_block(
                    self._open_n, heard, translated, from_cache=False
                )
                logged = True
            except Exception:
                pass
        self._caption_on_page = bool(delivered or logged)
        self._needs_page_retry = bool(retry_if_hidden and not self._caption_on_page)
        return self._caption_on_page

    def _show_source_only(self, text: str) -> None:
        """Show the Windows line while the translator is paused. No API call."""
        text = (text or "").strip()
        if _utf8_len(text) < 4:
            return
        norm = _normalize_for_match(text)
        if norm and norm == self._last_api_norm and self._caption_on_page:
            return
        if (
            self._open_direct
            and self._open_src
            and not is_same_utterance(self._open_src, text)
        ):
            self._persist_windows_line(close=True)
        elif (
            self._open_src
            and not self._open_direct
            and not is_same_utterance(self._open_src, text)
        ):
            try:
                self._commit_open_to_log()
            except Exception:
                pass
        if not (
            self._open_n
            and self._open_src
            and is_same_utterance(self._open_src, text)
        ):
            self._lc_seq += 1
            self._open_n = self._lc_seq
            self._caption_on_page = False
        self._open_src = text
        self._open_tgt = ""
        self._open_direct = False
        self._open_from_cache = False
        self._last_api_norm = norm
        self._emit(
            original=text,
            translated="",
            original_live=shorten_display(text),
            status="running",
            error=None,
        )
        self._paint_caption_row(text, "", log=True, retry_if_hidden=True)

    def _persist_windows_line(self, *, close: bool) -> None:
        """Save the Windows Portuguese line. No Groq, Google, or phrase cache."""
        src = (self._open_src or "").strip()
        if not src or not self._open_direct:
            if close:
                self._clear_windows_open()
            return
        chunk = int(self._open_chunk or 0)
        if chunk:
            try:
                self._persist_to_db(
                    chunk,
                    src,
                    src,
                    from_cache=False,
                    replace=self._windows_persisted,
                )
            except Exception as exc:
                ui.dim(f"[LC] persist: {exc}", panel="app")
            self._windows_persisted = True
            self._last_logged_src = src
            self._last_was_direct = True
            self._last_logged_n = int(self._open_n or chunk)
            self._last_logged_chunk = chunk
        if close:
            self._clear_windows_open()

    def _publish_windows_portuguese(self, text: str, *, final: bool) -> None:
        """
        Put the whole Legenda Instantânea line on the page immediately.

        The same number is updated while Windows appends words, so a short
        pause cannot freeze the row on the first few words.
        """
        text = (text or "").strip()
        if _utf8_len(text) < 4:
            return
        self._active_cap_src = ""
        self._active_cap_tgt = ""
        norm = _normalize_for_match(text)
        same = self._windows_same_line(text)
        if (
            same
            and self._caption_on_page
            and self._open_src
            and len(self._open_src) > len(text)
        ):
            return
        if self._open_direct and self._open_src and not same:
            self._persist_windows_line(close=True)
        if not same or not self._open_chunk:
            self._open_chunk = self._alloc_chunk_num()
            self._open_n = self._open_chunk
            self._windows_persisted = False
        self._open_src = text
        self._open_tgt = text
        self._open_direct = True
        self._open_from_cache = False
        self._last_api_norm = norm
        self._last_translate_s = 0.0
        self._last_translate_engine = "windows"
        self._emit(
            original=text,
            translated=text,
            original_live=text,
            status="running",
            error=None,
        )
        self._paint_caption_row(text, text, log=final, retry_if_hidden=True)
        if final or not self._windows_persisted:
            self._persist_windows_line(close=False)
        if final:
            self._last_logged_src = text
            self._last_was_direct = True
            self._last_logged_n = int(self._open_n or 0)
            self._last_logged_chunk = int(self._open_chunk or 0)

    def _commit_open_to_log(self) -> None:
        """Log final block + persist SQLite/cache already applied on translate."""
        if self._open_direct:
            # The page already has this line. Do not log it again as English.
            self._persist_windows_line(close=False)
            return
        src = (self._open_src or "").strip()
        tgt = (self._open_tgt or "").strip()
        from_cache = bool(self._open_from_cache)
        shown = src
        if not src:
            return
        if _normalize_for_match(src) == _normalize_for_match(self._last_logged_src):
            return
        # Too short / noise
        if _utf8_len(src) < 4:
            return
        is_err = str(tgt).startswith("[ERROR]")
        if is_err:
            # Show Caption + error in LC log (was skipped → looked like Caption-only)
            self._last_logged_src = src
            if self._open_n:
                n = int(self._open_n)
            else:
                self._lc_seq += 1
                n = self._lc_seq
            if (
                not self._caption_on_page
                and self.log_to_ui
                and bool(getattr(self.cfg, "LIVE_CAPTIONS_LOG", True))
            ):
                try:
                    ui.live_caption_block(n, src, tgt, from_cache=False)
                except Exception:
                    try:
                        ui.info(f"[LC {n}] Caption: {src}", indent=0, panel="lc")
                        ui.error(f"[LC {n}] {tgt}", indent=0, panel="lc")
                    except Exception:
                        pass
            ui.warn(
                f"[LC {n}] falha ao traduzir caption — veja Translated/[ERROR]",
                panel="app",
            )
            self._open_src = ""
            self._open_tgt = ""
            self._open_from_cache = False
            self._open_direct = False
            self._open_n = 0
            self._caption_on_page = False
            self._needs_page_retry = False
            return

        self._last_logged_src = src
        chunk_num = self._alloc_chunk_num()
        if self._open_n:
            n = int(self._open_n)
        else:
            self._lc_seq += 1
            n = self._lc_seq

        # Phrase cache: store final caption under **caption** lang pair
        # (e.g. EN→PT). Optionally also store the **inverted** pair (PT→EN)
        # with the same texts swapped — grows the opposite-direction TM so
        # voice PT→EN can HIT phrases learned from LC EN→PT.
        #
        # - Forward store: only on MISS (not from_cache)
        # - Reverse store: also on HIT (backfill PT→EN for older LC-only pairs)
        cache = self.phrase_cache
        if (
            cache is not None
            and getattr(cache, "enabled", False)
            and tgt
            and not str(tgt).startswith("[ERROR]")
        ):
            try:
                cap_src = self._active_cap_src or self._caption_src
                cap_tgt = self._active_cap_tgt or self._caption_tgt
                if not cap_src or not cap_tgt:
                    cap_src, cap_tgt = self._ensure_lang_pair()
                also_rev = bool(getattr(self.cfg, "PHRASE_CACHE_LC_ALSO_REVERSE", True))
                from .phrase_cache import normalize_phrase

                ns, nt = normalize_phrase(src), normalize_phrase(tgt)
                distinct = bool(ns and nt and ns != nt)
                # Reverse first so last_event / pc last reflects the forward LC pair.
                if (
                    also_rev
                    and distinct
                    and (cap_src or "").lower() != (cap_tgt or "").lower()
                ):
                    try:
                        cache.store(
                            cap_tgt,
                            cap_src,
                            tgt,
                            src,
                            from_force=False,
                        )
                    except Exception:
                        pass
                if not from_cache:
                    cache.store(cap_src, cap_tgt, src, tgt, from_force=False)
                if (
                    getattr(self.cfg, "PHRASE_CACHE_LOG", True)
                    or getattr(self.cfg, "VERBOSE", False)
                ) and (not from_cache or also_rev):
                    bits = []
                    if not from_cache:
                        bits.append(f"{cap_src}→{cap_tgt}")
                    if also_rev and distinct:
                        bits.append(f"{cap_tgt}→{cap_src}")
                    if bits:
                        ui.dim(
                            f"[LC {n}] cache STORE · " + " + ".join(bits),
                            panel="app",
                        )
            except Exception:
                pass

        # SQLite session chunk (caption langs in timing_json)
        try:
            self._persist_to_db(chunk_num, shown, tgt, from_cache=from_cache)
        except Exception as exc:
            ui.dim(f"[LC] persist: {exc}", panel="app")

        if (
            not self._caption_on_page
            and self.log_to_ui
            and bool(getattr(self.cfg, "LIVE_CAPTIONS_LOG", True))
        ):
            try:
                ui.live_caption_block(
                    n, shown, tgt, from_cache=True if from_cache else False
                )
            except Exception:
                try:
                    ui.info(f"[LC {n}] Caption: {shown}", indent=0, panel="lc")
                    ui.success(f"[LC {n}] Translated: {tgt}", indent=0, panel="lc")
                except Exception:
                    pass

        # Interview Coach: async suggestion for clear questions (EN caption)
        try:
            coach = None
            pipe = getattr(self, "pipeline", None)
            if pipe is not None:
                coach = getattr(pipe, "interview_coach", None)
            if coach is None:
                coach = getattr(self, "interview_coach", None)
            if tgt and coach is not None and hasattr(coach, "maybe_handle"):
                coach.maybe_handle(n, src, tgt, force=False)
        except Exception:
            pass

        self._open_src = ""
        self._open_tgt = ""
        self._open_from_cache = False
        self._open_direct = False
        self._open_n = 0
        self._caption_on_page = False
        self._needs_page_retry = False

    def _do_translate(self, text: str) -> str:
        """Legacy alias — prefer _translate_with_cache."""
        out, _ = self._translate_with_cache(text)
        return out


def build_caption_service(
    config,
    translator=None,
    on_display=None,
    *,
    session_id=None,
    phrase_cache=None,
    pipeline=None,
) -> CaptionService:
    """Factory used by main.py."""
    log = bool(getattr(config, "LIVE_CAPTIONS_LOG", True))
    svc = CaptionService(
        config=config,
        translator=translator,
        on_display=on_display,
        log_to_ui=log,
        session_id=session_id,
        phrase_cache=phrase_cache,
        pipeline=pipeline,
    )
    if session_id or phrase_cache is not None or pipeline is not None:
        svc.bind(
            session_id=session_id,
            phrase_cache=phrase_cache,
            pipeline=pipeline,
        )
    return svc
