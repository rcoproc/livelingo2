"""Local web UI: loopback, token, coach is read-only, queue does not grow forever."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import threading
import time
from types import SimpleNamespace

from aiohttp.test_utils import TestClient, TestServer

from livelingo.web_ui import (
    WebHub,
    build_app,
    loopback_host,
    origin_ok,
    strip_rich,
)


def _pipe():
    return SimpleNamespace(
        is_sound_enabled=lambda: False,
        is_mic_muted=lambda: False,
        stop_event=None,
    )


def test_loopback_host_rejects_lan():
    assert loopback_host("0.0.0.0") == "127.0.0.1"
    assert loopback_host("192.168.1.20") == "127.0.0.1"
    assert loopback_host("localhost") == "127.0.0.1"


def test_origin_must_be_this_loopback_port():
    assert origin_ok("http://127.0.0.1:8770", 8770)
    assert origin_ok("http://evil.example", 8770) is False
    assert origin_ok("http://127.0.0.1:9999", 8770) is False
    assert origin_ok("", 8770) is False


def test_pair_lines_become_one_event():
    calls = []
    hub = WebHub(_pipe(), lambda *a, **k: calls.append(a), None, token="t", port=8770)
    # ui._rich_escape turns [Chunk N] / [LIVE] into \[Chunk N] / \[LIVE].
    hub.on_ui(
        "rich",
        "[bold yellow]\\[Chunk 4] [/][white]BR: [/][green]bom dia[/]",
        "main",
    )
    hub.on_ui("raw", "", "main")
    hub.on_ui(
        "rich",
        "[white]    [/][bold blue]EN [/][bold cyan]\\[LIVE]: [/]"
        "[bold white on #1e2a3a]good morning[/]",
        "main",
    )
    event = hub._q.get_nowait()
    assert event["type"] == "pair"
    assert event["heard"] == "bom dia"
    assert event["translated"] == "good morning"
    assert event["n"] == "4"
    assert calls == []
    hub.on_ui(
        "rich",
        "[bold magenta]\\[LC 2] [/][white]Caption: [/][green]hello[/]",
        "lc",
    )
    hub.on_ui(
        "rich",
        "[white]       [/][bold cyan]Translated \\[CACHE]: [/]"
        "[bold white on #1e2a3a]olá[/]",
        "lc",
    )
    lc = hub._q.get_nowait()
    assert lc["panel"] == "lc"
    assert lc["n"] == "2"
    assert lc["heard"] == "hello"
    assert lc["translated"] == "olá"


def test_strip_rich_leaves_words():
    assert strip_rich("[bold green]olá[/]") == "olá"
    assert strip_rich("[bold yellow]\\[Chunk 4] [/]") == "[Chunk 4]"


def test_queue_drops_oldest():
    hub = WebHub(_pipe(), lambda *a, **k: None, None, token="t", port=1)
    for i in range(500):
        hub.push({"type": "notice", "text": str(i)})
    assert hub._q.qsize() <= 400


def test_page_hides_secrets_and_coach_ignores_commands():
    dispatched = []

    def _dispatch(*args, **kwargs):
        dispatched.append(args)

    hub = WebHub(_pipe(), _dispatch, None, token="sekret", port=8770)
    app = build_app(hub)

    async def go():
        client = TestClient(TestServer(app))
        await client.start_server()
        try:
            missing = await client.get("/s/nope/")
            assert missing.status == 404
            page = await client.get("/s/sekret/")
            assert page.status == 200
            body = await page.text()
            assert "API_KEY" not in body
            assert "GROQ" not in body
            assert "Ouvido" in body
            assert 'class="mark">Livelingo 3</div>' in body
            assert 'id="theme-light"' in body
            assert 'id="theme-dark"' in body
            assert "livelingo-theme" in body
            assert "livelingo-type" in body
            assert 'class="status-line"' in body
            assert "--step-mic: #0c6b66" in body
            assert "--step-stt: #243887" in body
            assert "--step-tr: #a33b16" in body
            assert "--step-tts: #8d2458" in body
            assert "--step-play: #176838" in body
            assert "--step-mic: #7ddecf" in body
            assert 'li[data-step="translate"]' in body
            assert "font-weight: 700" in body
            assert 'id="pipe"' in body
            assert body.find('id="notice"') < body.find('id="pipe"') < body.find('id="type-sm"')
            assert "Transcrevendo" in body
            assert "Traduzindo" in body
            assert "cerca de " in body
            assert 'id="type-sm"' in body
            assert 'id="type-md"' in body
            assert 'id="type-lg"' in body
            assert 'aria-label="Fonte menor"' in body
            assert 'aria-label="Fonte atual"' in body
            assert 'aria-label="Fonte maior"' in body
            assert 'html[data-type="lg"] .col.en .line' in body
            assert 'data-theme="dark"' in body
            assert 'id="swap-lang"' in body
            assert 'data-cmd="g"' in body
            assert 'id="listen"' in body
            assert 'data-cmd="go"' in body
            assert 'id="listen-label"' in body
            assert ">Escuta</span>" in body
            assert ">espaço</kbd>" in body
            assert "function listenBySpace(" in body
            assert 'target.id === "cmd"' in body
            assert 'target.id === "fav-search"' in body
            assert 'send("go")' in body
            assert "function followListen(" in body
            assert 'msg.panel === "lc" ? "lc" : "voz"' in body
            assert 'el.classList.toggle("lc", caption)' in body
            assert ".line.lc {" in body
            assert ".line.lc::before" in body
            assert "function tailScrollTop(" in body
            assert 'if (cmd === "go") followListen();' in body
            assert 'followListen();\n  send("go");' in body
            assert "listen-pulse" in body
            assert 'data-act="edit"' in body
            assert 'id="edit-ref"' in body
            assert 'id="reload"' in body
            assert "Atualizar" in body
            assert 'msg.type === "edit"' in body
            assert 'msg.type === "history"' in body
            assert 'msg.type === "clear"' in body
            assert 'msg.type === "scroll"' in body
            assert 'msg.type === "view"' in body
            assert 'msg.type === "favorites"' in body
            assert 'data-cmd="l"' in body
            assert 'data-cmd="fav"' in body
            assert "function stickToTail(" in body
            assert "followTail = true;\n      rememberCommand(text);\n      send(text);" in body
            assert "livelingo-cmd-history" in body
            assert "function clearCmdLine(" in body
            assert 'ev.key === "u" || ev.key === "U"' in body
            assert 'ev.key === "ArrowUp"' in body
            assert "comando · ↑ histórico · Ctrl+U apaga" in body
            assert "↑ ↓ histórico · Ctrl+U apaga" in body
            assert 'msg.type === "ask"' in body
            assert "function openTargetAsk(" in body
            assert "Idioma destino inalterado." in body
            assert "destino atual" in body
            assert "ignora SOURCE/TARGET" not in body
            assert "overflow-anchor: none" in body
            assert "function alignMate(" in body
            call = body.find("markSelected(line.dataset.n);\n    alignMate(line);")
            assert call > body.find('closest(".star")')
            assert 'cmd === "fav" && b.id === "fav-btn" && viewMode === "fav"' in body
            assert 'send("l")' in body
            assert 'dataset.act = "fav"' in body
            assert "Histórico" in body
            assert 'id="hist-count"' in body
            mic_at = body.find('id="mic"')
            hist_at = body.find('id="hist-count"')
            assert mic_at != -1 and hist_at > mic_at
            assert "Favoritas" in body
            assert 'id="fav-search"' in body
            assert "Nenhuma favorita com esse texto." in body
            assert "Buscar nos dois lados" in body
            assert 'data-fill="e "' not in body
            help_at = body.find('id="cmd-help"')
            quit_at = body.find('data-cmd="q"')
            assert help_at != -1 and quit_at > help_at
            assert ">Comandos</button>" in body
            assert 'data-act="commands"' in body
            assert 'id="suggest"' in body
            assert "enewSuggestions" in body
            assert 'id="cue"' in body
            assert '"title": "Sentence"' in body
            assert '"title": "Audio"' in body
            assert '"title": "Idiom"' in body
            assert '"title": "Session"' in body
            coach = await client.get("/s/sekret/coach")
            coach_body = await coach.text()
            assert "<button" not in coach_body
            assert 'id="fav-search"' not in coach_body
            assert 'class="mark">Livelingo 3</div>' in coach_body
            assert 'id="theme-light"' in coach_body
            assert 'id="theme-dark"' in coach_body
            assert 'id="type-sm"' not in coach_body
            assert 'id="pipe"' not in coach_body
            port = client.port
            origin = f"http://127.0.0.1:{port}"
            async with client.ws_connect(
                "/s/sekret/ws/coach",
                headers={"Origin": origin},
            ) as ws:
                await ws.send_str(json.dumps({"cmd": "q"}))
                await asyncio.sleep(0.05)
            assert dispatched == []
            from aiohttp import ClientResponseError, WSServerHandshakeError

            refused = False
            try:
                bad = await client.ws_connect(
                    "/s/sekret/ws",
                    headers={"Origin": "http://evil.example"},
                )
                refused = bool(getattr(bad, "closed", False) or bad.close_code)
            except (WSServerHandshakeError, ClientResponseError):
                refused = True
            assert refused
        finally:
            await client.close()

    asyncio.run(go())


def test_pipeline_stage_is_meeting_only():
    hub = WebHub(_pipe(), lambda *a, **k: None, None, token="t", port=1)
    hub.on_pipeline_stage("stt", {"chunk": 4})
    event = hub._q.get_nowait()
    assert event["type"] == "stage"
    assert event["stage"] == "stt"
    assert event["chunk"] == 4
    hub.on_pipeline_stage("trad", {})
    assert hub._q.get_nowait()["stage"] == "translate"
    coach = object()
    meeting = object()
    hub.add_client(coach, "coach")
    hub.add_client(meeting, "meeting")
    targets = hub.clients_for({"type": "stage", "stage": "stt"})
    assert targets == [meeting]


def test_meeting_socket_runs_dispatch(monkeypatch):
    monkeypatch.setattr(WebHub, "archive_words", lambda self: [])
    dispatched = []

    def _dispatch(*args, **kwargs):
        dispatched.append(args[2])

    hub = WebHub(_pipe(), _dispatch, None, token="sekret", port=8770)
    app = build_app(hub)

    async def go():
        client = TestClient(TestServer(app))
        await client.start_server()
        try:
            origin = f"http://127.0.0.1:{client.port}"
            async with client.ws_connect(
                "/s/sekret/ws",
                headers={"Origin": origin},
            ) as ws:
                await ws.receive()  # status
                await ws.send_str(json.dumps({"cmd": "s"}))
                for _ in range(20):
                    if dispatched:
                        break
                    await asyncio.sleep(0.05)
            assert dispatched == ["s"]
        finally:
            await client.close()

    asyncio.run(go())


def test_status_listen_follows_ptt_arm():
    idle = WebHub(_pipe(), lambda *a, **k: None, None, token="t", port=1)
    assert idle.status_body()["listen"] is False
    pipe = _pipe()
    pipe.is_listen_ptt_enabled = lambda: True
    pipe.is_ptt_armed = lambda: True
    armed = WebHub(pipe, lambda *a, **k: None, None, token="t", port=1)
    body = armed.status_body()
    assert body["listen"] is True
    assert body["speaking"] is False
    assert body["swap_pending"] is False
    pipe._pending_language_swap = True
    assert armed.status_body()["swap_pending"] is True


def test_bare_t_asks_on_the_page_and_skips_dispatch():
    dispatched = []
    pipe = _pipe()
    pipe.cfg = SimpleNamespace(TARGET_LANG="es")
    hub = WebHub(pipe, lambda *a, **k: dispatched.append(a), None, token="t", port=1)
    hub.submit("t")
    hub.submit("[T]")
    hub.submit("t ES")
    for _ in range(20):
        if dispatched:
            break
        time.sleep(0.05)
    assert len(dispatched) == 1
    assert dispatched[0][2] == "t ES"
    asks = []
    while not hub._q.empty():
        item = hub._q.get_nowait()
        if item.get("type") == "ask":
            asks.append(item)
    assert len(asks) == 2
    assert asks[0]["kind"] == "target"
    assert asks[0]["current"] == "ES"
    assert "ES" in asks[0]["codes"]
    assert asks[0]["text"].startswith("Idioma destino atual: ES")
    coach = object()
    meet = object()
    hub.add_client(coach, "coach")
    hub.add_client(meet, "meeting")
    assert hub.clients_for({"type": "ask"}) == [meet]
    hub.on_ui("info", "   Próximas traduções: fale PT → ouvem ES.", "main")
    hub.on_ui("info", "   fila comum", "main")
    hub.on_ui("info", "   TARGET já era ES — sem mudança.", "main")
    hub.on_ui(
        "info",
        "   Live Captions: OFF. A janela saiu da tela ([lc on] traz de volta).",
        "main",
    )
    notes = []
    while not hub._q.empty():
        item = hub._q.get_nowait()
        if item.get("type") == "notice":
            notes.append(item.get("text"))
    assert notes == [
        "Próximas traduções: fale PT → ouvem ES.",
        "TARGET já era ES — sem mudança.",
        "Live Captions: OFF. A janela saiu da tela ([lc on] traz de volta).",
    ]


def test_submit_edit_rewrites_that_chunk():
    edited = []
    pipe = _pipe()
    heard = {4: "bom dia"}
    pipe.get_heard_by_chunk = lambda n: heard.get(n)

    def _edit(n, text):
        edited.append((n, text))
        heard[n] = text

    pipe.edit_chunk = _edit
    hub = WebHub(pipe, lambda *a, **k: None, None, token="t", port=1)
    hub.submit_edit(4, "boa tarde")
    hub.submit_edit(9, "sumiu")
    time.sleep(0.35)
    assert edited == [(4, "boa tarde")]
    notes = []
    while not hub._q.empty():
        notes.append(hub._q.get_nowait().get("text"))
    assert any("não está no histórico" in (t or "") for t in notes)
    assert any("atualizada" in (t or "") for t in notes)


def test_pairs_are_kept_and_replayed(monkeypatch):
    monkeypatch.setattr(WebHub, "archive_words", lambda self: [])
    hub = WebHub(_pipe(), lambda *a, **k: None, None, token="t", port=1)
    hub.push(
        {
            "type": "pair",
            "n": "4",
            "panel": "main",
            "heard": "bom dia",
            "translated": "good morning",
        }
    )
    hub.push(
        {
            "type": "pair",
            "n": "4",
            "panel": "main",
            "heard": "bom dia",
            "translated": "good day",
        }
    )
    hub._max_pairs = 2
    hub.push(
        {
            "type": "pair",
            "n": "5",
            "panel": "main",
            "heard": "oi",
            "translated": "hi",
        }
    )
    hub.push(
        {
            "type": "pair",
            "n": "6",
            "panel": "lc",
            "heard": "hello",
            "translated": "olá",
        }
    )
    snap = hub.pairs_snapshot()
    assert [row["n"] for row in snap] == ["5", "6"]
    assert snap[0]["translated"] == "hi"

    hub.push(
        {
            "type": "coach",
            "spoken": "I would measure it.",
            "question": "How?",
            "tradeoffs": "",
        }
    )
    hub.push({"type": "coach_tradeoffs", "text": "cost versus speed"})
    coach = hub.coach_snapshot()
    assert coach["spoken"] == "I would measure it."
    assert coach["tradeoffs"] == "cost versus speed"

    app = build_app(hub)

    async def go():
        client = TestClient(TestServer(app))
        await client.start_server()
        try:
            origin = f"http://127.0.0.1:{client.port}"
            async with client.ws_connect(
                "/s/t/ws",
                headers={"Origin": origin},
            ) as ws:
                assert (await ws.receive_json())["type"] == "status"
                history = await ws.receive_json()
                assert history["type"] == "history"
                assert [row["n"] for row in history["pairs"]] == ["5", "6"]
            async with client.ws_connect(
                "/s/t/ws/coach",
                headers={"Origin": origin},
            ) as ws:
                assert (await ws.receive_json())["type"] == "status"
                card = await ws.receive_json()
                assert card["spoken"] == "I would measure it."
                assert card["tradeoffs"] == "cost versus speed"
        finally:
            await client.close()

    asyncio.run(go())


def test_meeting_socket_sends_words_from_every_session(tmp_db):
    from livelingo import db

    db.create_session("old", "antiga")
    db.insert_chunk("old", 1, "a casa grande", "the household remains", "")
    hub = WebHub(_pipe(), lambda *a, **k: None, None, token="t", port=1)
    hub.push(
        {
            "type": "coach",
            "spoken": "I would measure it.",
            "question": "How?",
            "tradeoffs": "",
        }
    )
    app = build_app(hub)

    async def go():
        client = TestClient(TestServer(app))
        await client.start_server()
        try:
            origin = f"http://127.0.0.1:{client.port}"
            async with client.ws_connect(
                "/s/t/ws",
                headers={"Origin": origin},
            ) as ws:
                assert (await ws.receive_json())["type"] == "status"
                history = await ws.receive_json()
                folded = [word.casefold() for word in history["words"]]
                assert "casa" in folded
                assert "household" not in folded
                assert "remains" not in folded
            async with client.ws_connect(
                "/s/t/ws/coach",
                headers={"Origin": origin},
            ) as ws:
                assert (await ws.receive_json())["type"] == "status"
                card = await ws.receive_json()
                assert "words" not in card
                assert card["spoken"] == "I would measure it."
        finally:
            await client.close()

    asyncio.run(go())


def test_e_number_opens_in_the_page():
    dispatched = []
    pipe = _pipe()
    pipe.get_heard_by_chunk = lambda n: "frase do chunk" if int(n) == 248 else None
    pipe.history = [(248, "frase do chunk", "chunk phrase", "")]
    pipe.history_lock = threading.Lock()
    hub = WebHub(pipe, lambda *a, **k: dispatched.append(a), None, token="t", port=1)

    hub.submit("e248")
    opened = hub._q.get_nowait()
    assert opened == {"type": "edit", "n": 248, "text": "frase do chunk"}
    assert dispatched == []

    hub.submit("[e248]")
    again = hub._q.get_nowait()
    assert again["n"] == 248
    assert dispatched == []

    hub.submit("e999")
    missing = hub._q.get_nowait()
    assert missing["type"] == "notice"
    assert "999" in missing["text"]
    assert dispatched == []

    hub.submit("e")
    last = hub._q.get_nowait()
    assert last == {"type": "edit", "n": 248, "text": "frase do chunk"}

    hub.submit("enew oi")
    for _ in range(30):
        if dispatched:
            break
        time.sleep(0.02)
    assert dispatched[0][2] == "enew oi"


def test_release_server_survives_cancel():
    from livelingo.web_ui import _release_server

    closed = {"ok": False}

    class Runner:
        async def cleanup(self):
            # aiohttp on 3.11+ re-raises when the task is still cancelling.
            task = asyncio.current_task()
            cancelling = getattr(task, "cancelling", None)
            if callable(cancelling) and cancelling():
                raise asyncio.CancelledError()
            closed["ok"] = True

    async def stuck():
        await asyncio.sleep(30)

    async def main():
        pump = asyncio.create_task(stuck())
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            pass
        finally:
            await _release_server(Runner(), pump)
        return "done"

    async def drive():
        task = asyncio.create_task(main())
        await asyncio.sleep(0.05)
        task.cancel()
        return await task

    assert asyncio.run(drive()) == "done"
    assert closed["ok"] is True


def test_serve_web_ui_swallows_keyboard_interrupt(monkeypatch, capsys):
    from livelingo import ui, web_ui

    def boom(coro, *args, **kwargs):
        coro.close()
        raise KeyboardInterrupt

    monkeypatch.setattr(web_ui.asyncio, "run", boom)
    pipe = SimpleNamespace(_on_language_swapped=None)
    pipe.set_language_swap_callback = lambda cb: setattr(pipe, "_cb", cb)
    previous = ui.get_log_sink()
    try:
        url = web_ui.serve_web_ui(
            pipe, lambda *a, **k: None, None, port=9, open_browser=False
        )
    finally:
        ui.set_log_sink(previous)
    assert url.startswith("http://127.0.0.1:9/s/")
    assert web_ui.CURRENT is None
    captured = capsys.readouterr()
    assert "Traceback" not in captured.err
    assert "encerrando" in captured.out


def test_serve_returns_when_pipeline_already_stopped(capsys):
    from livelingo import ui
    from livelingo.web_ui import serve_web_ui

    pipe = SimpleNamespace(
        stop_event=threading.Event(),
        _on_language_swapped=None,
        is_sound_enabled=lambda: False,
        is_mic_muted=lambda: False,
    )
    pipe.stop_event.set()
    pipe.set_language_swap_callback = lambda cb: setattr(pipe, "_cb", cb)
    previous = ui.get_log_sink()
    holder: dict = {}

    def run():
        try:
            holder["url"] = serve_web_ui(
                pipe, lambda *a, **k: None, None, port=0, open_browser=False
            )
        except Exception as exc:
            holder["err"] = exc

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(8)
    ui.set_log_sink(previous)
    assert not worker.is_alive()
    assert "err" not in holder
    assert "/s/" in holder["url"]
    captured = capsys.readouterr()
    assert "Traceback" not in captured.err
    assert "encerrando" not in captured.out


def test_sigint_stops_the_server_without_a_traceback():
    import os
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    script = (
        "import os, signal, sys, threading, time\n"
        f"sys.path.insert(0, {str(root)!r})\n"
        "from types import SimpleNamespace\n"
        "from livelingo.web_ui import serve_web_ui\n"
        "pipe = SimpleNamespace(\n"
        "    stop_event=threading.Event(),\n"
        "    _on_language_swapped=None,\n"
        "    is_sound_enabled=lambda: False,\n"
        "    is_mic_muted=lambda: False,\n"
        ")\n"
        "pipe.set_language_swap_callback = lambda cb: None\n"
        "def kick():\n"
        "    time.sleep(0.8)\n"
        "    os.kill(os.getpid(), signal.SIGINT)\n"
        "threading.Thread(target=kick, daemon=True).start()\n"
        "serve_web_ui(pipe, lambda *a, **k: None, None, port=0, open_browser=False)\n"
        "print('CLEAN')\n"
    )
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(root),
        capture_output=True,
        text=True,
        timeout=15,
        env=env,
    )
    assert proc.returncode == 0, proc.stderr
    assert "Traceback" not in proc.stderr
    assert "Traceback" not in proc.stdout
    assert "CLEAN" in proc.stdout
    assert "encerrando" in proc.stdout


def test_l_and_fav_stay_on_the_page_and_star_toggles():
    import queue

    dispatched = []
    history = [(4, "bom dia", "good morning", ""), (5, "oi", "hi", "")]
    favs = []

    class Pipe:
        history_lock = threading.Lock()

        def get_heard_by_chunk(self, n):
            for row in history:
                if row[0] == int(n):
                    return row[1]
            return ""

        def favorite_numbers(self):
            return [item[0] for item in favs]

        def get_full_transcript(self):
            return list(history)

        def get_favorites(self):
            return list(favs)

        def add_favorite(self, n):
            for row in history:
                if row[0] == int(n):
                    favs.append((int(n), row[1], row[2]))
                    return True
            return False

        def remove_favorite(self, n):
            before = len(favs)
            favs[:] = [item for item in favs if item[0] != int(n)]
            return len(favs) != before

    hub = WebHub(Pipe(), lambda *a, **k: dispatched.append(a), None, token="t", port=1)
    hub.submit("l")
    hub.submit("[fav]")
    events = []
    while True:
        try:
            events.append(hub._q.get_nowait())
        except queue.Empty:
            break
    assert dispatched == []
    assert events[0]["type"] == "history" and events[0]["mode"] == "all"
    assert [row["heard"] for row in events[0]["pairs"]] == ["bom dia", "oi"]
    assert events[1]["text"].startswith("Histórico — 2")
    fav_list = next(ev for ev in events if ev.get("mode") == "fav")
    assert fav_list["type"] == "history"
    assert [row["n"] for row in fav_list["pairs"]] == ["4", "5"]
    assert any(ev.get("text") == "Nenhuma frase favorita nesta sessão." for ev in events)

    hub.toggle_favorite(4)
    hub.toggle_favorite(9)
    time.sleep(0.4)
    notes = []
    nums = None
    while not hub._q.empty():
        ev = hub._q.get_nowait()
        if ev.get("type") == "notice":
            notes.append(ev.get("text"))
        if ev.get("type") == "favorites":
            nums = ev.get("nums")
    assert any("marcada" in (t or "") for t in notes)
    assert any("não está no histórico" in (t or "") for t in notes)
    assert nums == [4]
    assert dispatched == []

    hub.toggle_favorite(4)
    time.sleep(0.4)
    nums = None
    while not hub._q.empty():
        ev = hub._q.get_nowait()
        if ev.get("type") == "favorites":
            nums = ev.get("nums")
    assert nums == []
    assert favs == []


def _drain(hub):
    import queue

    events = []
    while True:
        try:
            events.append(hub._q.get_nowait())
        except queue.Empty:
            break
    return events


def test_cls_hides_the_screen_until_history():
    """cls / cls1 / cls2 clear the page. l brings the session phrases back."""
    dispatched = []
    history = [
        (1, "legenda", "caption", "", {"source": "livecaptions"}),
        (2, "voz", "voice", "", {}),
    ]

    class Pipe:
        def get_full_transcript(self):
            return list(history)

        def favorite_numbers(self):
            return []

    hub = WebHub(Pipe(), lambda *a, **k: dispatched.append(a), None, token="t", port=1)

    hub.submit("cls")
    events = _drain(hub)
    assert dispatched == []
    assert events[0]["type"] == "clear"
    assert events[0]["side"] == "cls"
    assert events[0]["nums"] == ["1", "2"]
    assert events[1]["text"] == "Tela limpa."
    assert hub.session_pairs() == []

    hub.submit("l")
    listed = _drain(hub)
    assert listed[0]["type"] == "history"
    assert [row["n"] for row in listed[0]["pairs"]] == ["1", "2"]
    assert [row["n"] for row in hub.session_pairs()] == ["1", "2"]

    hub.submit("cls1")
    events = _drain(hub)
    assert events[0]["type"] == "clear" and events[0]["side"] == "cls1"
    assert events[0]["nums"] == ["1"]
    assert events[1]["text"] == "Live Captions limpas."
    assert [row["n"] for row in hub.session_pairs()] == ["2"]

    hub.submit("cls2")
    events = _drain(hub)
    assert events[0]["side"] == "cls2" and events[0]["nums"] == ["2"]
    assert events[1]["text"] == "Voz limpa."
    assert hub.session_pairs() == []

    hub.submit("l")
    _drain(hub)
    hub.submit("[cls]")
    events = _drain(hub)
    assert events[0]["type"] == "clear" and events[0]["nums"] == ["1", "2"]
    assert events[1]["text"] == "Tela limpa."
    assert hub.session_pairs() == []
    assert dispatched == []

    hub.push(
        {
            "type": "pair",
            "n": "1",
            "panel": "lc",
            "heard": "legenda nova",
            "translated": "new caption",
        }
    )
    shown = hub.session_pairs()
    assert [row["n"] for row in shown] == ["1"]
    assert shown[0]["heard"] == "legenda"

    hub.push(
        {
            "type": "pair",
            "n": "9",
            "panel": "main",
            "heard": "nova",
            "translated": "new",
        }
    )
    assert [row["n"] for row in hub.session_pairs()] == ["1", "9"]


def test_second_launch_explains_a_busy_port(monkeypatch, tmp_path, capsys):
    import socket

    from livelingo import web_ui

    monkeypatch.setattr(web_ui, "_state_path", lambda: tmp_path / "web_ui.json")
    held = socket.socket()
    held.bind(("127.0.0.1", 0))
    port = held.getsockname()[1]
    held.close()
    assert web_ui.reuse_running_page(port) is False

    held = socket.socket()
    held.bind(("127.0.0.1", port))
    held.listen(1)
    try:
        assert web_ui.reuse_running_page(port) is True
        assert "já está em uso" in capsys.readouterr().out
        url = f"http://127.0.0.1:{port}/s/tok/"
        web_ui.remember_page(url, port)
        opened = []
        monkeypatch.setattr(
            web_ui.webbrowser, "open", lambda target: opened.append(target) or True
        )
        monkeypatch.setattr(web_ui, "page_responds", lambda target: target == url)
        assert web_ui.reuse_running_page(port) is True
        assert opened == [url]
        assert "já está aberta" in capsys.readouterr().out
    finally:
        held.close()


def test_busy_port_does_not_print_a_traceback(capsys):
    import socket

    from livelingo.web_ui import serve_web_ui

    held = socket.socket()
    held.bind(("127.0.0.1", 0))
    held.listen(1)
    port = held.getsockname()[1]
    pipe = SimpleNamespace(_on_language_swapped=None)
    pipe.set_language_swap_callback = lambda cb: None
    try:
        serve_web_ui(pipe, lambda *a, **k: None, None, port=port, open_browser=False)
    finally:
        held.close()
    captured = capsys.readouterr()
    assert "Traceback" not in captured.err
    assert "Traceback" not in captured.out
    assert "já está em uso" in captured.out


def test_command_palette_lists_every_command_in_four_desks():
    from livelingo.command_help import iter_command_menu
    from livelingo.web_page import command_palette, meeting_html

    palette = command_palette("pt")
    assert [group["title"] for group in palette] == [
        "Sentence",
        "Audio",
        "Idiom",
        "Session",
    ]
    got = [item["id"] for group in palette for item in group["items"]]
    want = [row["id"] for row in iter_command_menu("pt") if row["kind"] == "cmd"]
    assert sorted(got) == sorted(want)
    by_id = {item["id"]: item for group in palette for item in group["items"]}
    assert by_id["gg"]["fill"] == "gg"
    assert by_id["eN"]["fill"] == "e"
    assert by_id["q"]["fill"] == "q"
    assert by_id["f6"]["fill"] is None
    assert by_id["coach"]["section"] == "Coach"
    assert by_id["f1"]["section"] == "Teclado"
    blob = json.dumps(palette, ensure_ascii=False)
    assert "API_KEY" not in blob
    assert "GROQ" not in blob
    page = meeting_html("tok")
    assert "API_KEY" not in page
    assert "GROQ" not in page
    assert page.find(">Comandos</button>") < page.find(">Sair</button>")


def test_favorite_search_matches_either_side_and_ignores_accents():
    from livelingo.web_page import FAVORITE_JS, favorite_hit, meeting_html

    assert favorite_hit("reuniao", "A reunião começou", "The meeting started")
    assert favorite_hit("MEETING", "A reunião começou", "The meeting started")
    assert favorite_hit("REUNIÃO", "A reunião começou", "other")
    assert favorite_hit("faca", "Faça isso agora", "Do this now")
    assert not favorite_hit("xyz", "A reunião começou", "The meeting started")
    assert favorite_hit("   ", "qualquer", "anything")
    page = meeting_html("tok")
    assert "if (!favSet.has(el.dataset.n)) return;" in page
    assert "fav-both" in page
    if shutil.which("node") is None:
        return
    script = FAVORITE_JS + """
const cases = [
  ["reuniao", "A reunião começou", "The meeting started"],
  ["meeting", "A reunião começou", "The meeting started"],
  ["xyz", "A reunião começou", "The meeting started"],
  ["  ", "qualquer", "anything"],
  ["faca", "Faça isso agora", "Do this now"]
];
process.stdout.write(JSON.stringify(cases.map((row) => favoriteHit(row[0], row[1], row[2]))));
"""
    result = subprocess.run(["node", "-e", script], check=True, capture_output=True, text=True)
    got = json.loads(result.stdout)
    expect = [
        favorite_hit(*row)
        for row in (
            ("reuniao", "A reunião começou", "The meeting started"),
            ("meeting", "A reunião começou", "The meeting started"),
            ("xyz", "A reunião começou", "The meeting started"),
            ("  ", "qualquer", "anything"),
            ("faca", "Faça isso agora", "Do this now"),
        )
    ]
    assert got == expect


def test_cmd_history_walks_like_the_tui():
    import json
    import shutil
    import subprocess

    from livelingo.web_page import CMD_HISTORY_JS, meeting_html

    page = meeting_html("tok")
    assert "function pushCmdHistory(" in page
    assert "function stepCmdHistory(" in page
    assert "!editing && !askingTarget && !suggestOpen && ev.key === \"ArrowUp\"" in page
    if shutil.which("node") is None:
        return
    script = CMD_HISTORY_JS + """
let list = [];
list = pushCmdHistory(list, "gg");
list = pushCmdHistory(list, "  ");
list = pushCmdHistory(list, "enew bom dia");
list = pushCmdHistory(list, "enew bom dia");
list = pushCmdHistory(list, "fav");
let step = stepCmdHistory(list, -1, "", "digitando", -1);
const first = { index: step.index, draft: step.draft, value: step.value };
step = stepCmdHistory(list, step.index, step.draft, step.value, -1);
const older = step.value;
step = stepCmdHistory(list, step.index, step.draft, step.value, 1);
const back = step.value;
step = stepCmdHistory(list, step.index, step.draft, step.value, 1);
const draft = { index: step.index, value: step.value };
let at = stepCmdHistory(list, -1, "", "", -1);
at = stepCmdHistory(list, at.index, at.draft, at.value, -1);
at = stepCmdHistory(list, at.index, at.draft, at.value, -1);
at = stepCmdHistory(list, at.index, at.draft, at.value, -1);
const capped = [];
for (let n = 0; n < 105; n += 1) capped.push("c" + n);
const kept = capped.reduce((acc, row) => pushCmdHistory(acc, row), []);
process.stdout.write(JSON.stringify({
  list,
  first,
  older,
  back,
  draft,
  oldest: { value: at.value, changed: at.changed },
  kept: kept.length,
  keptHead: kept[0],
  keptTail: kept[kept.length - 1]
}));
"""
    result = subprocess.run(["node", "-e", script], check=True, capture_output=True, text=True)
    got = json.loads(result.stdout)
    assert got["list"] == ["gg", "enew bom dia", "fav"]
    assert got["first"] == {"index": 2, "draft": "digitando", "value": "fav"}
    assert got["older"] == "enew bom dia"
    assert got["back"] == "fav"
    assert got["draft"] == {"index": -1, "value": "digitando"}
    assert got["oldest"] == {"value": "gg", "changed": False}
    assert got["kept"] == 100
    assert got["keptHead"] == "c5"
    assert got["keptTail"] == "c104"


def test_gg_and_gt_scroll_the_page_not_the_tui():
    dispatched = []
    hub = WebHub(_pipe(), lambda *a, **k: dispatched.append(a), None, token="t", port=1)

    def first():
        while not hub._q.empty():
            hub._q.get_nowait()
        return None

    for raw, edge in (("gg", "top"), ("gt", "top"), ("[gg]", "top"), ("GG", "bottom"), ("gf", "bottom")):
        first()
        hub.submit(raw)
        event = hub._q.get_nowait()
        assert event["type"] == "scroll" and event["edge"] == edge
    assert dispatched == []

    hub.submit("g")
    for _ in range(30):
        if dispatched:
            break
        time.sleep(0.02)
    assert dispatched
    assert dispatched[0][2] == "g"


def test_reload_visuals_keeps_hub_and_rereads_page():
    from livelingo import web_ui

    hub = WebHub(_pipe(), lambda *a, **k: None, None, token="t", port=1)
    previous = web_ui.CURRENT
    web_ui.CURRENT = hub
    try:
        assert web_ui.reload_visuals() is False
        web_ui._page_fp = "stale"
        assert web_ui.reload_visuals() is True
        assert web_ui.CURRENT is hub
        assert "Ouvido" in web_ui.meeting_html("t")
        assert "A religar" in web_ui.meeting_html("t")
        assert "Atualizar" in web_ui.coach_html("t")
        assert "<button" not in web_ui.coach_html("t")
        assert web_ui.reload_visuals() is False
    finally:
        web_ui.CURRENT = previous
