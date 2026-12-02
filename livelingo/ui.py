"""
ui.py
=====
Tiny helpers for colored, readable terminal output. Uses colorama so the ANSI
colors work on every Windows console (legacy conhost included).
"""

import os
import sys
import threading

from colorama import Fore, Style, init

# autoreset=True -> every print resets the color automatically afterwards.
init(autoreset=True)

# Serialize all terminal writes — sound-OFF parallel workers otherwise interleave
# Heard/Translated lines with filter messages and corrupt the display.
_print_lock = threading.RLock()

# Optional TUI sink: callable(kind, text, panel="main") — when set, prints go there.
# panel: "main" (VOZ) | "lc" (LiveCaptions) | "coach" (Interview Coach) | "app".
_log_sink = None
# Optional secondary log bus (TCP viewers): object with .publish(kind, text, panel).
_log_bus = None
# Optional width provider: callable() -> int (usable columns inside the log panel).
_width_provider = None
# Temporary panel override (e.g. F1 help → Sistema tab). Nested via stack.
_panel_override_stack: list = []
# Optional pipeline stage sink: callable(stage: str, meta: dict) for TUI pipe bar.
# Stages: idle | mic | stt | translate | tts | play | lc | lc_idle
_pipeline_stage_sink = None


def set_log_sink(sink):
    """Route ui.* output to a TUI log (or None to restore classic terminal)."""
    global _log_sink
    with _print_lock:
        _log_sink = sink


def get_log_sink():
    return _log_sink


def set_log_bus(bus):
    """
    Optional tee for secondary viewers (``python main.py view …``).

    ``bus`` must implement ``publish(kind, text, panel)`` and never block.
    Pass ``None`` to disable.
    """
    global _log_bus
    with _print_lock:
        _log_bus = bus


def get_log_bus():
    return _log_bus


def set_pipeline_stage_sink(sink):
    """Route pipeline stage changes to the TUI activity bar (or None)."""
    global _pipeline_stage_sink
    with _print_lock:
        _pipeline_stage_sink = sink


def get_pipeline_stage_sink():
    return _pipeline_stage_sink


_caption_sink = None


def set_caption_sink(sink):
    """Live caption row for the web page. ``sink(n, heard, translated, panel)``."""
    global _caption_sink
    with _print_lock:
        _caption_sink = sink


def caption_pair(n, heard, translated, panel="lc") -> bool:
    """
    Update one caption row in place.

    Returns True when a page sink received it. The TUI log is left alone so a
    growing Windows caption does not append a new block on every word.
    """
    cb = _caption_sink
    if cb is None:
        return False
    try:
        cb(n, heard or "", translated or "", panel or "lc")
    except Exception:
        return False
    return True


def pipeline_stage(stage: str, **meta):
    """
    Notify the TUI of a VOZ pipeline step (non-blocking, best-effort).

    stage: idle | mic | stt | translate | tts | play
    Optional meta: chunk, detail, source ("voz"|"lc")
    """
    cb = _pipeline_stage_sink
    if cb is None:
        return
    try:
        cb(str(stage or "idle"), dict(meta) if meta else {})
    except Exception:
        pass


def set_width_provider(provider):
    """Optional callable returning usable content width (TUI log panel columns)."""
    global _width_provider
    with _print_lock:
        _width_provider = provider


def get_width_provider():
    return _width_provider


def _normalize_panel(panel: str = "main") -> str:
    """Map panel aliases → main | lc | coach | app."""
    p = str(panel or "main").lower()
    if p in ("app", "sistema", "system"):
        return "app"
    if p in ("coach", "interview", "interview_coach", "entrevista"):
        return "coach"
    if p in ("lc", "main-lc", "livecaptions", "captions", "caption"):
        return "lc"
    return "main"


class log_panel:
    """
    Context manager: force all ui.* emissions to a TUI panel.

    Example (F1 help → Sistema)::
        with ui.log_panel("app"):
            ui.info("help…")
    """

    def __init__(self, panel: str = "app"):
        self.panel = _normalize_panel(panel)

    def __enter__(self):
        with _print_lock:
            _panel_override_stack.append(self.panel)
        return self

    def __exit__(self, exc_type, exc, tb):
        with _print_lock:
            if _panel_override_stack:
                _panel_override_stack.pop()
        return False


def _effective_panel(panel: str = "main") -> str:
    """Resolve panel, honoring log_panel() override when set."""
    with _print_lock:
        if _panel_override_stack:
            return _panel_override_stack[-1]
    return _normalize_panel(panel)


def _emit(kind, text, panel="main"):
    """kind: info|success|warn|error|dim|raw|rich|list|clear; panel: main|lc|app"""
    panel = _effective_panel(panel)
    sink = _log_sink
    bus = _log_bus
    delivered = False
    if sink is not None:
        try:
            sink(kind, text, panel)
            delivered = True
        except TypeError:
            # Older 2-arg sinks (tests / classic adapters)
            try:
                sink(kind, text)
                delivered = True
            except Exception:
                delivered = False
        except Exception:
            delivered = False
    # Fan-out to secondary terminals (view lc|coach|voz) — never block pipeline
    if bus is not None:
        try:
            bus.publish(kind, text, panel)
        except Exception:
            pass
    return delivered


def clear_panel(panel: str = "app") -> bool:
    """Clear a TUI log panel (no-op in classic terminal)."""
    with _print_lock:
        return _emit("clear", "", panel=_normalize_panel(panel))


def _tts_status_label() -> str:
    """Compact TTS engine label for Sistema status line."""
    try:
        import config as cfg
    except Exception:
        return "edge"
    engine = (getattr(cfg, "TTS_ENGINE", "edge") or "edge").lower()
    hybrid = bool(getattr(cfg, "TTS_HYBRID", False))
    if engine == "hybrid" or (engine == "piper" and hybrid):
        voice = getattr(cfg, "PIPER_VOICE", "") or (
            f"auto:{getattr(cfg, 'TARGET_LANG', '?')}"
        )
        return f"hybrid (edge+piper / {voice})"
    if engine == "piper":
        voice = getattr(cfg, "PIPER_VOICE", "") or (
            f"auto:{getattr(cfg, 'TARGET_LANG', '?')}"
        )
        return f"piper ({voice})"
    try:
        return f"edge ({getattr(cfg, 'TTS_VOICE', '') or '?'})"
    except Exception:
        return "edge"


def format_sistema_status(pipeline=None) -> str:
    """
    Sticky status for the Sistema tab, e.g.
    Languages: pt -> en | TTS: hybrid (edge+piper / auto:en) | Sound: ON | Mic: MUTED
    """
    try:
        import config as cfg

        src = getattr(cfg, "SOURCE_LANG", "?")
        tgt = getattr(cfg, "TARGET_LANG", "?")
    except Exception:
        src, tgt = "?", "?"
    sound = "OFF"
    mic = "LIVE"
    if pipeline is not None:
        try:
            sound = "ON" if pipeline.is_sound_enabled() else "OFF"
        except Exception:
            sound = "OFF"
        try:
            mic = "MUTED" if pipeline.is_mic_muted() else "LIVE"
        except Exception:
            mic = "LIVE"
    return (
        f"Languages: {src} -> {tgt} | "
        f"TTS: {_tts_status_label()} | "
        f"Sound: {sound} | "
        f"Mic: {mic}"
    )


def print_sistema_status(pipeline=None) -> None:
    """Print Languages|TTS|Sound|Mic on Sistema (TUI) / terminal."""
    line = format_sistema_status(pipeline)
    info(line, panel="app" if _log_sink is not None else "main")


def begin_chunk_sistema(n, pipeline=None) -> None:
    """
    Start of a VOZ chunk on Sistema:

    - Clear prior Sistema noise (boot, VAD, previous chunk stages)
    - Keep sticky status Languages|TTS|Sound|Mic
    - Subsequent chunk_* / stage lines accumulate until the next chunk
    """
    with _print_lock:
        if _log_sink is not None:
            clear_panel("app")
            print_sistema_status(pipeline)
            dim(f"[chunk {n}] ── início ──", panel="app")
        else:
            # Classic: no full clear; just a separator + status
            print()
            print_sistema_status(pipeline)


__all__ = [
    "banner",
    "info",
    "success",
    "warn",
    "error",
    "dim",
    "raw",
    "rich",
    "device_line",
    "chunk_status",
    "chunk_timings",
    "chunk_progress",
    "listen_progress",
    "pipeline_stage",
    "format_timing_line",
    "format_sistema_status",
    "print_sistema_status",
    "begin_chunk_sistema",
    "clear_panel",
    "clock_hhmmss",
    "format_recorded_stamp",
    "resolve_share_path",
    "format_audio_lines",
    "print_audio_ref",
    "chunk_text_preview",
    "chunk_stream_start",
    "chunk_stream_update",
    "chunk_stream_done",
    "coach_block",
    "coach_pt_section",
    "coach_spoken",
    "coach_tradeoffs",
    "coach_error",
    "synonyms_result",
    "favorites_popup",
    "set_log_sink",
    "get_log_sink",
    "set_log_bus",
    "get_log_bus",
    "set_pipeline_stage_sink",
    "get_pipeline_stage_sink",
    "set_width_provider",
    "get_width_provider",
    "log_panel",
    "content_width",
    "panel_width",
    "rule_line",
]

# Map chunk_progress stages → pipe-bar stage ids
_CHUNK_TO_PIPE = {
    "stt": "stt",
    "heard": "stt",
    "translate": "translate",
    "translated": "translate",
    "tts": "tts",
    "tts_bg": "tts",
    "ready": "play",  # audio path will refine to play; sound-off → idle soon
    "ready_text": "idle",
}

# Pipeline UX stages (always shown — not VERBOSE-only).
_CHUNK_PROGRESS = {
    "stt": ("📝", "Transcrevendo (voz → texto)…"),
    "heard": ("📝", "Texto original pronto"),
    "translate": ("🌐", "Traduzindo…"),
    "translated": ("🌐", "Tradução pronta"),
    "tts": ("🔊", "Gerando voz traduzida…"),
    "tts_bg": ("🔊", "Gerando voz em segundo plano…"),
    "ready": ("✅", "TTS pronto — a reproduzir (aguarde o áudio · [x] corta)"),
    "ready_text": ("✅", "Pronto — texto completo (sem áudio ao vivo)"),
}


def _term_width():
    try:
        return max(40, os.get_terminal_size().columns)
    except OSError:
        # TUI often has no usable tty size — prefer a wide default over 80.
        return 140 if _log_sink is not None else 80


def panel_width():
    """
    Full columns available for one log line (matches TUI RichLog bake width).

    Prefer the width provider (cached live panel). Fall back to terminal with
    chrome reserved for header/tabs/footer/scrollbar.
    """
    provider = _width_provider
    if provider is not None:
        try:
            w = int(provider())
            if w >= 24:
                return w
        except Exception:
            pass
    try:
        term_w = max(40, os.get_terminal_size().columns)
    except OSError:
        term_w = 140 if _log_sink is not None else 80
    # TUI chrome (header, tabs, borders, scrollbar) eats more than classic
    reserve = 14 if _log_sink is not None else 2
    return max(40, term_w - reserve)


def content_width(margin=3, chrome=0):
    """
    Usable columns for list/menu *body* after a left margin.

    pad(margin) + body(content_width) must fit in panel_width() so RichLog
    does not re-wrap and break hang-indents / rules (=== headers).
    """
    gutter = max(0, int(chrome or 0))
    # Always leave 1 col spare so a full-width "====" rule never wraps to "=="
    gutter = max(gutter, 1 if _log_sink is not None else 0)
    m = max(0, int(margin or 0))
    return max(24, panel_width() - m - gutter)


def rule_line(width=None, char="=", margin=3):
    """
    Horizontal rule that fits the log panel after `margin` spaces.

    width: body width (defaults to content_width(margin)). Never exceeds panel.
    """
    m = max(0, int(margin or 0))
    if width is None:
        width = content_width(margin=m)
    # Clamp hard to panel so pad + rule never exceeds bake width
    max_body = max(8, panel_width() - m - 1)
    n = max(8, min(int(width), max_body))
    ch = (char or "=")[:1]
    return ch * n


def _one_line(text, budget):
    """Collapse whitespace and truncate so the string fits one terminal line."""
    text = " ".join((text or "").split())
    if budget < 2:
        return "…"
    if len(text) <= budget:
        return text
    return text[: budget - 1] + "…"


def _display_lang_label(code: str) -> str:
    """Short UI label: pt → BR, else upper code."""
    c = (code or "?").lower().strip()
    if "-" in c:
        c = c.split("-", 1)[0]
    if c in ("pt", "por", "pt-br", "pt_br"):
        return "BR"
    return (c or "?").upper()


def _voz_lang_pair():
    """(src_label, tgt_label) for live mic/VOZ chunks from config."""
    try:
        import config as cfg

        src = getattr(cfg, "SOURCE_LANG", "?")
        tgt = getattr(cfg, "TARGET_LANG", "?")
    except Exception:
        src, tgt = "?", "?"
    return _display_lang_label(src), _display_lang_label(tgt)


# VOZ (mic) blocks sit on the right rail; nudge left so they are not flush
# against the far right edge (user: ~15 cols more to the left).
_VOZ_RAIL_LEFT_NUDGE = 15


def _rail_geometry(margin=3):
    """
    Dual-rail geometry for classic terminal: LC left · VOZ right (space pad).

    In TUI, Tradução is two real widgets — no space-padding; full content width
    for both rails (caller emits to panel main vs lc).

    Returns (pad, content_w, left_w, right_w, left_shift, right_shift).
    """
    m = max(0, int(margin or 0))
    pad = " " * m
    content_w = content_width(margin=m)
    if _log_sink is not None:
        # Real split panels — no fake mid-screen shift
        return pad, content_w, content_w, content_w, "", ""
    gutter = 1
    left_w = max(28, (content_w - gutter) // 2)
    # Shift VOZ ~15 cols left; reclaim that width for wrapping budget
    shift_cols = max(0, left_w + gutter - _VOZ_RAIL_LEFT_NUDGE)
    right_w = max(28, content_w - shift_cols)
    left_shift = ""
    right_shift = " " * shift_cols
    return pad, content_w, left_w, right_w, left_shift, right_shift


def _wrap_labeled_body(label_plain: str, body: str, width: int) -> list:
    """
    Wrap body so first line fits after label; later lines align under body.
    `width` = full line budget for label+body (rail column width).
    """
    body = " ".join((body or "").split())
    if not body:
        return [""]
    width = max(8, int(width))
    limit = max(8, width - len(label_plain))
    words = body.split(" ")
    lines = []
    cur = ""
    for w in words:
        trial = w if not cur else f"{cur} {w}"
        if len(trial) <= limit:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            while len(w) > limit:
                lines.append(w[:limit])
                w = w[limit:]
            cur = w
    if cur:
        lines.append(cur)
    return lines or [""]


def _wrap_path_body(label_plain: str, path: str, width: int) -> list:
    """
    Wrap a filesystem path under ``label_plain`` (e.g. ``audio: ``).

    Prefers breaks after ``\\`` / ``/`` so folder names stay intact. Never
    inserts middle ellipsis — the full path is always present across lines.
    """
    path = (path or "").strip()
    if not path:
        return [""]
    width = max(8, int(width))
    limit = max(8, width - len(label_plain or ""))
    # Tokenize keeping separators attached to the preceding segment
    segs: list[str] = []
    buf = ""
    for ch in path:
        buf += ch
        if ch in ("\\", "/"):
            segs.append(buf)
            buf = ""
    if buf:
        segs.append(buf)
    if not segs:
        return [path]

    lines: list[str] = []
    cur = ""
    for seg in segs:
        trial = cur + seg
        if len(trial) <= limit:
            cur = trial
            continue
        if cur:
            lines.append(cur)
            cur = ""
        # Single segment longer than limit (rare) — hard-split, keep all chars
        while len(seg) > limit:
            lines.append(seg[:limit])
            seg = seg[limit:]
        cur = seg
    if cur:
        lines.append(cur)
    return lines or [path]


def _audio_display_pieces(text: str, budget: int) -> list[str]:
    """
    Split an ``audio: <path>`` line into right-rail pieces (full path, no …).
    """
    text = (text or "").strip()
    if not text:
        return []
    label = "audio: "
    if text.lower().startswith("audio: "):
        label = text[:7]
        body = text[7:]
    elif text.lower().startswith("audio:"):
        body = text[len("audio:") :].lstrip()
        label = "audio: "
    else:
        return _wrap_labeled_body("", text, budget)

    parts = _wrap_path_body(label, body, budget)
    out = []
    for i, part in enumerate(parts):
        if i == 0:
            out.append(f"{label}{part}")
        else:
            out.append(f"{' ' * len(label)}{part}")
    return out


def _pad(indent):
    """Left margin spaces (e.g. menu/list blocks use indent=3)."""
    try:
        n = int(indent or 0)
    except (TypeError, ValueError):
        n = 0
    return " " * max(0, n)


def banner(indent=3):
    """Print the startup banner (default 3-char left margin)."""
    pad = _pad(indent)
    # Classic print indents title block with 8 extra spaces after pad.
    title_pad = pad + "        "
    line = "=" * 64
    with _print_lock:
        if _log_sink is not None:
            # TUI: keep same left margin as classic; no [i] prefix on art lines.
            _emit("rich", f"{pad}[cyan]{line}[/]")
            _emit(
                "rich",
                f"{title_pad}[bold cyan]L I V E L I N G O   🎙️  ->  🌍[/]",
            )
            _emit(
                "rich",
                f"{title_pad}[cyan]Real-time speech translation into a virtual mic[/]",
            )
            _emit(
                "rich",
                f"{title_pad}[cyan]mic -> Whisper -> translate -> Edge TTS -> VB-Cable[/]",
            )
            _emit("rich", f"{pad}[cyan]{line}[/]")
            return
        print(pad + Fore.CYAN + line)
        print(
            pad
            + Fore.CYAN
            + Style.BRIGHT
            + "        L I V E L I N G O   \U0001f399️  ->  \U0001f30d"
        )
        print(
            pad + Fore.CYAN + "        Real-time speech translation into a virtual mic"
        )
        print(
            pad
            + Fore.CYAN
            + "        mic -> Whisper -> translate -> Edge TTS -> VB-Cable"
        )
        print(pad + Fore.CYAN + line + Style.RESET_ALL)


def info(msg, indent=0, panel="main"):
    text = str(msg)
    with _print_lock:
        # TUI sink must get the same left margin as classic prints.
        if _emit("info", _pad(indent) + text, panel=panel):
            return
        print("\r\033[K" + _pad(indent) + Fore.CYAN + "[i] " + Style.RESET_ALL + text)


def success(msg, indent=0, panel="main"):
    text = str(msg)
    with _print_lock:
        if _emit("success", _pad(indent) + text, panel=panel):
            return
        print("\r\033[K" + _pad(indent) + Fore.GREEN + "[ok] " + Style.RESET_ALL + text)


def warn(msg, indent=0, panel="main"):
    text = str(msg)
    with _print_lock:
        if _emit("warn", _pad(indent) + text, panel=panel):
            return
        print("\r\033[K" + _pad(indent) + Fore.YELLOW + "[!] " + Style.RESET_ALL + text)


def error(msg, indent=0, panel="main"):
    text = str(msg)
    with _print_lock:
        if _emit("error", _pad(indent) + text, panel=panel):
            return
        print(
            "\r\033[K"
            + _pad(indent)
            + Fore.RED
            + Style.BRIGHT
            + "[x] "
            + Style.RESET_ALL
            + Fore.RED
            + text
        )


def dim(msg, indent=0, panel="main"):
    text = str(msg)
    # Verbose/debug pipeline chatter → technical panel (keep Tradução clean)
    if panel == "main" and "[debug]" in text:
        panel = "app"
    with _print_lock:
        if _emit("dim", _pad(indent) + text, panel=panel):
            return
        print("\r\033[K" + _pad(indent) + Style.DIM + text + Style.RESET_ALL)


def raw(msg, indent=0, panel="main"):
    """Plain log line (no [ok]/[i] prefix). Prefer for multi-line list blocks in TUI."""
    text = _pad(indent) + str(msg) if indent else str(msg)
    with _print_lock:
        if _emit("raw", text, panel=panel):
            return
        print("\r\033[K" + text)


# Debounce listen log lines (noise can flip VAD many times per second).
_listen_log_state = {"active": None, "t": 0.0}
_LISTEN_LOG_MIN_GAP = 0.9  # seconds between identical spam lines

# High-res clocks for stage timing (compare latency across pipeline steps).
_progress_timing = {
    "listen_mono": None,  # perf_counter at last "Escutando" start
    "listen_wall": None,  # HH:MM:SS.ffffff at that start
    "last_mono": None,  # perf_counter of previous stage line
}


def _stamp_us():
    """Wall clock with microseconds: HH:MM:SS.ffffff"""
    import datetime as _dt

    return _dt.datetime.now().strftime("%H:%M:%S.%f")


def _progress_clock_suffix(*, listen_start=False, listen_end=False):
    """
    Build " · @HH:MM:SS.ffffff · início=… · +X.XXXs desde escuta · ΔYms"
    for stage lines so users can compare times in the log.
    """
    import time as _time

    wall = _stamp_us()
    mono = _time.perf_counter()
    parts = [f"@{wall}"]

    if listen_start:
        _progress_timing["listen_mono"] = mono
        _progress_timing["listen_wall"] = wall
        _progress_timing["last_mono"] = mono
        parts.append(f"início={wall}")
        return " · " + " · ".join(parts)

    listen_wall = _progress_timing.get("listen_wall")
    listen_mono = _progress_timing.get("listen_mono")
    if listen_wall:
        parts.append(f"início={listen_wall}")
    if listen_mono is not None:
        elapsed = mono - float(listen_mono)
        parts.append(f"+{elapsed:.6f}s desde escuta")

    last = _progress_timing.get("last_mono")
    if last is not None:
        delta_s = mono - float(last)
        parts.append(f"Δ{delta_s * 1_000_000:.0f}µs")
    _progress_timing["last_mono"] = mono

    if listen_end:
        # Keep listen_* so chunk stages still show "desde escuta";
        # next listen_start will reset.
        pass

    return " · " + " · ".join(parts)


def listen_progress(active: bool):
    """
    VAD / mic listening state (no chunk number yet).
    active=True  → started hearing speech
    active=False → silence after speech (utterance closed)

    Rate-limited so laptop-mic noise does not flood the log.
    Includes wall clock (µs) and start time for latency comparison.
    """
    import time as _time

    now = _time.monotonic()
    active = bool(active)
    prev = _listen_log_state["active"]
    last_t = float(_listen_log_state["t"] or 0.0)
    # Skip duplicate state; also skip rapid flapping (noise blips).
    if prev is active and (now - last_t) < _LISTEN_LOG_MIN_GAP:
        return
    if prev is not None and prev is not active and (now - last_t) < 0.25:
        # Ignore sub-250ms false starts (click / brief spike)
        if active:
            return
    _listen_log_state["active"] = active
    _listen_log_state["t"] = now
    if active:
        suffix = _progress_clock_suffix(listen_start=True)
        # Etapas/timestamps → painel "app" da TUI (não polui tradução)
        dim(f"🎙️  Escutando voz…{suffix}", panel="app")
        pipeline_stage("mic", source="voz")
    else:
        suffix = _progress_clock_suffix(listen_end=True)
        dim(f"⏹️  Fim da fala — processando…{suffix}", panel="app")
        # Utterance closed — STT usually follows immediately
        pipeline_stage("stt", source="voz")


_listen_ready_state = {"t": 0.0}
_tts_playing_state = {"on": False}


def set_tts_playing(active: bool, detail: str = "") -> None:
    """
    TTS audio is on Cable and/or headphones — mic closed; do not speak.

    Visual + log so long playback does not look like "escuta pronta".
    """
    active = bool(active)
    _tts_playing_state["on"] = active
    if active:
        try:
            pipeline_stage("play", source="voz")
        except Exception:
            pass
        extra = detail or ""
        dim(
            f"🔊 Reproduzindo tradução… NÃO fale · [x] interrompe{extra}",
            panel="app",
        )


def is_tts_playing() -> bool:
    return bool(_tts_playing_state.get("on"))


def listen_ready(note: str = "", *, force: bool = False):
    """
    Return VOZ pipe to idle listening after a skip / TTS playback / empty STT.

    Without this, a silent STT abort left the bar on STT and the log on
    "Fim da fala — processando…", so the user thought listening was dead.
    Rate-limited so multi-segment TTS does not spam the log.
    Use force=True after real TTS playback ends (must always show).
    """
    import time as _time

    # Never claim "escuta pronta" while TTS is still flagged playing
    if _tts_playing_state.get("on") and not force:
        return
    if force:
        _tts_playing_state["on"] = False

    try:
        pipeline_stage("idle", source="voz")
    except Exception:
        pass
    # Mark listen state idle so the next onset is not rate-limited as a flap
    try:
        _listen_log_state["active"] = False
    except Exception:
        pass
    now = _time.monotonic()
    last = float(_listen_ready_state.get("t") or 0.0)
    if not force and (now - last) < 0.8:
        return
    _listen_ready_state["t"] = now
    extra = f" — {note}" if (note or "").strip() else ""
    dim(f"🎙️  Escuta pronta (mic aberto){extra}", panel="app")


def _emit_chunk_progress_line(stage: str, text: str) -> None:
    """Route a stage line to the Sistema/app panel (or classic colors)."""
    if stage in ("ready", "ready_text", "translated", "heard"):
        if stage in ("ready", "ready_text"):
            success(text, panel="app")
        else:
            info(text, panel="app")
    else:
        dim(text, panel="app")


def chunk_progress(n, stage: str, detail: str = ""):
    """
    Pipeline stage for chunk N.

    Stages: stt | heard | translate | translated | tts | tts_bg | ready | ready_text
    Includes @HH:MM:SS.ffffff, início=…, +s desde escuta, Δµs.
    In TUI these go to the Sistema/app log panel (main keeps Heard/Translated only).

    Detail text is kept full under TUI (RichLog wraps). Classic terminal may
    soft-trim only when the line would wildly exceed the tty width.
    """
    icon, label = _CHUNK_PROGRESS.get(stage, ("•", str(stage)))
    prefix = f"[chunk {n}] "
    head = f"{prefix}{icon}  {label}"
    det = " ".join((detail or "").split()).strip()  # collapse newlines/spaces
    clocks = _progress_clock_suffix()

    # TUI pipe bar (Mic → STT → Trad → TTS → Out)
    pipe = _CHUNK_TO_PIPE.get(stage)
    if pipe:
        pipeline_stage(pipe, chunk=n, detail=det[:80] if det else "", source="voz")

    if det:
        # TUI Sistema: never hard-truncate with "…" — panel wraps with scrollbar.
        # Classic: only trim if absurdly long for the terminal width.
        if _log_sink is None:
            # Leave room for head + clocks + " — "
            budget = max(24, _term_width() - len(head) - len(clocks) - 8)
            if len(det) > budget:
                det = det[: max(1, budget - 1)] + "…"
        body = f"{head} — {det}"
    else:
        body = head

    # Long milestone lines: put clocks on the next dim line so wrap does not
    # split mid-timestamp (looked like "…3796" / next line "66").
    if _log_sink is not None and det and (len(body) + len(clocks)) > 90:
        _emit_chunk_progress_line(stage, body)
        dim(f"    {clocks.lstrip(' ·')}", panel="app")
        return

    _emit_chunk_progress_line(stage, f"{body}{clocks}")


def _rich_escape(text):
    """Escape user text for Rich markup (brackets etc.)."""
    try:
        from rich.markup import escape

        return escape(str(text) if text is not None else "")
    except Exception:
        return str(text or "").replace("[", "\\[")


def rich(msg, indent=0, panel="main"):
    """
    Log line with Rich markup (TUI only). Caller must escape user content via
    _rich_escape / rich.markup.escape. Classic terminal strips tags.
    """
    text = _pad(indent) + str(msg) if indent else str(msg)
    with _print_lock:
        if _emit("rich", text, panel=panel):
            return
        # Classic fallback: drop simple [style] tags
        import re

        plain = re.sub(r"\[/?[^\]]*\]", "", text)
        print("\r\033[K" + plain)


def device_line(role, index, name, indent=0):
    """Pretty one-liner confirming a selected device."""
    idx = "default" if index is None else f"#{index}"
    # Same visual as classic: 2 spaces + role + index + name (after [i] in TUI).
    line = f"  {role:<8} {idx:>8}  {name}"
    with _print_lock:
        if _emit("info", _pad(indent) + line):
            return
        print(
            "\r\033[K"
            + _pad(indent)
            + Fore.MAGENTA
            + f"  {role:<8}"
            + Style.RESET_ALL
            + f" {idx:>8}  "
            + Fore.WHITE
            + Style.BRIGHT
            + str(name)
        )


def _emit_chunk_blank(panel="main"):
    """Blank separator line (TUI raw or classic empty print)."""
    if _log_sink is not None:
        _emit("raw", "", panel=panel)
    else:
        print()


def _cache_badge(from_cache=None):
    """
    Optional CACHE/LIVE badge when phrase cache is in play.

    True  → [CACHE] (HIT)
    False → [LIVE]  (MISS / force / live path while cache on)
    None  → no badge (cache off / legacy)
    """
    if from_cache is True:
        return "[CACHE]"
    if from_cache is False:
        return "[LIVE]"
    return ""


def _emit_voz_chunk_block(
    n,
    heard,
    translated,
    *,
    from_cache=None,
    blank_before=True,
    blank_after=True,
    source_lang=None,
    target_lang=None,
):
    """
    Emit a VOZ (mic) chunk on the **right rail**.

        <right> [Chunk N] BR: heard…          (SOURCE)
                          EN [CACHE]: tr…     (TARGET)

    Order always follows system SOURCE → TARGET (heard then translated),
    unless ``source_lang`` / ``target_lang`` override (e.g. ``enew`` PT→LANG).
    from_cache: True=CACHE (magenta), False=LIVE (cyan), None=no badge.

    Always ends with a blank line (and optional blank before) so the last
    VOZ pair is never glued under the Tradução logo/header chrome.
    """
    heard = (heard or "").strip()
    translated = (translated or "").strip()
    # Force visibility separators regardless of caller (blank_after=False ignored
    # for the *final* separator — we always leave one empty row after the pair).
    force_blank_after = True
    pad, _cw, _lw, right_w, _ls, right_shift = _rail_geometry(margin=3)
    if source_lang or target_lang:
        sys_src, sys_tgt = _voz_lang_pair()
        src_l = (
            _display_lang_label(source_lang) if source_lang else sys_src
        )
        tgt_l = (
            _display_lang_label(target_lang) if target_lang else sys_tgt
        )
    else:
        src_l, tgt_l = _voz_lang_pair()
    badge = _cache_badge(from_cache)
    # Plain labels for wrap math: "EN [CACHE]: " or "EN: "
    if badge:
        tgt_plain = f"{tgt_l} {badge}: "
    else:
        tgt_plain = f"{tgt_l}: "
    prefix = f"[Chunk {n}] "
    # Source first (with chunk prefix), target second (hang-indent)
    lab_src = f"{prefix}{src_l}: "
    lab_tgt = f"{' ' * len(prefix)}{tgt_plain}"
    ind_src = " " * len(lab_src)
    ind_tgt = " " * len(lab_tgt)
    head = pad + right_shift

    with _print_lock:
        if blank_before:
            _emit_chunk_blank()
        if _log_sink is not None:
            e = _rich_escape
            if from_cache is True:
                # Magenta — easy to spot HIT on Tradução tab
                tgt_lab_rich = f"[bold blue]{e(tgt_l)} [/][bold magenta]{e(badge)}: [/]"
            elif from_cache is False:
                # Cyan — live Google/LLM
                tgt_lab_rich = f"[bold blue]{e(tgt_l)} [/][bold cyan]{e(badge)}: [/]"
            else:
                tgt_lab_rich = f"[bold blue]{e(tgt_plain)}[/]"
            # TUI: one long line each (no pre-wrap). SelectableRichLog bakes wrap
            # at the live panel width and reflows on resize — pre-breaking here
            # left short lines that never filled a wider right column.
            _emit(
                "rich",
                f"[bold yellow]{e(prefix)}[/]"
                f"[white]{e(src_l)}: [/]"
                f"[green]{e(heard)}[/]",
            )
            # Respiro entre SOURCE e TARGET (não grudar as duas linhas)
            if heard and translated:
                _emit_chunk_blank()
            # TARGET — bold + soft bg (terminal can't grow font size)
            _emit(
                "rich",
                f"[white]{e(' ' * len(prefix))}[/]"
                f"{tgt_lab_rich}"
                f"[bold white on #1e2a3a]{e(translated)}[/]",
            )
            if force_blank_after or blank_after:
                _emit_chunk_blank()
            return

        if from_cache is True:
            badge_col = Fore.MAGENTA + Style.BRIGHT
        elif from_cache is False:
            badge_col = Fore.CYAN + Style.BRIGHT
        else:
            badge_col = Fore.BLUE + Style.BRIGHT
        # 1) SOURCE (heard)
        for i, line in enumerate(_wrap_labeled_body(lab_src, heard, right_w)):
            if i == 0:
                print(
                    "\r\033[K"
                    + head
                    + Fore.YELLOW
                    + Style.BRIGHT
                    + prefix
                    + Style.RESET_ALL
                    + Fore.WHITE
                    + f"{src_l}: "
                    + Fore.GREEN
                    + line
                    + Style.RESET_ALL
                )
            else:
                print("\r\033[K" + head + ind_src + Fore.GREEN + line + Style.RESET_ALL)
        # Respiro entre SOURCE e TARGET
        if heard and translated:
            print()
        # 2) TARGET (translated)
        for i, line in enumerate(_wrap_labeled_body(lab_tgt, translated, right_w)):
            if i == 0:
                if badge:
                    tgt_part = (
                        Fore.BLUE
                        + Style.BRIGHT
                        + f"{tgt_l} "
                        + badge_col
                        + f"{badge}: "
                        + Style.RESET_ALL
                    )
                else:
                    tgt_part = Fore.BLUE + Style.BRIGHT + f"{tgt_l}: " + Style.RESET_ALL
                print(
                    "\r\033[K"
                    + head
                    + (" " * len(prefix))
                    + tgt_part
                    + Fore.WHITE
                    + line
                    + Style.RESET_ALL
                )
            else:
                print("\r\033[K" + head + ind_tgt + Fore.WHITE + line + Style.RESET_ALL)
        # Always leave a blank row so the pair is not glued under chrome/logo
        if force_blank_after or blank_after:
            print()


def _ellipsize_middle(text: str, max_len: int) -> str:
    """
    Fit text on one line: keep head + tail with a middle ellipsis.

    Paths keep more of the tail (filename) so ``chunk_N.wav`` stays readable.
    """
    text = text or ""
    max_len = max(4, int(max_len or 0))
    if len(text) <= max_len:
        return text
    if max_len <= 5:
        return text[: max_len - 1] + "…"
    # Tail-heavy: ~55% of budget for the end (filename / session folder)
    tail = max(8, (max_len * 55) // 100)
    head = max_len - tail - 1  # 1 for …
    if head < 3:
        return "…" + text[-(max_len - 1) :]
    return text[:head] + "…" + text[-tail:]


def _emit_voz_meta_lines(n, lines, *, style="dim", panel="main", nowrap=False):
    """
    Emit meta under a VOZ chunk, keeping the **right-rail** indent.

    style: dim | yellow  (matches list `l` VOZ rail)
    nowrap: if True, emit each line as-is (still full text — no middle
    ellipsis). If False, soft-wrap to the rail width and re-apply the right
    shift on every physical line so RichLog does not dump continuations at
    column 0.
    """
    if not lines:
        return
    pad, _cw, _lw, right_w, _ls, right_shift = _rail_geometry(margin=3)
    prefix = f"[Chunk {n}] "
    meta_indent = " " * len(prefix)
    # TUI: no left pad — RichLog wraps to the full VOZ column on resize.
    head = (meta_indent if _log_sink is not None else pad + right_shift + meta_indent)
    budget = max(12, right_w - len(meta_indent))
    with _print_lock:
        for text in lines:
            # Keep path separators (\, /); only collapse pure whitespace runs
            # when wrapping ordinary meta (not forced single-line).
            # Full text (paths keep every folder segment). Strip ends only —
            # never middle-ellipsis folder/file names.
            text = (text or "").strip()
            if not text:
                continue
            if _log_sink is not None:
                # One logical line — panel reflow owns soft-wrap width.
                e = _rich_escape
                if style == "yellow":
                    _emit(
                        "rich",
                        f"{head}[bold yellow]{e(text)}[/]",
                        panel=panel,
                    )
                else:
                    _emit("dim", f"{head}{text}", panel=panel)
                continue
            if nowrap:
                pieces = [text]
            elif text.lower().startswith("audio:"):
                pieces = _audio_display_pieces(text, budget)
            else:
                pieces = _wrap_labeled_body("", text, budget)
            for piece in pieces:
                col = Fore.YELLOW + Style.BRIGHT if style == "yellow" else Style.DIM
                print("\r\033[K" + head + col + piece + Style.RESET_ALL)


def chunk_status(n, heard, translated, timings, finalize=False, at=None):
    """
    Print live VOZ chunk on the right rail.

    Tradução: text + blank (timing goes to Sistema in TUI).
    """
    _emit_voz_chunk_block(n, heard, translated, blank_after=False)
    # Blank where timing would sit on Tradução
    _emit_chunk_blank()
    timing = format_timing_line(timings or {}, at=None, include_clock=False)
    meta = []
    if timing:
        meta.append(timing)
    if at:
        rec = format_recorded_stamp(at)
        if rec:
            meta.append(f"gravado: {rec}")
    if meta:
        # TUI → Sistema; classic → under chunk
        panel = "app" if _log_sink is not None else "main"
        _emit_voz_meta_lines(n, meta, style="dim", panel=panel)
    if finalize and _log_sink is None:
        print()


def _translated_label(from_cache=None):
    """
    Label for the translated line (no trailing colon).

    from_cache:
      True  → came from phrase cache (HIT)
      False → live Google/LLM (MISS / force / cache off path marked live)
      None  → no badge (cache disabled / legacy)
    """
    if from_cache is True:
        return "Translated [CACHE]"
    if from_cache is False:
        return "Translated [LIVE]"
    return "Translated"


# Longest role label used for column alignment of phrase text after ": ".
_ROLE_LABEL_WIDTH = len("Translated [CACHE]: ")


def _role_labels_aligned(from_cache=None):
    """
    Return (heard_label, translated_label) plain strings, same width.

    Both end with ': ' and are left-padded with spaces after the colon so the
    phrase text of Heard and Translated starts on the same column.
    """
    tlab = f"{_translated_label(from_cache)}: "
    hlab = "Heard: "
    w = max(_ROLE_LABEL_WIDTH, len(tlab), len(hlab))
    return hlab.ljust(w), tlab.ljust(w)


def chunk_text_preview(
    n, heard, translated, from_cache=None, *, source_lang=None, target_lang=None
):
    """
    Show VOZ chunk on the right rail without timing (timing after TTS).

    SOURCE → TARGET order:
        <right> [Chunk N] BR: heard…
                          EN [CACHE]: translated…
    Blank line comes after audio meta (see chunk_timings).
    Optional source_lang/target_lang override labels (``enew`` PT→LANG).
    """
    _emit_voz_chunk_block(
        n,
        heard,
        translated,
        from_cache=from_cache,
        blank_after=False,
        source_lang=source_lang,
        target_lang=target_lang,
    )


def coach_spoken(
    text: str,
    *,
    tradeoffs: str = "",
    n: int | None = None,
    question: str = "",
) -> None:
    """
    Publish Spoken EN (+ optional Trade-offs) for ``view coach`` teleprompter.

    Payload is JSON ``{"spoken", "tradeoffs", "n", "question"}`` so the viewer
    can keep a navigable history (↑/↓ when reading is done).
    """
    import json

    t = (text or "").strip()
    if not t:
        return
    payload = {
        "spoken": t,
        "tradeoffs": (tradeoffs or "").strip(),
    }
    if n is not None:
        try:
            payload["n"] = int(n)
        except Exception:
            pass
    q = (question or "").strip()
    if q:
        payload["question"] = q if len(q) <= 120 else (q[:117] + "…")
    _emit("coach_spoken", json.dumps(payload, ensure_ascii=False), panel="coach")


def coach_tradeoffs(text: str) -> None:
    """Publish Trade-offs EN for ``view coach`` (shown after Spoken teleprompter ends)."""
    # Empty string clears a previous tradeoffs block when a new answer has none.
    _emit("coach_tradeoffs", (text or "").strip(), panel="coach")


def coach_error(message: str) -> None:
    """Publish Coach API failure for ``view coach`` follow pane."""
    msg = (message or "").strip()
    if not msg:
        return
    _emit("coach_error", msg, panel="coach")


def _coach_split_paragraphs(text: str) -> list[str]:
    """
    Split coach prose into display paragraphs.

    Prefer blank-line / newline breaks; otherwise one sentence per paragraph
    so Spoken/Trade-offs get a blank line between beats.
    """
    raw = (text or "").strip()
    if not raw:
        return []
    if "\n\n" in raw:
        parts = [p.strip() for p in raw.split("\n\n") if p.strip()]
        if len(parts) > 1:
            return parts
    if "\n" in raw:
        parts = [p.strip() for p in raw.splitlines() if p.strip()]
        if len(parts) > 1:
            return parts
    # Single block → split on sentence boundaries (.?! + space/end)
    import re

    sentences = re.split(r"(?<=[.!?])\s+", raw)
    parts = [s.strip() for s in sentences if s.strip()]
    return parts if parts else [raw]


def _coach_emit_section_rich(
    *,
    spoken_label: str,
    spoken_text: str,
    se_items,
    arch_items,
    trades_text: str,
    se_label: str,
    arch_label: str,
    trades_label: str,
):
    e = _rich_escape
    _emit("rich", f"  [bold green]{e(spoken_label)}[/]", panel="coach")
    spoken_paras = _coach_split_paragraphs(spoken_text)
    for i, para in enumerate(spoken_paras):
        if i > 0:
            _emit_chunk_blank(panel="coach")
        _emit(
            "rich",
            f"  [bold white on #1e2a3a]{e(para)}[/]",
            panel="coach",
        )

    se_list = list(se_items or [])
    arch_list = list(arch_items or [])
    if se_list or arch_list:
        if spoken_paras:
            _emit_chunk_blank(panel="coach")
        for b in se_list:
            _emit(
                "rich",
                f"  [magenta]· SE[/][dim] ({e(se_label)}):[/] [white]{e(b)}[/]",
                panel="coach",
            )
        # One blank line between SE block and Arch block only
        if se_list and arch_list:
            _emit_chunk_blank(panel="coach")
        for b in arch_list:
            _emit(
                "rich",
                f"  [blue]· Arch[/][dim] ({e(arch_label)}):[/] [white]{e(b)}[/]",
                panel="coach",
            )

    trades_paras = _coach_split_paragraphs(trades_text)
    if trades_paras:
        if spoken_paras or se_list or arch_list:
            _emit_chunk_blank(panel="coach")
        _emit(
            "rich",
            f"  [bold #e0a020]· {e(trades_label)}:[/]",
            panel="coach",
        )
        for i, para in enumerate(trades_paras):
            if i > 0:
                _emit_chunk_blank(panel="coach")
            _emit("rich", f"  [white]{e(para)}[/]", panel="coach")


def coach_pt_section(
    n,
    *,
    spoken_pt: str = "",
    software_engineer_pt=None,
    architect_pt=None,
    tradeoffs_pt: str = "",
):
    """
    Append pt-BR mirror under an already-emitted English coach block (async path).
    """
    spoken_br = (spoken_pt or "").strip()
    se_br = [str(x).strip() for x in (software_engineer_pt or []) if str(x).strip()][:4]
    arch_br = [str(x).strip() for x in (architect_pt or []) if str(x).strip()][:4]
    trades_br = (tradeoffs_pt or "").strip()
    if not (spoken_br or se_br or arch_br or trades_br):
        return
    with _print_lock:
        if _log_sink is not None:
            _emit_chunk_blank(panel="coach")
            _emit_chunk_blank(panel="coach")
            _emit(
                "rich",
                "  [bold #7aa2f7]── Versão pt-BR (leitura) ──[/]",
                panel="coach",
            )
            _coach_emit_section_rich(
                spoken_label="▶ Falado (pt-BR):",
                spoken_text=spoken_br,
                se_items=se_br,
                arch_items=arch_br,
                trades_text=trades_br,
                se_label="Eng. de Software",
                arch_label="Arquiteto",
                trades_label="Trade-offs",
            )
            _emit_chunk_blank(panel="coach")
            return
        print()
        print()
        print(f"\r\033[K  {Fore.CYAN}── Versão pt-BR ──{Style.RESET_ALL}")
        print(f"\r\033[K  {Fore.GREEN}▶ Falado (pt-BR):{Style.RESET_ALL}")
        spoken_paras = _coach_split_paragraphs(spoken_br)
        for i, para in enumerate(spoken_paras):
            if i > 0:
                print()
            print(f"\r\033[K  {Fore.WHITE}{para}{Style.RESET_ALL}")
        if se_br or arch_br:
            if spoken_paras:
                print()
            for b in se_br:
                print(f"\r\033[K  {Fore.MAGENTA}· SE:{Style.RESET_ALL} {b}")
            if se_br and arch_br:
                print()
            for b in arch_br:
                print(f"\r\033[K  {Fore.BLUE}· Arch:{Style.RESET_ALL} {b}")
        trades_paras = _coach_split_paragraphs(trades_br)
        if trades_paras:
            if spoken_paras or se_br or arch_br:
                print()
            print(f"\r\033[K  {Fore.YELLOW}· Trade-offs:{Style.RESET_ALL}")
            for i, para in enumerate(trades_paras):
                if i > 0:
                    print()
                print(f"\r\033[K  {Fore.WHITE}{para}{Style.RESET_ALL}")
        print()


def coach_block(
    n,
    question_en,
    spoken_en,
    software_engineer=None,
    architect=None,
    *,
    tradeoffs: str = "",
    spoken_pt: str = "",
    software_engineer_pt=None,
    architect_pt=None,
    tradeoffs_pt: str = "",
    provider: str = "",
    pt_pending: bool = False,
):
    """
    Interview Coach on the **coach** panel (under LC).

    English block first (always speak EN). pt-BR may arrive later via
    ``coach_pt_section`` when ``pt_pending`` / async translation is used.
    """
    q = (question_en or "").strip()
    spoken = (spoken_en or "").strip()
    se = [str(x).strip() for x in (software_engineer or []) if str(x).strip()][:4]
    arch = [str(x).strip() for x in (architect or []) if str(x).strip()][:4]
    trades = (tradeoffs or "").strip()
    spoken_br = (spoken_pt or "").strip()
    se_br = [str(x).strip() for x in (software_engineer_pt or []) if str(x).strip()][:4]
    arch_br = [str(x).strip() for x in (architect_pt or []) if str(x).strip()][:4]
    trades_br = (tradeoffs_pt or "").strip()
    has_pt = bool(spoken_br or se_br or arch_br or trades_br)
    prov = (provider or "").strip()
    prefix = f"[Coach {n}] "

    with _print_lock:
        if _log_sink is not None:
            e = _rich_escape
            _emit_chunk_blank(panel="coach")
            q_show = q if len(q) <= 160 else (q[:157] + "…")
            _emit(
                "rich",
                f"[bold yellow]{e(prefix)}[/][white]Q: [/][cyan]{e(q_show)}[/]"
                + (f" [dim]· {e(prov)}[/]" if prov else ""),
                panel="coach",
            )
            _coach_emit_section_rich(
                spoken_label="▶ Spoken (EN) — diga isto:",
                spoken_text=spoken,
                se_items=se,
                arch_items=arch,
                trades_text=trades,
                se_label="Software Engineer",
                arch_label="Architect",
                trades_label="Trade-offs",
            )
            # Structured event for view-coach teleprompter (Spoken + Trade-offs together)
            if spoken:
                coach_spoken(spoken, tradeoffs=trades, n=n, question=q)
            else:
                coach_tradeoffs(trades)
            if has_pt:
                # Inline PT (sync / legacy)
                _emit_chunk_blank(panel="coach")
                _emit_chunk_blank(panel="coach")
                _emit(
                    "rich",
                    "  [bold #7aa2f7]── Versão pt-BR (leitura) ──[/]",
                    panel="coach",
                )
                _coach_emit_section_rich(
                    spoken_label="▶ Falado (pt-BR):",
                    spoken_text=spoken_br,
                    se_items=se_br,
                    arch_items=arch_br,
                    trades_text=trades_br,
                    se_label="Eng. de Software",
                    arch_label="Arquiteto",
                    trades_label="Trade-offs",
                )
            elif pt_pending:
                _emit(
                    "rich",
                    "  [dim]pt-BR em breve…[/]",
                    panel="coach",
                )
            _emit_chunk_blank(panel="coach")
            return
        print(f"\r\033[K{Fore.YELLOW}{Style.BRIGHT}{prefix}{Style.RESET_ALL}Q: {q}")
        print(f"\r\033[K  {Fore.GREEN}▶ Spoken (EN):{Style.RESET_ALL}")
        spoken_paras = _coach_split_paragraphs(spoken)
        for i, para in enumerate(spoken_paras):
            if i > 0:
                print()
            print(f"\r\033[K  {Fore.WHITE}{Style.BRIGHT}{para}{Style.RESET_ALL}")
        if se or arch:
            if spoken_paras:
                print()
            for b in se:
                print(
                    f"\r\033[K  {Fore.MAGENTA}· SE (Software Engineer):{Style.RESET_ALL} {b}"
                )
            if se and arch:
                print()
            for b in arch:
                print(f"\r\033[K  {Fore.BLUE}· Arch (Architect):{Style.RESET_ALL} {b}")
        trades_paras = _coach_split_paragraphs(trades)
        if trades_paras:
            if spoken_paras or se or arch:
                print()
            print(f"\r\033[K  {Fore.YELLOW}· Trade-offs:{Style.RESET_ALL}")
            for i, para in enumerate(trades_paras):
                if i > 0:
                    print()
                print(f"\r\033[K  {Fore.WHITE}{para}{Style.RESET_ALL}")
        if has_pt:
            print()
            print()
            print(f"\r\033[K  {Fore.CYAN}── Versão pt-BR ──{Style.RESET_ALL}")
            print(f"\r\033[K  {Fore.GREEN}▶ Falado (pt-BR):{Style.RESET_ALL}")
            spoken_br_paras = _coach_split_paragraphs(spoken_br)
            for i, para in enumerate(spoken_br_paras):
                if i > 0:
                    print()
                print(f"\r\033[K  {Fore.WHITE}{para}{Style.RESET_ALL}")
            if se_br or arch_br:
                if spoken_br_paras:
                    print()
                for b in se_br:
                    print(f"\r\033[K  {Fore.MAGENTA}· SE:{Style.RESET_ALL} {b}")
                if se_br and arch_br:
                    print()
                for b in arch_br:
                    print(f"\r\033[K  {Fore.BLUE}· Arch:{Style.RESET_ALL} {b}")
            trades_br_paras = _coach_split_paragraphs(trades_br)
            if trades_br_paras:
                if spoken_br_paras or se_br or arch_br:
                    print()
                print(f"\r\033[K  {Fore.YELLOW}· Trade-offs:{Style.RESET_ALL}")
                for i, para in enumerate(trades_br_paras):
                    if i > 0:
                        print()
                    print(f"\r\033[K  {Fore.WHITE}{para}{Style.RESET_ALL}")
        elif pt_pending:
            print(f"\r\033[K  {Fore.CYAN}pt-BR em breve…{Style.RESET_ALL}")
        print()


def live_caption_block(n, original, translated, from_cache=None):
    """
    Final Live Captions pair on Tradução **LC pane** (TUI) or left rail (classic).

        [LC 3]  Caption:    English caption from Windows…
                Translated: Tradução em português…

    from_cache: True=HIT badge, False=LIVE badge, None=plain.
    Only call for **stable/final** utterances (not partial growth spam).
    """
    original = (original or "").strip()
    translated = (translated or "").strip()
    if not original and not translated:
        return
    # Never leave Caption without a visible Translated line
    if original and not translated:
        translated = "[!] (sem tradução)"
    is_err = translated.startswith("[ERROR]") or translated.startswith("[!]")
    prefix = f"[LC {n}] "
    indent = " " * len(prefix)
    hlab, tlab = _role_labels_aligned(from_cache)
    # Caption (not mic Heard) — keep column width from aligned labels
    hlab = ("Caption: ").ljust(len(hlab))
    with _print_lock:
        if _log_sink is not None:
            e = _rich_escape
            # Blank before so the pair is never glued under the LC logo/header
            _emit_chunk_blank(panel="lc")
            _emit(
                "rich",
                f"[bold magenta]{e(prefix)}[/][white]{e(hlab)}[/][green]{e(original)}[/]",
                panel="lc",
            )
            # Respiro entre Caption e Translated
            if original and translated:
                _emit_chunk_blank(panel="lc")
            if is_err:
                lab = f"{indent}[bold red]{e(tlab)}[/]"
                body = f"[bold red]{e(translated)}[/]"
            elif from_cache is True:
                lab = f"{indent}[bold magenta]{e(tlab)}[/]"
                body = f"[bold white on #1e2a3a]{e(translated)}[/]"
            elif from_cache is False:
                lab = f"{indent}[bold cyan]{e(tlab)}[/]"
                body = f"[bold white on #1e2a3a]{e(translated)}[/]"
            else:
                lab = f"{indent}[bold cyan]{e(tlab)}[/]"
                body = f"[bold white on #1e2a3a]{e(translated)}[/]"
            _emit("rich", f"{lab}{body}", panel="lc")
            # Blank after LC pair so it never sticks under captions chrome
            _emit_chunk_blank(panel="lc")
            return
        print(
            "\r\033[K"
            + Fore.MAGENTA
            + Style.BRIGHT
            + prefix
            + Style.RESET_ALL
            + Fore.WHITE
            + hlab
            + Fore.GREEN
            + original
        )
        if from_cache is True:
            col = Fore.MAGENTA + Style.BRIGHT
        else:
            col = Fore.CYAN + Style.BRIGHT
        print(
            "\r\033[K" + indent + col + tlab + Style.RESET_ALL + Fore.WHITE + translated
        )
        print()


def clock_hhmmss(stamp=None):
    """
    Return HH:MM:SS for a DB/local timestamp string, datetime, or now.
    Accepts 'YYYY-MM-DD HH:MM:SS', 'HH:MM:SS', or empty → current time.
    """
    import datetime as _dt

    if stamp is None or stamp == "":
        return _dt.datetime.now().strftime("%H:%M:%S")
    if hasattr(stamp, "strftime"):
        return stamp.strftime("%H:%M:%S")
    text = str(stamp).strip()
    # '2026-07-16 14:32:05' or '14:32:05'
    if len(text) >= 19 and text[10] in (" ", "T"):
        return text[11:19]
    if len(text) >= 8 and text[2] == ":" and text[5] == ":":
        return text[:8]
    return _dt.datetime.now().strftime("%H:%M:%S")


def format_recorded_stamp(stamp):
    """Human label for DB created_at (date + time)."""
    if not stamp:
        return ""
    text = str(stamp).strip().replace("T", " ")
    if len(text) >= 19:
        return text[:19]
    return text


def resolve_share_path(path):
    """
    Absolute path suited for attaching/opening on the host OS.

    Converts WSL ``/mnt/c/...`` → ``C:\\...`` so Explorer / Teams / WhatsApp
    Desktop can open the file when LiveLingo runs under WSL.
    """
    import os
    import re

    if not path:
        return ""
    text = str(path).strip()
    if not text:
        return ""
    try:
        abs_path = os.path.abspath(text)
    except OSError:
        abs_path = text

    # WSL mount: /mnt/c/Users/... → C:\Users\...
    m = re.match(r"^/mnt/([a-zA-Z])/(.*)$", abs_path.replace("\\", "/"))
    if m:
        drive = m.group(1).upper()
        rest = m.group(2).replace("/", "\\")
        return f"{drive}:\\{rest}"

    # Already Windows-style or native POSIX outside /mnt
    if os.name == "nt":
        return os.path.normpath(abs_path)
    return abs_path


# Audio status strings by TARGET_LANG (display only).
_AUDIO_I18N = {
    "en": {
        "not_generated": "(not generated yet — use r / rN)",
        "missing": "(file missing — use r / rN)",
        "saving": "(saving to disk…)",
    },
    "pt": {
        "not_generated": "(ainda não gerado — use r / rN)",
        "missing": "(arquivo ausente — use r / rN)",
        "saving": "(gravando em disco…)",
    },
    "es": {
        "not_generated": "(aún no generado — use r / rN)",
        "missing": "(archivo ausente — use r / rN)",
        "saving": "(guardando en disco…)",
    },
    "fr": {
        "not_generated": "(pas encore généré — utilisez r / rN)",
        "missing": "(fichier absent — utilisez r / rN)",
        "saving": "(enregistrement…)",
    },
    "de": {
        "not_generated": "(noch nicht erzeugt — r / rN)",
        "missing": "(Datei fehlt — r / rN)",
        "saving": "(wird gespeichert…)",
    },
    "it": {
        "not_generated": "(non ancora generato — usa r / rN)",
        "missing": "(file assente — usa r / rN)",
        "saving": "(salvataggio…)",
    },
    "zh": {
        "not_generated": "(尚未生成 — 用 r / rN)",
        "missing": "(文件不存在 — 用 r / rN)",
        "saving": "(正在写入磁盘…)",
    },
    "ja": {
        "not_generated": "(未生成 — r / rN)",
        "missing": "(ファイルなし — r / rN)",
        "saving": "(保存中…)",
    },
}


def _ui_lang_code():
    """SOURCE_LANG code for UI chrome (labels, audio status) — not TARGET."""
    try:
        import config as cfg

        code = (getattr(cfg, "SOURCE_LANG", "en") or "en").lower().strip()
    except Exception:
        code = "en"
    if "-" in code:
        code = code.split("-", 1)[0]
    if code in ("por", "pt-br", "pt_br", "br", "bra"):
        code = "pt"
    if code in ("cn", "zh-cn", "zh-tw", "cmn"):
        code = "zh"
    if code in ("jp",):
        code = "ja"
    if code in ("ger", "deu"):
        code = "de"
    if code in ("ita",):
        code = "it"
    return code if code in _AUDIO_I18N else "en"


# Back-compat alias (older call sites / docs referred to target for audio msgs)
def _target_lang_code():
    return _ui_lang_code()


def _audio_msg(key):
    """Localized audio status snippet for current SOURCE_LANG (UI language)."""
    pack = _AUDIO_I18N.get(_ui_lang_code()) or _AUDIO_I18N["en"]
    return pack.get(key) or _AUDIO_I18N["en"].get(key, "")


def _audio_path_exists(path):
    """True if path or its share form is a real file on this OS."""
    import os

    if not path or not str(path).strip():
        return False
    candidates = [str(path).strip()]
    try:
        share = resolve_share_path(path)
        if share and share not in candidates:
            candidates.append(share)
    except Exception:
        pass
    # Relative → absolute from cwd (project root when launched via livelingo.bat)
    for p in list(candidates):
        try:
            abs_p = os.path.abspath(p)
            if abs_p not in candidates:
                candidates.append(abs_p)
        except OSError:
            pass
    for p in candidates:
        try:
            if os.path.isfile(p):
                return True
        except OSError:
            continue
    return False


def format_audio_lines(path, missing_hint=None, pending_write=False, max_width=None):
    """
    Return list of plain display lines for a chunk audio reference.

    Empty path → **no lines** (do not print “not generated yet — use r / rN”).
    pending_write=True → path only (WAV still flushing in background; audio
    may already have been played from memory — do NOT show "missing").
    Missing on disk (and not pending) → path only (no extra “use r / rN” note).

    Paths are always the **full** host path (no middle ``…`` ellipsis).
    ``max_width`` is accepted for API compat but does **not** truncate the
    path — the right-rail emitter wraps long lines with hang-indent instead.
    """
    del max_width  # never truncate folder/file names (user needs full path)
    del missing_hint  # kept for call-site compat; no longer shown when empty
    label = "audio: "

    def _one(path_disp: str) -> str:
        return f"{label}{str(path_disp or '')}"

    if not path or not str(path).strip():
        # Sound OFF / TTS skipped: omit the whole audio: line (less noise).
        return []

    share = resolve_share_path(path)
    display = share or path

    if pending_write:
        # File will appear shortly — show full path even while flushing.
        return [_one(display)]

    if _audio_path_exists(path) or _audio_path_exists(share):
        return [_one(display)]

    # Path known but file not on disk yet / deleted — still show the path only.
    # (No second-line “file missing — use r / rN” clutter.)
    return [_one(display)]


def _voz_audio_line_width(n=None) -> int:
    """Usable width for one right-rail audio meta line (under [Chunk N] indent)."""
    _pad, _cw, _lw, right_w, _ls, _rs = _rail_geometry(margin=3)
    prefix = f"[Chunk {n if n is not None else 0}] "
    # Use a typical prefix width; caller may pass real n for accuracy
    meta_indent = len(prefix) if n is not None else len("[Chunk 999] ")
    return max(12, right_w - meta_indent)


def _emit_audio_path_one_line(n, path, *, pending_write=False, panel="app"):
    """
    Emit audio file path with chunk reference.

    TUI default: **Sistema** panel — e.g. ``[Chunk 12] audio: C:\\…\\chunk_12.wav``
    so the Tradução tab stays translation-only.
    Classic terminal: yellow line under the chunk (same text).
    """
    lines = format_audio_lines(path, pending_write=pending_write)
    pad, content_w, _lw, _rw, _ls, _rs = _rail_geometry(margin=3)
    prefix = f"[Chunk {n}] " if n is not None else ""
    with _print_lock:
        for text in lines:
            text = (text or "").strip()
            if not text:
                continue
            # Prefer basename + full path for clarity on Sistema
            try:
                import os

                base = os.path.basename(str(path).replace("\\", "/"))
            except Exception:
                base = ""
            if base and "audio:" in text.lower() and base not in text:
                # audio: fullpath → keep fullpath; also explicit file tag
                line = f"{prefix}{text}"
            else:
                line = f"{prefix}{text}"
            if _log_sink is not None:
                e = _rich_escape
                # Sistema: chunk ref + path (no right-align padding clutter)
                _emit(
                    "dim",
                    f"{e(line)}",
                    panel=panel if panel else "app",
                )
                # Extra clear line: file name only with chunk
                if base:
                    _emit(
                        "dim",
                        f"{prefix}arquivo: {e(base)}",
                        panel=panel if panel else "app",
                    )
            else:
                # Classic: one yellow line with chunk prefix
                print(
                    "\r\033[K"
                    + pad
                    + Fore.YELLOW
                    + Style.BRIGHT
                    + line
                    + Style.RESET_ALL
                )


def print_audio_ref(n, path, indent=None, pending_write=False):
    """Print full audio path for chunk N on Sistema (TUI) / under chunk (classic)."""
    del indent  # geometry owns indent
    if not path or not str(path).strip():
        return
    # TUI → Sistema; classic → terminal under chunk
    panel = "app" if _log_sink is not None else "main"
    _emit_audio_path_one_line(n, path, pending_write=pending_write, panel=panel)
    if _log_sink is None:
        _emit_chunk_blank()


def format_timing_line(timings, extra=None, at=None, include_clock=True):
    """
    Build the same timing string used in live logs, e.g.
    timing: STT 1.61s | translate 0.73s | TTS 15.47s | ... | 14:32:05

    at: DB/local stamp used for HH:MM:SS (if set).
    include_clock: when True and at is empty, use current time (live logs).
    """
    if not timings:
        if include_clock and at:
            return f"timing: — | {clock_hhmmss(at)}"
        return ""
    parts = []
    if "stt" in timings:
        parts.append("STT {stt:.2f}s".format(**timings))
    if "translate" in timings:
        parts.append("translate {translate:.2f}s".format(**timings))
    if timings.get("tts_engine"):
        eng = str(timings.get("tts_engine") or "")
        voice = str(timings.get("tts_voice") or "").strip()
        if voice:
            parts.append(f"engine={eng}({voice})")
        else:
            parts.append(f"engine={eng}")
    if timings.get("tts_skipped"):
        parts.append("TTS —")
    elif "tts" in timings:
        parts.append("TTS {tts:.2f}s".format(**timings))
    if timings.get("tts_first_ms") is not None:
        parts.append("first_chunk {tts_first_ms}ms".format(**timings))
    elif timings.get("tts_first") is not None:
        # legacy seconds
        parts.append("first_audio {tts_first:.2f}s".format(**timings))
    if timings.get("tts_start") is not None:
        parts.append("tts_start {tts_start:.2f}s".format(**timings))
    if timings.get("time_to_audio") is not None:
        parts.append("hear {time_to_audio:.2f}s".format(**timings))
    if "total" in timings:
        parts.append("total {total:.2f}s".format(**timings))
    if not parts:
        return ""
    line = "timing: " + " | ".join(parts)
    if extra:
        line = f"{line}  {extra}"
    # Right-side clock: when the translation was produced / recorded.
    if at:
        line = f"{line} | {clock_hhmmss(at)}"
    elif include_clock:
        line = f"{line} | {clock_hhmmss()}"
    return line


def chunk_timings(
    n, timings, extra=None, at=None, audio_path=None, audio_pending=False
):
    """
    Meta for a live VOZ chunk:

    Tradução (main): blank separators only (Heard/Translated stay clean).

    Sistema (app) in TUI:
        [Chunk N] timing: STT … | translate … | TTS …
        [Chunk N] gravado: …
        [Chunk N] audio: C:\\…\\chunk_N.wav
        [Chunk N] arquivo: chunk_N.wav
    """
    # Timing body without clock; extra as its own line (clearer on Sistema)
    timing = format_timing_line(timings, extra=None, at=None, include_clock=False)
    meta = []
    if timing:
        meta.append(timing)
    extra_s = " ".join(str(extra or "").split())
    if extra_s:
        meta.append(extra_s)
    if at:
        rec = format_recorded_stamp(at)
        if rec:
            meta.append(f"gravado: {rec}")

    # Blank on Tradução in place of the timing block
    _emit_chunk_blank()

    if meta:
        if _log_sink is not None:
            # Sistema tab — technical meta, not mixed with Heard/Translated
            prefix = f"[Chunk {n}] "
            for line in meta:
                _emit("dim", f"{prefix}{line}", panel="app")
        else:
            _emit_voz_meta_lines(n, meta, style="dim", panel="main")

    if audio_path is not None and str(audio_path).strip():
        # File path + chunk ref → Sistema only (TUI); classic under chunk
        panel = "app" if _log_sink is not None else "main"
        _emit_audio_path_one_line(
            n,
            audio_path,
            pending_write=bool(audio_pending),
            panel=panel,
        )
        if _log_sink is None:
            _emit_chunk_blank()
    # Separate VOZ chunks on Tradução
    _emit_chunk_blank()


def chunk_stream_start(n, heard):
    """
    Print VOZ stream skeleton on the right rail (SOURCE heard + TARGET …).

    Single-line bodies so classic \\033[1A updates stay aligned.
    """
    heard = (heard or "").strip()
    pad, _cw, _lw, right_w, _ls, right_shift = _rail_geometry(margin=3)
    src_l, tgt_l = _voz_lang_pair()
    prefix = f"[Chunk {n}] "
    lab_src = f"{prefix}{src_l}: "
    lab_tgt = f"{' ' * len(prefix)}{tgt_l}: "
    head = pad + right_shift
    src_budget = max(8, right_w - len(lab_src))
    tgt_budget = max(8, right_w - len(lab_tgt))
    heard_disp = _one_line(heard, src_budget)
    with _print_lock:
        if _log_sink is not None:
            e = _rich_escape
            # 1) SOURCE first
            _emit(
                "rich",
                f"{head}"
                f"[bold yellow]{e(prefix)}[/]"
                f"[white]{e(src_l)}: [/]"
                f"[green]{e(heard_disp)}[/]",
            )
            # 2) TARGET placeholder
            _emit(
                "rich",
                f"{head}"
                f"[white]{e(' ' * len(prefix))}[/]"
                f"[bold blue]{e(tgt_l)}: [/]"
                f"[bold white]…[/]",
            )
            return
        print(
            "\r\033[K"
            + head
            + Fore.YELLOW
            + Style.BRIGHT
            + prefix
            + Style.RESET_ALL
            + Fore.WHITE
            + f"{src_l}: "
            + Fore.GREEN
            + heard_disp
            + Style.RESET_ALL
        )
        print(
            "\r\033[K"
            + head
            + (" " * len(prefix))
            + Fore.BLUE
            + Style.BRIGHT
            + f"{tgt_l}: "
            + Style.RESET_ALL
            + Fore.WHITE
            + "…"
        )


def chunk_stream_update(n, translated):
    """Overwrite/append the translated (target) row while LLM tokens stream."""
    translated = (translated or "").strip() or "…"
    pad, _cw, _lw, right_w, _ls, right_shift = _rail_geometry(margin=3)
    _src_l, tgt_l = _voz_lang_pair()
    prefix = f"[Chunk {n}] "
    # Target is line 2 (hang-indent under source prefix)
    lab_tgt = f"{' ' * len(prefix)}{tgt_l}: "
    head = pad + right_shift
    budget = max(8, right_w - len(lab_tgt))
    disp = _one_line(translated, budget)
    with _print_lock:
        if _log_sink is not None:
            e = _rich_escape
            _emit(
                "rich",
                f"{head}"
                f"[white]{e(' ' * len(prefix))}[/]"
                f"[bold blue]{e(tgt_l)}: [/]"
                f"[bold white]{e(disp)}[/]",
            )
            return
        # Classic: cursor after tgt (line 2); go up 1 and rewrite target only.
        sys.stdout.write(
            "\033[1A\r\033[K"
            + head
            + (" " * len(prefix))
            + Fore.BLUE
            + Style.BRIGHT
            + f"{tgt_l}: "
            + Style.RESET_ALL
            + Fore.WHITE
            + disp
            + "\n"
        )
        sys.stdout.flush()


def chunk_stream_done(
    n, heard, translated, from_cache=None, *, source_lang=None, target_lang=None
):
    """
    Finalize streamed VOZ block on the right rail (full wrap).

    Classic: cursor after compact stream → move up 2 and replace with full block.
    TUI: append final right-rail block (no cursor rewrite).
    Blank after audio comes from chunk_timings.
    """
    if _log_sink is not None:
        _emit_voz_chunk_block(
            n,
            heard,
            translated,
            from_cache=from_cache,
            blank_after=False,
            source_lang=source_lang,
            target_lang=target_lang,
        )
        return
    with _print_lock:
        # Clear compact src + tgt rows, then print full right-rail block.
        sys.stdout.write("\033[2A\r\033[K")
        # _emit_voz_chunk_block acquires the lock again (RLock) — OK.
        _emit_voz_chunk_block(
            n,
            heard,
            translated,
            from_cache=from_cache,
            blank_after=False,
            source_lang=source_lang,
            target_lang=target_lang,
        )
        sys.stdout.flush()


def _synonym_md_to_rich(line: str) -> str:
    """
    Convert simple Markdown (**bold**, *italic*) to Rich markup for TUI.
    Section headers (1. **Title**:) get stronger color.
    """
    import re

    e = _rich_escape
    s = (line or "").rstrip()
    if not s:
        return ""

    # Numbered section header: 1. **Significado e Uso**:
    m = re.match(r"^(\d+\.\s*)\*\*(.+?)\*\*(\s*:?\s*)$", s)
    if m:
        return f"[bold magenta]{e(m.group(1))}{e(m.group(2))}{e(m.group(3))}[/]"

    # Bullet with bold label: - **Frase em Inglês**: rest
    m = re.match(r"^(\s*[-•]\s*)\*\*(.+?)\*\*(\s*:?\s*)(.*)$", s)
    if m:
        rest = m.group(4) or ""
        rest_fmt = _synonym_inline_md(rest)
        return (
            f"[dim]{e(m.group(1))}[/]"
            f"[bold cyan]{e(m.group(2))}{e(m.group(3))}[/]"
            f"{rest_fmt}"
        )

    # Indented translation line: **Tradução**: ...
    m = re.match(r"^(\s*)\*\*(.+?)\*\*(\s*:?\s*)(.*)$", s)
    if m:
        rest = m.group(4) or ""
        return (
            f"{e(m.group(1))}"
            f"[bold green]{e(m.group(2))}{e(m.group(3))}[/]"
            f"{_synonym_inline_md(rest)}"
        )

    # Plain bullet synonym list: - Quick (Rápido)
    m = re.match(r"^(\s*[-•]\s*)(.+)$", s)
    if m:
        return f"[yellow]{e(m.group(1))}[/][white]{_synonym_inline_md(m.group(2))}[/]"

    return f"[white]{_synonym_inline_md(s)}[/]"


def _synonym_inline_md(s: str) -> str:
    """Inline **bold** and *italic* → Rich; escape the rest."""
    import re

    e = _rich_escape
    if not s:
        return ""

    # Tokenize by **...** then *...*
    out = []
    pos = 0
    # Bold first
    pattern = re.compile(r"\*\*(.+?)\*\*|\*(.+?)\*|`(.+?)`")
    for m in pattern.finditer(s):
        if m.start() > pos:
            out.append(e(s[pos : m.start()]))
        if m.group(1) is not None:
            out.append(f"[bold yellow]{e(m.group(1))}[/]")
        elif m.group(2) is not None:
            out.append(f"[bold cyan]{e(m.group(2))}[/]")
        else:
            out.append(f"[dim]{e(m.group(3))}[/]")
        pos = m.end()
    if pos < len(s):
        out.append(e(s[pos:]))
    return "".join(out)


def _synonym_md_to_ansi(line: str) -> str:
    """Classic terminal: **bold** / *word* without raw asterisks."""
    import re

    s = (line or "").rstrip()
    if not s:
        return ""

    m = re.match(r"^(\d+\.\s*)\*\*(.+?)\*\*(\s*:?\s*)$", s)
    if m:
        return (
            Fore.MAGENTA
            + Style.BRIGHT
            + m.group(1)
            + m.group(2)
            + m.group(3)
            + Style.RESET_ALL
        )

    def repl_bold(mo):
        return Style.BRIGHT + Fore.YELLOW + mo.group(1) + Style.RESET_ALL

    def repl_ital(mo):
        return Fore.CYAN + Style.BRIGHT + mo.group(1) + Style.RESET_ALL

    def repl_code(mo):
        return Style.DIM + mo.group(1) + Style.RESET_ALL

    # Strip markdown markers while coloring
    s2 = re.sub(r"\*\*(.+?)\*\*", repl_bold, s)
    s2 = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", repl_ital, s2)
    s2 = re.sub(r"`(.+?)`", repl_code, s2)
    if s.lstrip().startswith(("-", "•")):
        return Fore.YELLOW + s2 + Style.RESET_ALL
    return Fore.WHITE + s2 + Style.RESET_ALL


def synonyms_result(word, text):
    """
    Print synonym explanation with readable formatting.

    Converts LLM Markdown (**headers**, *emphasis*) to Rich (TUI) or ANSI
    (classic) instead of showing raw asterisks.
    """
    word = (word or "").strip()
    body = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    rule = "=" * 64
    pad = _pad(3)

    lines_out = []
    for raw_line in body.split("\n"):
        # Soft-wrap very long lines for classic; TUI RichLog wraps too
        lines_out.append(raw_line)

    with _print_lock:
        if _log_sink is not None:
            _emit("rich", f"{pad}[bold cyan]{rule}[/]")
            w_esc = _rich_escape((word or "").upper())
            _emit(
                "rich",
                f"{pad}[bold cyan]  ★ Sinônimos / Meaning: [/][bold yellow]{w_esc}[/]",
            )
            _emit("rich", f"{pad}[bold cyan]{rule}[/]")
            _emit("raw", "")
            for ln in lines_out:
                if not ln.strip():
                    _emit("raw", "")
                    continue
                _emit("rich", pad + _synonym_md_to_rich(ln))
            _emit("raw", "")
            _emit("rich", f"{pad}[bold cyan]{rule}[/]")
            return

        print()
        print("\r\033[K" + pad + Fore.CYAN + rule)
        print(
            "\r\033[K"
            + pad
            + Fore.CYAN
            + Style.BRIGHT
            + f"  ★ Sinônimos / Meaning: "
            + Fore.YELLOW
            + (word or "").upper()
            + Style.RESET_ALL
        )
        print("\r\033[K" + pad + Fore.CYAN + rule + Style.RESET_ALL)
        print()
        for ln in lines_out:
            if not ln.strip():
                print()
                continue
            print("\r\033[K" + pad + _synonym_md_to_ansi(ln))
        print("\r\033[K" + pad + Fore.CYAN + rule + Style.RESET_ALL)
        print()


def favorites_popup(favs, src_lang, tgt_lang):
    """
    Favorited sentences in a box frame with aligned right borders.

    Box geometry (visual columns, not Python len()):
        ╔ + INNER × ═ + ╗
        ║ + INNER content + ║
    Content is padded/truncated by display width so ★ / accents don't
    push the right border out of line.
    """
    import textwrap
    import unicodedata

    INNER = 60  # columns between the two vertical borders

    def _disp_w(s: str) -> int:
        """Terminal display width (wide chars count as 2)."""
        w = 0
        for ch in s or "":
            ea = unicodedata.east_asian_width(ch)
            if ea in ("F", "W"):
                w += 2
            elif unicodedata.category(ch) in ("Mn", "Me", "Cf"):
                continue
            else:
                w += 1
        return w

    def _fit(s: str, width: int) -> str:
        """Truncate/pad string to exactly `width` display columns."""
        s = s or ""
        # Truncate
        out = []
        w = 0
        for ch in s:
            cw = 2 if unicodedata.east_asian_width(ch) in ("F", "W") else 1
            if unicodedata.category(ch) in ("Mn", "Me", "Cf"):
                out.append(ch)
                continue
            if w + cw > width:
                break
            out.append(ch)
            w += cw
        body = "".join(out)
        pad = max(0, width - _disp_w(body))
        return body + (" " * pad)

    def format_line(text: str) -> str:
        # ║ + INNER content + ║  → same total width as ╔ + INNER × ═ + ╗
        return "║" + _fit(text, INNER) + "║"

    def center(text: str) -> str:
        tw = _disp_w(text)
        if tw >= INNER:
            return _fit(text, INNER)
        left = (INNER - tw) // 2
        return _fit((" " * left) + text, INNER)

    lines = []
    lines.append("╔" + "═" * INNER + "╗")
    lines.append(format_line(center("★ MY FAVORITES ★")))
    lines.append("╠" + "═" * INNER + "╣")

    if not favs:
        lines.append(format_line("  No favorited items in this session."))
    else:
        for chunk_num, heard, translated in favs:
            lines.append(format_line(f" [Chunk {chunk_num}]"))

            # Target language (translated) first
            tgt_prefix = f"   {tgt_lang}: "
            # Wrap by character length ≈ display width for Latin; keep prefix indent
            wrap_w = max(8, INNER - 1)
            tgt_wrapper = textwrap.TextWrapper(
                width=wrap_w,
                initial_indent=tgt_prefix,
                subsequent_indent=" " * len(tgt_prefix),
                replace_whitespace=False,
                drop_whitespace=True,
            )
            for line in tgt_wrapper.wrap((translated or "").strip() or ""):
                lines.append(format_line(line))

            # Source language (heard) second
            src_prefix = f"   {src_lang}: "
            src_wrapper = textwrap.TextWrapper(
                width=wrap_w,
                initial_indent=src_prefix,
                subsequent_indent=" " * len(src_prefix),
                replace_whitespace=False,
                drop_whitespace=True,
            )
            for line in src_wrapper.wrap((heard or "").strip() or ""):
                lines.append(format_line(line))

            lines.append(format_line(""))

    lines.append("╠" + "═" * INNER + "╣")
    lines.append(format_line(" Press [Enter] to close this window..."))
    lines.append("╚" + "═" * INNER + "╝")

    # Color borders/title without breaking geometry (color codes are zero-width)
    def _paint(line: str) -> str:
        if line.startswith("╔") or line.startswith("╚") or line.startswith("╠"):
            return Fore.CYAN + line + Style.RESET_ALL
        if line.startswith("║") and line.endswith("║"):
            mid = line[1:-1]
            # Title row
            if "MY FAVORITES" in mid:
                # re-center already in mid; color the star title substring
                colored_mid = mid.replace(
                    "★ MY FAVORITES ★",
                    Fore.YELLOW
                    + Style.BRIGHT
                    + "★ MY FAVORITES ★"
                    + Style.RESET_ALL
                    + Fore.CYAN,
                )
                return (
                    Fore.CYAN
                    + "║"
                    + Style.RESET_ALL
                    + colored_mid
                    + Fore.CYAN
                    + "║"
                    + Style.RESET_ALL
                )
            if "Press [Enter]" in mid:
                return (
                    Fore.CYAN
                    + "║"
                    + Style.RESET_ALL
                    + Style.DIM
                    + mid
                    + Style.RESET_ALL
                    + Fore.CYAN
                    + "║"
                    + Style.RESET_ALL
                )
            return (
                Fore.CYAN
                + "║"
                + Style.RESET_ALL
                + mid
                + Fore.CYAN
                + "║"
                + Style.RESET_ALL
            )
        return line

    in_tui = False
    print()
    with _print_lock:
        in_tui = _log_sink is not None
        if in_tui:
            # TUI: plain geometry (no ANSI) so RichLog borders stay aligned
            for line in lines:
                _emit("raw", line)
        else:
            for line in lines:
                print(_paint(line))

    # Wait for Enter (outside print lock — TUI stdin proxy may block)
    try:
        sys.stdin.readline()
    except Exception:
        try:
            sys.__stdin__.readline()
        except Exception:
            pass
