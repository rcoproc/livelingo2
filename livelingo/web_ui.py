"""
web_ui.py
=========
Local meeting page and a read-only coach view.

The pipeline does not wait on the browser. Events sit in a bounded queue
(drop-oldest). The page binds to 127.0.0.1 and requires a per-launch token.
``/coach`` accepts no commands. ``Atualizar`` reloads the page
from ``web_page.py`` without stopping the microphone.

Run: ``python main.py --web`` or ``UI_MODE=web``.
"""

from __future__ import annotations

import asyncio
import errno
import json
import os
import queue
import re
import secrets
import socket
import threading
import webbrowser
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import urlparse

from . import ui

# Textual style tags only. Leave [Chunk N], [LC N], [LIVE], [CACHE], [ERROR].
_RICH_TAG = re.compile(
    r"\[(?:/"
    r"|bold[^\]]*"
    r"|dim[^\]]*"
    r"|italic[^\]]*"
    r"|underline[^\]]*"
    r"|white[^\]]*"
    r"|green[^\]]*"
    r"|yellow[^\]]*"
    r"|red[^\]]*"
    r"|cyan[^\]]*"
    r"|magenta[^\]]*"
    r"|blue[^\]]*"
    r")\]",
    re.IGNORECASE,
)
_PAIR_HEAD = re.compile(
    r"\[(?:Chunk|LC)\s+(\d+)\]\s*(.+?):\s*(.*)$",
    re.IGNORECASE,
)
# ``e`` and ``e248`` edit in the page. The TUI path reads the terminal.
_EDIT_CMD = re.compile(r"^e\s*(\d+)?$", re.IGNORECASE)
# Bare ``t`` asks for the target on the page. ``t ES`` still dispatches.
_TARGET_ASK = re.compile(r"^t$", re.IGNORECASE)
_TARGET_CODES = ("EN", "PT", "ES", "FR", "DE", "IT", "ZH", "JA")

_STAGE_ALIAS = {
    "listen": "mic",
    "listening": "mic",
    "vad": "mic",
    "hearing": "mic",
    "trad": "translate",
    "tr": "translate",
    "translating": "translate",
    "cable": "play",
    "out": "play",
    "playback": "play",
    "playing": "play",
    "ready": "play",
    "done": "idle",
    "ready_text": "idle",
    "complete": "idle",
}
_STAGES = frozenset({"idle", "mic", "stt", "translate", "tts", "play"})
_MAX_CMD = 400
_MAX_EDIT = 2000
_Q_MAX = 400
_MAX_PAIRS = 800
CURRENT: Optional["WebHub"] = None


def loopback_host(host: str | None) -> str:
    """Never bind a public interface. Unknown values become 127.0.0.1."""
    h = (host or "").strip().lower()
    if h in ("localhost", "::1"):
        return "127.0.0.1"
    if h == "127.0.0.1":
        return h
    return "127.0.0.1"


def origin_ok(origin: str | None, port: int) -> bool:
    """True only for this loopback page. Browsers send Origin on WebSocket."""
    if not origin:
        return False
    try:
        parsed = urlparse(origin)
    except Exception:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    if (parsed.hostname or "").lower() not in ("127.0.0.1", "localhost"):
        return False
    got = parsed.port
    if got is None:
        got = 443 if parsed.scheme == "https" else 80
    return int(got) == int(port)


def _unescape_rich(text: str) -> str:
    """Undo Rich's ``\\[`` / ``\\\\`` so markers like ``[Chunk N]`` stay visible."""
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        if text[i] == "\\" and i + 1 < n and text[i + 1] in "\\[":
            out.append(text[i + 1])
            i += 2
            continue
        out.append(text[i])
        i += 1
    return "".join(out)


def strip_rich(text: str) -> str:
    # Drop style tags first, then unescape. The other order would eat a
    # spoken ``[bold]`` that Rich had already escaped.
    return _unescape_rich(_RICH_TAG.sub("", text or "")).strip()


def new_token() -> str:
    return secrets.token_urlsafe(18)


class WebHub:
    """Thread-safe event fan-out. ``publish`` / ``on_ui`` never block the pipeline."""

    def __init__(
        self,
        pipeline,
        dispatch: Callable,
        synonym_lookup,
        *,
        token: str,
        port: int,
    ):
        self.pipeline = pipeline
        self._dispatch = dispatch
        self.synonym_lookup = synonym_lookup
        self.token = token
        self.port = int(port)
        self.speaking = False
        self._q: queue.Queue = queue.Queue(maxsize=_Q_MAX)
        self._hold: dict | None = None
        self._pairs: list[dict] = []
        self._pair_index: dict[str, int] = {}
        self._hidden: set[str] = set()
        self._coach: dict | None = None
        self._max_pairs = _MAX_PAIRS
        self._state_lock = threading.Lock()
        self._clients: list[tuple[Any, str]] = []
        self._clients_lock = threading.Lock()
        self._cmd_lock = threading.Lock()

    def set_speaking(self, on: bool) -> None:
        self.speaking = bool(on)
        self.push({"type": "status", **self.status_body()})

    def status_body(self) -> dict:
        try:
            import config as cfg

            src = str(getattr(cfg, "SOURCE_LANG", "pt") or "pt")
            tgt = str(getattr(cfg, "TARGET_LANG", "en") or "en")
        except Exception:
            src, tgt = "pt", "en"
        sound = False
        muted = False
        try:
            sound = bool(self.pipeline.is_sound_enabled())
        except Exception:
            pass
        try:
            muted = bool(self.pipeline.is_mic_muted())
        except Exception:
            pass
        listen = False
        try:
            ptt = bool(self.pipeline.is_listen_ptt_enabled())
        except Exception:
            ptt = True
        try:
            if ptt:
                listen = bool(self.pipeline.is_ptt_armed())
            else:
                listen = not muted
        except Exception:
            listen = False
        pending = False
        try:
            pending = bool(getattr(self.pipeline, "_pending_language_swap", False))
        except Exception:
            pending = False
        return {
            "source": src,
            "target": tgt,
            "sound": sound,
            "mic": "muted" if muted else "live",
            "speaking": bool(self.speaking),
            "listen": listen,
            "swap_pending": pending,
        }

    def on_pipeline_stage(self, stage: str, meta: dict | None = None) -> None:
        """Same steps the TUI bar receives. Never blocks the pipeline."""
        meta = meta or {}
        raw = str(stage or "idle").strip().lower()
        step = _STAGE_ALIAS.get(raw, raw)
        if step not in _STAGES:
            step = "idle"
        chunk = meta.get("chunk")
        try:
            chunk = int(chunk) if chunk is not None else None
        except (TypeError, ValueError):
            chunk = None
        sound = False
        try:
            sound = bool(self.pipeline.is_sound_enabled())
        except Exception:
            sound = False
        self.push(
            {"type": "stage", "stage": step, "chunk": chunk, "sound": sound}
        )

    def on_caption_pair(self, n, heard, translated, panel="lc") -> None:
        """Replace the Live Caption row while the Windows text is still growing."""
        heard = str(heard or "")
        translated = str(translated or "")
        if not heard.strip() and not translated.strip():
            return
        self.push(
            {
                "type": "pair",
                "panel": str(panel or "lc"),
                "n": str(n),
                "heard": heard,
                "translated": translated,
            }
        )

    def push(self, event: dict) -> None:
        """Drop-oldest. Never raises. Pairs stay in memory for the next page."""
        self._remember(event)
        try:
            self._q.put_nowait(event)
            return
        except queue.Full:
            pass
        try:
            self._q.get_nowait()
        except queue.Empty:
            return
        try:
            self._q.put_nowait(event)
        except queue.Full:
            pass

    def _remember(self, event: dict) -> None:
        """Keep the transcript and the latest coach card. The live queue may drop them."""
        try:
            kind = str(event.get("type") or "")
            if kind == "pair":
                key = str(event.get("n") or "")
                if not key:
                    return
                stored = dict(event)
                with self._state_lock:
                    # A new line for this number shows again after cls / cls1 / cls2.
                    self._hidden.discard(key)
                    idx = self._pair_index.get(key)
                    if idx is None:
                        self._pairs.append(stored)
                        self._pair_index[key] = len(self._pairs) - 1
                        overflow = len(self._pairs) - int(self._max_pairs)
                        if overflow > 0:
                            del self._pairs[:overflow]
                            self._pair_index = {
                                str(ev.get("n") or ""): i
                                for i, ev in enumerate(self._pairs)
                            }
                    else:
                        self._pairs[idx] = stored
            elif kind == "coach":
                with self._state_lock:
                    self._coach = dict(event)
            elif kind == "coach_tradeoffs":
                with self._state_lock:
                    state = dict(self._coach or {"type": "coach"})
                    state["type"] = "coach"
                    state["tradeoffs"] = str(event.get("text") or "")
                    self._coach = state
            elif kind == "coach_error":
                with self._state_lock:
                    self._coach = dict(event)
        except Exception:
            return

    def pairs_snapshot(self) -> list[dict]:
        with self._state_lock:
            return [dict(ev) for ev in self._pairs]

    def coach_snapshot(self) -> dict | None:
        with self._state_lock:
            return dict(self._coach) if self._coach else None

    def on_ui(self, kind: str, text: str, panel: str = "main") -> None:
        """ui.set_log_sink target. Same signature as the TUI sink."""
        kind = str(kind or "info")
        panel = str(panel or "main").lower()
        raw = text if text is not None else ""
        if kind == "coach_spoken":
            self._push_coach_spoken(raw)
            return
        if kind == "coach_error":
            self.push({"type": "coach_error", "text": strip_rich(raw)})
            return
        if kind == "coach_tradeoffs":
            self.push({"type": "coach_tradeoffs", "text": strip_rich(raw)})
            return
        plain = strip_rich(raw)
        if not plain:
            return
        if panel in ("main", "lc"):
            self._consider_pair(panel, plain)
        if kind in ("error", "warn") or plain.startswith("[ERROR]"):
            self.push({"type": "notice", "text": plain[:240]})
        elif kind == "success" and (
            plain.lstrip().startswith("Escuta")
            or plain.lstrip().startswith("Live Captions")
        ):
            self.push({"type": "notice", "text": plain.strip()[:240]})
        elif kind == "info" and (
            plain.lstrip().startswith("Próximas traduções")
            or plain.lstrip().startswith("TARGET já era")
            or plain.lstrip().startswith("TARGET inalterado")
            or plain.lstrip().startswith("Live Captions")
        ):
            self.push({"type": "notice", "text": plain.strip()[:240]})

    def _push_coach_spoken(self, raw: str) -> None:
        spoken = strip_rich(raw)
        tradeoffs = ""
        question = ""
        n = None
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                spoken = str(data.get("spoken") or "")
                tradeoffs = str(data.get("tradeoffs") or "")
                question = str(data.get("question") or "")
                n = data.get("n")
        except Exception:
            pass
        event = {
            "type": "coach",
            "spoken": spoken,
            "tradeoffs": tradeoffs,
            "question": question,
        }
        if n is not None:
            event["n"] = n
        self.push(event)

    def _consider_pair(self, panel: str, plain: str) -> None:
        head = _PAIR_HEAD.match(plain)
        if head:
            self._hold = {
                "n": head.group(1),
                "heard": (head.group(3) or "").strip(),
                "panel": panel,
            }
            return
        hold = self._hold
        if not hold or ":" not in plain:
            return
        translated = plain.split(":", 1)[1].strip()
        if not translated and not hold.get("heard"):
            return
        self.push(
            {
                "type": "pair",
                "panel": hold.get("panel") or panel,
                "n": hold.get("n"),
                "heard": hold.get("heard") or "",
                "translated": translated,
            }
        )
        self._hold = None

    def submit(self, raw: str) -> None:
        """Run one existing command off the audio threads. Coach must not call this."""
        text = (raw or "").strip()
        if not text or len(text) > _MAX_CMD:
            return
        if "\n" in text or "\r" in text:
            text = text.splitlines()[0].strip()
        if not text:
            return
        if self._open_edit_command(text):
            return
        if self._open_target_prompt(text):
            return
        if self._open_list_command(text):
            return
        if self._open_clear_command(text):
            return
        if self._open_scroll_command(text):
            return

        def _run() -> None:
            with self._cmd_lock:
                try:
                    self._dispatch(
                        self.pipeline,
                        self.synonym_lookup,
                        text,
                        text.lower(),
                        None,
                    )
                except Exception as exc:
                    self.push({"type": "notice", "text": f"Comando: {exc}"})
            self.push({"type": "status", **self.status_body()})
            self.push({"type": "favorites", "nums": self.favorite_numbers()})

        threading.Thread(target=_run, name="web-cmd", daemon=True).start()

    def _open_edit_command(self, text: str) -> bool:
        """Open ``e`` / ``eN`` in the browser. Never falls through to stdin."""
        probe = text.strip()
        if len(probe) >= 2 and probe[0] == "[" and probe[-1] == "]":
            probe = probe[1:-1].strip()
        match = _EDIT_CMD.match(probe)
        if not match:
            return False
        digits = match.group(1)
        if digits:
            num = int(digits)
            if num < 1:
                self.push({"type": "notice", "text": "Escolha a frase pelo número."})
                return True
            try:
                heard = self.pipeline.get_heard_by_chunk(num)
            except Exception as exc:
                self.push({"type": "notice", "text": f"Correção: {exc}"})
                return True
            if not heard:
                self.push(
                    {
                        "type": "notice",
                        "text": f"Frase {num} não está no histórico.",
                    }
                )
                return True
        else:
            num, heard = self._last_chunk()
            if num is None or not heard:
                self.push({"type": "notice", "text": "Nenhuma frase para corrigir."})
                return True
        self.push({"type": "edit", "n": int(num), "text": str(heard)})
        return True

    def _open_target_prompt(self, text: str) -> bool:
        """Ask the target language on the page. Never reads the terminal."""
        probe = text.strip()
        if len(probe) >= 2 and probe[0] == "[" and probe[-1] == "]":
            probe = probe[1:-1].strip()
        if not _TARGET_ASK.match(probe):
            return False
        current = ""
        cfg = getattr(self.pipeline, "cfg", None)
        if cfg is not None:
            current = str(getattr(cfg, "TARGET_LANG", "") or "")
        if not current:
            try:
                import config as app_cfg

                current = str(getattr(app_cfg, "TARGET_LANG", "") or "")
            except Exception:
                current = ""
        current = current.strip().upper() or "EN"
        codes = list(_TARGET_CODES)
        self.push(
            {
                "type": "ask",
                "kind": "target",
                "current": current,
                "codes": codes,
                "text": (
                    f"Idioma destino atual: {current}. Códigos: {', '.join(codes)}"
                ),
            }
        )
        return True

    def favorite_numbers(self) -> list[int]:
        """Chunk numbers starred in this session. Empty when the pipeline has none."""
        try:
            getter = getattr(self.pipeline, "favorite_numbers", None)
            if callable(getter):
                return [int(n) for n in getter()]
            rows = self.pipeline.get_favorites()
        except Exception:
            return []
        nums: list[int] = []
        for row in rows or []:
            try:
                nums.append(int(row[0]))
            except (TypeError, ValueError, IndexError):
                continue
        return nums

    def session_pairs(self) -> list[dict]:
        """Phrases already stored for this session, then any live line not saved yet."""
        ordered: dict[str, dict] = {}
        for entry in self._transcript_rows():
            pair = self._pair_from_entry(entry)
            if pair:
                ordered[pair["n"]] = pair
        for ev in self.pairs_snapshot():
            key = str(ev.get("n") or "")
            if not key or key in ordered:
                continue
            ordered[key] = {
                "type": "pair",
                "panel": ev.get("panel") or "main",
                "n": key,
                "heard": str(ev.get("heard") or ""),
                "translated": str(ev.get("translated") or ""),
            }
        rows = list(ordered.values())
        with self._state_lock:
            hidden = set(self._hidden)
        if not hidden:
            return rows
        return [row for row in rows if str(row.get("n") or "") not in hidden]

    def archive_words(self) -> list[str]:
        """Heard words from every saved session, most frequent first.

        The open session on the page still ranks above this list.
        Translations stay out. Any database problem yields an empty list.
        """
        try:
            from . import db
            from .enew_predict import lexicon_from_heard

            return lexicon_from_heard(db.load_all_heard_texts())
        except Exception:
            return []

    def _transcript_rows(self) -> list:
        try:
            getter = getattr(self.pipeline, "get_full_transcript", None)
            if callable(getter):
                rows = getter()
                if rows is not None:
                    return list(rows)
        except Exception:
            pass
        history = getattr(self.pipeline, "history", None)
        if not history:
            return []
        lock = getattr(self.pipeline, "history_lock", None)
        try:
            if lock is not None:
                with lock:
                    return list(history)
            return list(history)
        except Exception:
            return []

    def _pair_from_entry(self, entry) -> dict | None:
        if not entry:
            return None
        try:
            num = int(entry[0])
        except (TypeError, ValueError, IndexError):
            return None
        if num < 1:
            return None
        heard = entry[1] if len(entry) > 1 else ""
        translated = entry[2] if len(entry) > 2 else ""
        if not str(heard or "").strip() and not str(translated or "").strip():
            return None
        timing = entry[4] if len(entry) > 4 else {}
        panel = "main"
        try:
            from . import db

            if db.is_livecaptions_timing(timing):
                panel = "lc"
        except Exception:
            panel = "main"
        return {
            "type": "pair",
            "panel": panel,
            "n": str(num),
            "heard": str(heard or ""),
            "translated": str(translated or ""),
        }

    def _open_list_command(self, text: str) -> bool:
        """``l`` and ``fav`` list this session on the page, not in the terminal."""
        probe = text.strip()
        if len(probe) >= 2 and probe[0] == "[" and probe[-1] == "]":
            probe = probe[1:-1].strip()
        low = probe.lower()
        if low not in ("l", "fav"):
            return False
        with self._state_lock:
            self._hidden.clear()
        nums = self.favorite_numbers()
        pairs = self.session_pairs()
        mode = "fav" if low == "fav" else "all"
        self.push(
            {
                "type": "history",
                "mode": mode,
                "pairs": pairs,
                "favorites": nums,
            }
        )
        if mode == "fav" and not nums:
            self.push(
                {"type": "notice", "text": "Nenhuma frase favorita nesta sessão."}
            )
        elif mode == "all" and not pairs:
            self.push(
                {"type": "notice", "text": "Nenhuma frase nesta sessão ainda."}
            )
        elif mode == "all":
            self.push(
                {
                    "type": "notice",
                    "text": f"Histórico — {len(pairs)} frase(s) nesta sessão.",
                }
            )
        return True

    def _open_clear_command(self, text: str) -> bool:
        """``cls`` / ``cls1`` / ``cls2`` hide lines. The session rows stay stored."""
        probe = text.strip()
        if len(probe) >= 2 and probe[0] == "[" and probe[-1] == "]":
            probe = probe[1:-1].strip()
        low = probe.lower()
        if low not in ("cls", "cls1", "cls2"):
            return False
        pairs = self.session_pairs()
        if low == "cls1":
            chosen = [row for row in pairs if str(row.get("panel") or "") == "lc"]
            notice = "Live Captions limpas."
        elif low == "cls2":
            chosen = [row for row in pairs if str(row.get("panel") or "") != "lc"]
            notice = "Voz limpa."
        else:
            chosen = list(pairs)
            notice = "Tela limpa."
        nums = [str(row.get("n") or "") for row in chosen if str(row.get("n") or "")]
        with self._state_lock:
            self._hidden.update(nums)
            if nums:
                self._pairs = [
                    ev
                    for ev in self._pairs
                    if str(ev.get("n") or "") not in self._hidden
                ]
                self._pair_index = {
                    str(ev.get("n") or ""): i for i, ev in enumerate(self._pairs)
                }
        self.push({"type": "clear", "side": low, "nums": nums})
        self.push({"type": "notice", "text": notice})
        return True

    def _open_scroll_command(self, text: str) -> bool:
        """``gg`` / ``gt`` go to the top. ``GG`` / ``gf`` go to the bottom."""
        probe = text.strip()
        if len(probe) >= 2 and probe[0] == "[" and probe[-1] == "]":
            probe = probe[1:-1].strip()
        low = probe.lower()
        if probe == "GG" or low == "gf":
            edge = "bottom"
        elif low in ("gg", "gt"):
            edge = "top"
        else:
            return False
        self.push({"type": "scroll", "edge": edge})
        return True

    def toggle_favorite(self, n) -> None:
        """Star or unstar one chunk. The browser never reads the terminal."""
        try:
            num = int(n)
        except (TypeError, ValueError):
            self.push({"type": "notice", "text": "Escolha a frase pelo número."})
            return
        if num < 1:
            self.push({"type": "notice", "text": "Escolha a frase pelo número."})
            return

        def _run() -> None:
            with self._cmd_lock:
                try:
                    heard = self.pipeline.get_heard_by_chunk(num)
                except Exception as exc:
                    self.push({"type": "notice", "text": f"Favorita: {exc}"})
                    return
                if not heard:
                    self.push(
                        {
                            "type": "notice",
                            "text": f"Frase {num} não está no histórico.",
                        }
                    )
                    return
                starred = num in set(self.favorite_numbers())
                try:
                    if starred:
                        ok = bool(self.pipeline.remove_favorite(num))
                    else:
                        ok = bool(self.pipeline.add_favorite(num))
                except Exception as exc:
                    self.push({"type": "notice", "text": f"Favorita: {exc}"})
                    return
                if ok and starred:
                    self.push(
                        {"type": "notice", "text": f"Frase {num} saiu dos favoritos."}
                    )
                elif ok:
                    self.push({"type": "notice", "text": f"Frase {num} marcada."})
                self.push({"type": "favorites", "nums": self.favorite_numbers()})

        threading.Thread(target=_run, name="web-cmd", daemon=True).start()

    def _last_chunk(self) -> tuple[int | None, str]:
        history = getattr(self.pipeline, "history", None)
        if not history:
            return None, ""
        lock = getattr(self.pipeline, "history_lock", None)
        try:
            if lock is not None:
                with lock:
                    row = history[-1]
            else:
                row = history[-1]
        except Exception:
            return None, ""
        try:
            return int(row[0]), str(row[1] or "")
        except Exception:
            return None, ""

    def submit_edit(self, n, text: str) -> None:
        """Rewrite one existing chunk (same as TUI ``eN``). Coach must not call this."""
        raw = (text or "").strip()
        if not raw:
            self.push({"type": "notice", "text": "Correção cancelada."})
            return
        if len(raw) > _MAX_EDIT:
            raw = raw[:_MAX_EDIT]
        try:
            num = int(n)
        except (TypeError, ValueError):
            self.push({"type": "notice", "text": "Escolha a frase pelo número."})
            return
        if num < 1:
            self.push({"type": "notice", "text": "Escolha a frase pelo número."})
            return

        def _run() -> None:
            with self._cmd_lock:
                try:
                    heard = self.pipeline.get_heard_by_chunk(num)
                except Exception as exc:
                    self.push({"type": "notice", "text": f"Correção: {exc}"})
                    return
                if not heard:
                    self.push(
                        {
                            "type": "notice",
                            "text": f"Frase {num} não está no histórico.",
                        }
                    )
                    return
                if raw == heard:
                    self.push({"type": "notice", "text": "Nada mudou."})
                    return
                self.push({"type": "notice", "text": f"Corrigindo frase {num}…"})
                try:
                    self.pipeline.edit_chunk(num, raw)
                except Exception as exc:
                    self.push({"type": "notice", "text": f"Correção: {exc}"})
                    return
                try:
                    after = self.pipeline.get_heard_by_chunk(num)
                except Exception:
                    after = raw
                if after == raw:
                    self.push({"type": "notice", "text": f"Frase {num} atualizada."})
            self.push({"type": "status", **self.status_body()})

        threading.Thread(target=_run, name="web-cmd", daemon=True).start()

    def add_client(self, ws, role: str) -> None:
        with self._clients_lock:
            self._clients.append((ws, role))

    def remove_client(self, ws) -> None:
        with self._clients_lock:
            self._clients = [c for c in self._clients if c[0] is not ws]

    def clients_for(self, event: dict) -> list:
        kind = str(event.get("type") or "")
        with self._clients_lock:
            rows = list(self._clients)
        out = []
        for ws, role in rows:
            if role == "coach" and kind not in (
                "coach",
                "coach_error",
                "coach_tradeoffs",
                "status",
            ):
                continue
            out.append(ws)
        return out


def _page_file_fp() -> str | None:
    """Content hash of the visual template. mtime is unreliable on WSL mounts."""
    import hashlib
    from pathlib import Path

    import livelingo.web_page as page

    path = Path(page.__file__).resolve()
    try:
        return hashlib.md5(path.read_bytes()).hexdigest()
    except OSError:
        return None


def reload_visuals() -> bool:
    """Reload ``web_page`` when its source changed. The live hub stays up."""
    global _page_fp
    import importlib

    import livelingo.web_page as page

    fp = _page_file_fp()
    if fp is None or fp == _page_fp:
        return False
    with _page_lock:
        fp = _page_file_fp()
        if fp is None or fp == _page_fp:
            return False
        importlib.reload(page)
        _page_fp = _page_file_fp() or fp
        return True


def meeting_html(token: str) -> str:
    reload_visuals()
    import livelingo.web_page as page

    return page.meeting_html(token)


def coach_html(token: str) -> str:
    reload_visuals()
    import livelingo.web_page as page

    return page.coach_html(token)


_page_lock = threading.Lock()
_page_fp: str | None = _page_file_fp()


def build_app(hub: WebHub):
    from aiohttp import WSMsgType, web

    token = hub.token

    def _guard(request) -> Optional[web.Response]:
        if request.match_info.get("token") != token:
            return web.Response(status=404, text="Não encontrado")
        return None

    async def meeting(request):
        bad = _guard(request)
        if bad:
            return bad
        return web.Response(
            text=meeting_html(token),
            content_type="text/html",
            headers={"Cache-Control": "no-store"},
        )

    async def coach(request):
        bad = _guard(request)
        if bad:
            return bad
        return web.Response(
            text=coach_html(token),
            content_type="text/html",
            headers={"Cache-Control": "no-store"},
        )

    async def _socket(request, role: str):
        bad = _guard(request)
        if bad:
            return bad
        port = request.url.port or hub.port
        if not origin_ok(request.headers.get("Origin"), port):
            return web.Response(status=403, text="Origem recusada")
        ws = web.WebSocketResponse(heartbeat=20)
        await ws.prepare(request)
        # Send the saved transcript before this socket joins the live pump.
        # A phrase that arrives during the send stays queued and is appended
        # after the older lines.
        if role == "coach":
            prior = hub.coach_snapshot()
        else:
            prior = hub.pairs_snapshot()
        try:
            await ws.send_json({"type": "status", **hub.status_body()})
            if role == "coach":
                if prior:
                    await ws.send_json(prior)
            else:
                await ws.send_json(
                    {
                        "type": "history",
                        "pairs": hub.session_pairs(),
                        "favorites": hub.favorite_numbers(),
                        "words": hub.archive_words(),
                    }
                )
            hub.add_client(ws, role)
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                if role == "coach":
                    continue
                try:
                    data = json.loads(msg.data)
                except Exception:
                    continue
                if isinstance(data, dict):
                    if "edit" in data:
                        hub.submit_edit(data.get("edit"), str(data.get("text") or ""))
                    elif "fav" in data:
                        hub.toggle_favorite(data.get("fav"))
                    else:
                        hub.submit(str(data.get("cmd") or ""))
        finally:
            hub.remove_client(ws)
        return ws

    async def ws_meeting(request):
        return await _socket(request, "meeting")

    async def ws_coach(request):
        return await _socket(request, "coach")

    app = web.Application()
    app.router.add_get("/s/{token}/", meeting)
    app.router.add_get("/s/{token}/coach", coach)
    app.router.add_get("/s/{token}/ws", ws_meeting)
    app.router.add_get("/s/{token}/ws/coach", ws_coach)
    return app


async def _pump(hub: WebHub, stop: asyncio.Event) -> None:
    while not stop.is_set():
        item = await asyncio.to_thread(_take, hub)
        if item is None:
            status = {"type": "status", **hub.status_body()}
            targets = hub.clients_for(status)
            for ws in targets:
                try:
                    await ws.send_json(status)
                except Exception:
                    hub.remove_client(ws)
            continue
        if item.get("type") == "__bye__":
            break
        for ws in hub.clients_for(item):
            try:
                await ws.send_json(item)
            except Exception:
                hub.remove_client(ws)


def _take(hub: WebHub):
    try:
        return hub._q.get(timeout=0.4)
    except queue.Empty:
        return None


async def _watch_pipeline(hub: WebHub, stop: asyncio.Event) -> None:
    ev = getattr(hub.pipeline, "stop_event", None)
    while not stop.is_set():
        if ev is not None and ev.is_set():
            stop.set()
            hub.push({"type": "__bye__"})
            return
        await asyncio.sleep(0.2)


async def _release_server(runner: Any, *tasks: asyncio.Task | None) -> None:
    """Close the site after Ctrl+C.

    On Python 3.11+ the first SIGINT only cancels the main task. ``cancelling()``
    stays above zero until ``uncancel()``, and aiohttp then re-raises
    ``CancelledError`` from ``cleanup()``. That is what ``asyncio.run`` turns
    into the ``KeyboardInterrupt`` traceback.
    """
    current = asyncio.current_task()
    uncancel = getattr(current, "uncancel", None)
    if callable(uncancel):
        for _ in range(8):
            try:
                if uncancel() == 0:
                    break
            except Exception:
                break
    for task in tasks:
        if task is not None:
            task.cancel()
    for task in tasks:
        if task is None:
            continue
        try:
            await task
        except (asyncio.CancelledError, Exception):
            pass
    cleanup = getattr(runner, "cleanup", None)
    if not callable(cleanup):
        return
    try:
        await cleanup()
    except (asyncio.CancelledError, Exception):
        pass


def _configured_port(port: int | None) -> int:
    if port is not None:
        return int(port)
    try:
        import config as cfg

        return int(getattr(cfg, "WEB_UI_PORT", 8770) or 8770)
    except Exception:
        return 8770


def _state_path() -> Path:
    return Path(__file__).resolve().parent.parent / ".cache" / "web_ui.json"


def _read_state() -> dict | None:
    try:
        data = json.loads(_state_path().read_text(encoding="utf-8"))
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def remember_page(url: str, port: int) -> None:
    """Remember this process's page so a second launch can reopen it."""
    path = _state_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {"url": url, "port": int(port), "pid": os.getpid()},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
    except Exception:
        return


def forget_page() -> None:
    """Drop the remembered page when this process is the one that wrote it."""
    path = _state_path()
    data = _read_state()
    if not data or int(data.get("pid") or 0) != os.getpid():
        return
    try:
        path.unlink()
    except OSError:
        return


def port_is_open(port: int, host: str = "127.0.0.1") -> bool:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.4)
            return sock.connect_ex((host, int(port))) == 0
    except OSError:
        return False


def page_responds(url: str) -> bool:
    """True when the saved loopback page still answers."""
    if not (
        url.startswith("http://127.0.0.1:") or url.startswith("http://localhost:")
    ):
        return False
    import urllib.request

    try:
        with urllib.request.urlopen(url, timeout=0.6) as resp:
            return 200 <= int(resp.status) < 400
    except Exception:
        return False


def remembered_page(port: int) -> str | None:
    data = _read_state()
    if not data or int(data.get("port") or 0) != int(port):
        return None
    url = str(data.get("url") or "")
    if not (
        url.startswith("http://127.0.0.1:") or url.startswith("http://localhost:")
    ):
        return None
    return url


def _address_in_use(exc: BaseException) -> bool:
    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        number = getattr(cur, "errno", None)
        win_number = getattr(cur, "winerror", None)
        if number in (errno.EADDRINUSE, 10048) or win_number == 10048:
            return True
        cur = cur.__cause__ or cur.__context__
    return False


def reuse_running_page(port: int | None = None) -> bool:
    """A second ``--web`` should reopen the page that already holds the port."""
    chosen = _configured_port(port)
    if not port_is_open(chosen):
        data = _read_state()
        if data and int(data.get("port") or 0) == chosen:
            try:
                _state_path().unlink()
            except OSError:
                pass
        return False
    url = remembered_page(chosen)
    if url and page_responds(url):
        ui.info(
            "A página web já está aberta. Abri de novo no navegador. "
            "Feche o LiveLingo antigo para subir uma versão nova."
        )
        try:
            webbrowser.open(url)
        except Exception:
            pass
        return True
    ui.warn(
        f"A porta {chosen} já está em uso. "
        "Feche o outro LiveLingo e rode de novo. "
        "Para outra porta, defina WEB_UI_PORT no .env."
    )
    return True


def serve_web_ui(
    pipeline,
    dispatch: Callable,
    synonym_lookup,
    *,
    port: int | None = None,
    open_browser: bool = True,
) -> str:
    """
    Block until the pipeline stops or the operator presses Ctrl+C.
    Returns the page URL (the loopback token the operator needs to open it).
    """
    from aiohttp import web

    if port is None:
        try:
            import config as cfg

            port = int(getattr(cfg, "WEB_UI_PORT", 8770) or 8770)
        except Exception:
            port = 8770
    global CURRENT
    host = loopback_host("127.0.0.1")
    token = new_token()
    hub = WebHub(
        pipeline,
        dispatch,
        synonym_lookup,
        token=token,
        port=int(port),
    )
    url = f"http://{host}:{int(port)}/s/{token}/"
    app = build_app(hub)
    prev_swap = getattr(pipeline, "_on_language_swapped", None)

    def _after_swap(*args):
        if callable(prev_swap):
            try:
                prev_swap(*args)
            except Exception:
                pass
        hub.push({"type": "status", **hub.status_body()})

    try:
        pipeline.set_language_swap_callback(_after_swap)
    except Exception:
        pass

    async def _main() -> bool:
        # handle_signals stays off so aiohttp does not replace the SIGINT
        # handler. shutdown_timeout stays short so an open tab cannot hold
        # the process for the library default of 60s.
        runner = web.AppRunner(app, handle_signals=False, shutdown_timeout=1.0)
        pump: asyncio.Task | None = None
        watch: asyncio.Task | None = None
        interrupted = False
        try:
            await runner.setup()
            site = web.TCPSite(runner, host, int(port))
            await site.start()
            # Confirm we did not bind a wildcard. Missing sockets is a refuse,
            # not a skip: a public bind must not stay up.
            sockets = getattr(getattr(site, "_server", None), "sockets", None)
            if not sockets:
                raise RuntimeError("recusou bind sem socket local")
            for sock in sockets:
                bound = sock.getsockname()
                if bound[0] not in ("127.0.0.1", "::1"):
                    raise RuntimeError(f"recusou bind em {bound[0]}")
            ui.set_log_sink(hub.on_ui)
            ui.set_pipeline_stage_sink(hub.on_pipeline_stage)
            ui.set_caption_sink(hub.on_caption_pair)
            remember_page(url, int(port))
            print(f"LiveLingo web  {url}")
            print(f"Coach          {url}coach")
            if open_browser:
                try:
                    webbrowser.open(url)
                except Exception:
                    pass
            stop = asyncio.Event()
            pump = asyncio.create_task(_pump(hub, stop))
            watch = asyncio.create_task(_watch_pipeline(hub, stop))
            await stop.wait()
        except asyncio.CancelledError:
            interrupted = True
        except OSError as exc:
            if not _address_in_use(exc):
                raise
            ui.warn(
                f"A porta {int(port)} já está em uso. "
                "Feche o outro LiveLingo e rode de novo. "
                "Para outra porta, defina WEB_UI_PORT no .env."
            )
        finally:
            await _release_server(runner, pump, watch)
        return interrupted

    CURRENT = hub
    interrupted = False
    try:
        try:
            interrupted = bool(asyncio.run(_main()))
        except KeyboardInterrupt:
            # Second Ctrl+C while the loop is still up, or 3.14 re-raising
            # a cancel we did not swallow.
            interrupted = True
    finally:
        forget_page()
        CURRENT = None
        ui.set_log_sink(None)
        ui.set_pipeline_stage_sink(None)
        ui.set_caption_sink(None)
        try:
            pipeline.set_language_swap_callback(prev_swap)
        except Exception:
            pass
    if interrupted:
        print()
        ui.info("Ctrl+C — encerrando.")
    return url
