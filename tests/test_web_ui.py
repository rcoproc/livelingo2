"""Local web UI: loopback, token, coach is read-only, queue does not grow forever."""

from __future__ import annotations

import asyncio
import json
import queue
import shutil
import subprocess
import threading
import time
from types import SimpleNamespace

from aiohttp.test_utils import TestClient, TestServer

from livelingo.web_ui import (
    WebHub,
    build_app,
    export_path,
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
            assert body.count('class="pipe-mark"') == 5
            assert body.count('class="pipe-slash"') == 2
            assert 'content: "○"' not in body
            assert 'content: "●"' not in body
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
            assert 'id="src-flag"' in body
            assert 'id="tgt-flag"' in body
            assert "function paintFlag(" in body
            for tone in (
                "#009b3a",
                "#3c3b6e",
                "#c60b1e",
                "#0055a4",
                "#ffce00",
                "#009246",
                "#de2910",
                "#bc002d",
            ):
                assert tone in body
            assert 'data-cmd="g"' in body
            assert 'id="listen"' in body
            assert 'data-cmd="go"' in body
            assert 'id="listen-label"' in body
            assert ">Escuta</span>" in body
            assert ">espaço</kbd>" in body
            assert "function listenBySpace(" in body
            assert "function sendGo(" in body
            assert 'id="layout-btn"' in body
            assert ">Empilhar</span>" in body
            assert "fora do campo" not in body
            assert 'data-act="layout"' in body
            assert "function layoutByKey(" in body
            assert 'target.id === "cmd"' in body
            assert 'target.id === "fav-search"' in body
            assert 'send("go")' in body
            assert "function followListen(" in body
            assert 'msg.panel === "lc" ? "lc" : "voz"' in body
            assert 'el.classList.toggle("lc", caption)' in body
            assert 'msg.type === "comment"' in body
            assert "function openServerComment(" in body
            assert "function sendComment(" in body
            assert 'input.dataset.mode === "comment"' in body
            assert ".line .notes {" in body
            assert ".line.lc {" in body
            assert ".line.lc::before" in body
            assert "color-mix(in srgb, var(--moss) 11%, var(--line-bg))" in body
            assert "var(--en-accent) 14%" not in body
            assert "var(--line-bg-en)" not in body.split(".line.lc {", 1)[1].split(".num {", 1)[0]
            assert "function tailScrollTop(" in body
            assert 'if (cmd === "go") {\n    sendGo();\n    return;\n  }' in body
            assert 'if (now - goAt < 350) return;' in body
            assert 'target.closest("#listen")' in body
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
            assert "function toggleAutoScroll(" in body
            assert "Rolagem automática ligada." in body
            assert "Rolagem automática desligada." in body
            assert "Digite f5." in body
            assert '"fill": "f5"' in body
            assert "if (!bareReplay(text)) followTail = true;\n      rememberCommand(text);\n      send(text);" in body
            assert "function bareReplay(" in body
            assert "function rememberColumnScroll(" in body
            assert "function restoreColumnScroll(" in body
            assert "restoreColumnScroll(saved)" in body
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
            assert "function alignPairHeights(" in body
            align_fn = body.split("function alignPairHeights()", 1)[1].split(
                "function syncColumnScroll(", 1
            )[0]
            measured = align_fn.split("src.offsetHeight", 1)[1].split("});", 1)[0]
            assert "minHeight" not in measured
            assert "heights.push" in align_fn
            assert "function syncColumnScroll(" in body
            assert "function bindColumnScroll(" in body
            assert 'heard.dataset.sync = "1"' in body
            call = body.find("markSelected(line.dataset.n);\n    alignMate(line);")
            assert call > body.find('closest(".star")')
            assert 'cmd === "fav" && b.id === "fav-btn" && viewMode === "fav"' in body
            assert 'send("l")' in body
            assert "function paintHistory(" in body
            assert "function showSavedList(" in body
            assert 'msg.type === "words"' in body
            assert ".line.settled" in body
            assert "listStale = true" in body
            assert 'dataset.act = "fav"' in body
            assert 'dataset.act = "copy"' in body
            assert "function copyTargetPhrase(" in body
            assert "Copiar frase" in body
            assert "Frase copiada." in body
            assert "frases copiadas." in body
            assert 'closest(".copy")' in body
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
            assert '"title": "Idioma"' in body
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
        from livelingo import web_ui

        stop = asyncio.Event()
        pump = asyncio.create_task(web_ui._pump(hub, stop))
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
                assert "words" not in history
                words = None
                for _ in range(40):
                    msg = await asyncio.wait_for(ws.receive_json(), timeout=2)
                    if msg.get("type") == "words":
                        words = msg.get("words")
                        break
                assert words is not None
                folded = [word.casefold() for word in words]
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
            hub.push({"type": "__bye__"})
            await asyncio.wait_for(pump, timeout=2)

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


def test_session_pairs_reads_the_comment_map_once():
    calls = {"map": 0, "one": 0}
    pipe = _pipe()
    pipe.get_full_transcript = lambda: [
        (3, "oi", "hi", "", {"source": "livecaptions"}),
        (4, "voz", "voice", "", {}),
    ]

    def _map():
        calls["map"] += 1
        return {3: [(9, "nota", "t")]}

    def _one(_n):
        calls["one"] += 1
        return []

    pipe.get_comments_map = _map
    pipe.get_comments_for_chunk = _one
    hub = WebHub(pipe, lambda *a, **k: None, None, token="t", port=1)
    rows = hub.session_pairs()
    assert calls == {"map": 1, "one": 0}
    assert rows[0]["panel"] == "lc"
    assert rows[0]["notes"] == [{"id": 9, "text": "nota"}]
    assert "notes" not in rows[1]


def test_archive_words_skip_a_second_scan(monkeypatch):
    calls = {"n": 0}

    def _load(_self):
        calls["n"] += 1
        return ["casa"]

    monkeypatch.setattr(WebHub, "_load_archive_words", _load)
    hub = WebHub(_pipe(), lambda *a, **k: None, None, token="t", port=1)
    assert hub.archive_words() == ["casa"]
    assert hub.archive_words() == ["casa"]
    assert calls["n"] == 1


def test_o_asks_on_the_page_and_o_word_explains():
    dispatched = []
    stored = []

    class Lookup:
        def explain(self, word):
            return f"**Significado** de {word}\n- rápido"

    pipe = _pipe()
    pipe.add_synonym = lambda word, text: stored.append((word, text))
    hub = WebHub(pipe, lambda *args, **kwargs: dispatched.append(args), Lookup(), token="t", port=1)

    hub.submit("o")
    opened = hub._q.get_nowait()
    assert opened["type"] == "ask" and opened["kind"] == "synonym"
    assert dispatched == []

    hub.submit("[o fast]")
    time.sleep(0.4)
    assert stored == [("fast", "**Significado** de fast\n- rápido")]
    assert dispatched == []
    events = []
    while not hub._q.empty():
        events.append(hub._q.get_nowait())
    assert events[-1]["type"] == "synonym"
    assert events[-1]["word"] == "fast"
    assert "rápido" in events[-1]["text"]

    hub.submit("ok")
    time.sleep(0.2)
    assert dispatched


def _collect(hub, predicate, timeout=2.0):
    events = []
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            events.append(hub._q.get(timeout=0.05))
        except queue.Empty:
            if predicate(events):
                return events
            continue
        if predicate(events):
            return events
    return events


def test_c_asks_for_a_title_and_exports_markdown(monkeypatch):
    import config as cfg

    monkeypatch.setattr(cfg, "GROQ_API_KEY", "")
    dispatched = []
    pipe = _pipe()
    rows = [(1, "oi", "hi", "", {})]
    pipe.get_full_transcript = lambda: []
    hub = WebHub(pipe, lambda *args, **kwargs: dispatched.append(args), None, token="t", port=1)

    hub.submit("c")
    missing = hub._q.get_nowait()
    assert missing["type"] == "notice"
    assert "Nenhuma frase" in missing["text"]
    assert dispatched == []

    pipe.get_full_transcript = lambda: list(rows)
    hub.submit("[c]")
    asked = hub._q.get_nowait()
    assert asked["type"] == "ask" and asked["kind"] == "export"
    assert dispatched == []

    writes = []
    gate = threading.Event()

    def _write(pipeline, title, summary_text="", transcript=None):
        writes.append((title, summary_text, list(transcript or [])))
        return "2026-12-11_reuniao.md", "# Reunião\n"

    def _summary(pipeline, transcript, on_progress=None):
        if on_progress:
            on_progress("Resumo IA: parte 1/2 (~12 tok)…")
        assert gate.wait(5.0)
        return "## Feito"

    monkeypatch.setattr("livelingo.session_export.write_session_markdown", _write)
    monkeypatch.setattr("livelingo.session_export.summarize_transcript", _summary)
    monkeypatch.setattr("livelingo.session_export.summary_available", lambda: True)
    # The file name has to exist before the hub will publish the link.
    monkeypatch.setattr(
        "livelingo.web_ui.export_path",
        lambda name: __import__("pathlib").Path(name) if name.endswith(".md") else None,
    )

    hub.submit("c Reunião")
    events = _collect(
        hub,
        lambda found: any(ev.get("phase") == "summary" for ev in found),
    )
    phases = [ev.get("phase") for ev in events if ev.get("type") == "export"]
    assert phases[:3] == ["work", "ready", "summary"]
    ready = next(ev for ev in events if ev.get("phase") == "ready")
    assert ready["name"] == "2026-12-11_reuniao.md"
    assert "Transcrição pronta" in ready["text"]
    assert all(ev.get("type") != "download" for ev in events)
    assert all("# Reunião" not in str(ev.get("text") or "") for ev in events)
    summary = next(ev for ev in events if ev.get("phase") == "summary")
    assert summary["text"] == "Resumo: parte 1/2 (~12 tok)…"
    assert summary["name"] == "2026-12-11_reuniao.md"
    assert writes == [("Reunião", "", rows)]

    hub.submit("cls")
    cleared = _collect(hub, lambda found: any(ev.get("text") == "Tela limpa." for ev in found))
    assert any(ev.get("text") == "Tela limpa." for ev in cleared)

    hub.submit("c Outro")
    busy = _collect(hub, lambda found: any(ev.get("phase") == "busy" for ev in found))
    assert any("ainda está em andamento" in ev.get("text", "") for ev in busy)
    assert writes == [("Reunião", "", rows)]

    gate.set()
    done = _collect(
        hub,
        lambda found: any("Resumo incluído" in ev.get("text", "") for ev in found),
    )
    assert any(ev.get("phase") == "ready" and "Resumo incluído" in ev["text"] for ev in done)
    assert writes == [
        ("Reunião", "", rows),
        ("Reunião", "## Feito", rows),
    ]
    assert dispatched == []


def test_c_without_a_key_links_the_file_once(monkeypatch, tmp_path):
    import config as cfg

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cfg, "GROQ_API_KEY", "")
    pipe = _pipe()
    pipe.get_full_transcript = lambda: [(1, "oi", "hi", "", {})]
    hub = WebHub(pipe, lambda *a, **k: None, None, token="t", port=1)
    target = tmp_path / "2026-12-11_reuniao.md"

    def _write(pipeline, title, summary_text="", transcript=None):
        target.write_text("# sem resumo\n", encoding="utf-8")
        return target.name, "# sem resumo\n"

    monkeypatch.setattr("livelingo.session_export.write_session_markdown", _write)
    hub.submit("c Reunião")
    events = _collect(
        hub,
        lambda found: any(ev.get("phase") == "ready" for ev in found),
    )
    ready = [ev for ev in events if ev.get("type") == "export" and ev.get("phase") == "ready"]
    assert len(ready) == 1
    assert ready[0]["text"] == "Arquivo pronto: 2026-12-11_reuniao.md."
    assert hub.known_export(target.name) == target.resolve()
    time.sleep(0.2)
    while True:
        try:
            events.append(hub._q.get_nowait())
        except queue.Empty:
            break
    assert [ev.get("phase") for ev in events if ev.get("type") == "export"] == [
        "work",
        "ready",
    ]


def test_export_path_stays_in_the_working_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    good = tmp_path / "2026-12-11_reuniao.md"
    good.write_text("# ok\n", encoding="utf-8")
    assert export_path(good.name) == good.resolve()
    assert export_path("../" + good.name) is None
    assert export_path(good.name + "/../../etc/passwd") is None
    assert export_path("2026-12-11_../secret.md") is None
    assert export_path("not.md") is None
    assert export_path("") is None
    outside = tmp_path / "out"
    outside.mkdir()
    secret = outside / "2026-12-11_secret.md"
    secret.write_text("nope", encoding="utf-8")
    link = tmp_path / "2026-12-11_secret.md"
    link.symlink_to(secret)
    assert export_path(link.name) is None


def test_export_file_route_serves_only_a_remembered_name(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    name = "2026-12-11_reuniao.md"
    path = tmp_path / name
    path.write_text("# ok\n", encoding="utf-8")
    other = tmp_path / "2026-12-11_outro.md"
    other.write_text("secreto\n", encoding="utf-8")
    hub = WebHub(_pipe(), lambda *a, **k: None, None, token="sekret", port=1)
    assert hub.remember_export(name)
    assert hub.known_export(other.name) is None
    app = build_app(hub)

    async def go():
        client = TestClient(TestServer(app))
        await client.start_server()
        try:
            missing = await client.get(f"/s/sekret/export/{other.name}")
            assert missing.status == 404
            stolen = await client.get("/s/nope/export/" + name)
            assert stolen.status == 404
            got = await client.get(f"/s/sekret/export/{name}")
            assert got.status == 200
            disposition = got.headers.get("Content-Disposition", "")
            assert "attachment" in disposition
            assert name in disposition
            assert got.headers.get("Cache-Control") == "no-store"
            assert await got.text() == "# ok\n"
        finally:
            await client.close()

    asyncio.run(go())


def test_page_documents_dictionary_and_markdown_export():
    from livelingo.web_page import meeting_html

    page = meeting_html("tok")
    assert "function openDict(" in page
    assert "function saveMarkdown(" in page
    assert "function paintExport(" in page
    assert "function openSynonymAsk(" in page
    assert "function openExportAsk(" in page
    assert 'dataset.mode = "synonym"' in page
    assert 'dataset.mode = "export"' in page
    assert 'msg.type === "synonym"' in page
    assert 'msg.type === "export"' in page
    assert 'msg.type === "download"' in page
    assert 'id="dict"' in page
    assert 'id="export-bar"' in page
    assert 'id="export-link"' in page
    assert "Dicionário e sinônimos" in page
    assert "Exporta a sessão em Markdown" in page
    assert "no mesmo link" in page
    assert "function toggleLayout(" in page
    assert "function bareLayout(" in page
    assert 'id="stack"' in page
    assert "Lista empilhada." in page
    assert "Duas colunas." in page
    assert "volta às duas colunas" in page
    assert "body.layout-stack main" in page
    assert "grid-column: 1 / -1" in page
    assert "#heard, #translated, #stack" in page
    assert 'body.layout-stack .pair .line[data-side="translated"]' in page
    assert "function offsetInScroller(" in page
    assert "var(--en-accent) 14%" not in page
    if shutil.which("node") is None:
        return
    script = page[page.rfind("<script>") + len("<script>") : page.rfind("</script>")]
    result = subprocess.run(
        ["node", "--check"],
        input=script,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_co_asks_on_the_page_and_co_text_saves():
    dispatched = []
    saved = []
    pipe = _pipe()
    pipe.history = [(12, "bom dia", "good morning", "")]
    pipe.history_lock = threading.Lock()
    pipe.get_full_transcript = lambda: list(pipe.history)
    pipe.get_heard_by_chunk = lambda n: "bom dia" if int(n) == 12 else None

    def _add(n, text):
        saved.append((n, text))
        return (7, "2026-12-04 02:40:00")

    pipe.add_comment = _add
    hub = WebHub(pipe, lambda *a, **k: dispatched.append(a), None, token="t", port=1)

    hub.submit("co")
    opened = hub._q.get_nowait()
    assert opened == {"type": "comment", "n": 12, "heard": "bom dia"}
    assert dispatched == []
    assert saved == []

    hub.submit("[co12]")
    again = hub._q.get_nowait()
    assert again["type"] == "comment" and again["n"] == 12
    assert dispatched == []

    hub.submit("co99")
    missing = hub._q.get_nowait()
    assert missing["type"] == "notice"
    assert "99" in missing["text"]
    assert dispatched == []

    hub.submit("co12 tradução dura")
    time.sleep(0.35)
    assert saved == [(12, "tradução dura")]
    assert dispatched == []
    events = []
    while not hub._q.empty():
        events.append(hub._q.get_nowait())
    assert events[0]["text"] == "Comentário #7 salvo na frase 12."
    assert events[1] == {
        "type": "note",
        "n": "12",
        "id": 7,
        "text": "tradução dura",
    }

    pipe.get_comments_for_chunk = lambda n: (
        [(7, "tradução dura", "2026-12-04")] if int(n) == 12 else []
    )
    pair = hub.session_pairs()[0]
    assert pair["notes"] == [{"id": 7, "text": "tradução dura"}]


def test_cod_removes_the_note_without_the_terminal():
    dispatched = []
    removed = []
    pipe = _pipe()

    def _delete(cid):
        removed.append(cid)
        return True

    pipe.delete_comment = _delete
    hub = WebHub(pipe, lambda *a, **k: dispatched.append(a), None, token="t", port=1)
    hub.submit("cod7")
    time.sleep(0.35)
    assert removed == [7]
    assert dispatched == []
    events = []
    while not hub._q.empty():
        events.append(hub._q.get_nowait())
    assert events[0]["text"] == "Comentário #7 apagado."
    assert events[1] == {"type": "note-del", "id": 7}

    hub.submit("coach")
    time.sleep(0.2)
    assert removed == [7]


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


def test_ctrl_c_with_open_page_socket_stays_quiet():
    """An open meeting socket must not log CancelledError on Ctrl+C."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    state = root / ".cache" / "web_ui.json"
    backup = state.read_bytes() if state.exists() else None
    script = (
        "import asyncio, json, os, signal, sys, threading, time\n"
        f"sys.path.insert(0, {str(root)!r})\n"
        "from pathlib import Path\n"
        "from types import SimpleNamespace\n"
        "from livelingo.web_ui import serve_web_ui\n"
        "pipe = SimpleNamespace(\n"
        "    stop_event=threading.Event(),\n"
        "    _on_language_swapped=None,\n"
        "    is_sound_enabled=lambda: False,\n"
        "    is_mic_muted=lambda: False,\n"
        ")\n"
        "pipe.set_language_swap_callback = lambda cb: None\n"
        "def hold():\n"
        "    from aiohttp import ClientSession\n"
        "    state = Path('.cache') / 'web_ui.json'\n"
        "    url = ''\n"
        "    deadline = time.time() + 4\n"
        "    while time.time() < deadline:\n"
        "        try:\n"
        "            data = json.loads(state.read_text(encoding='utf-8'))\n"
        "            if int(data.get('pid') or 0) == os.getpid() and data.get('url'):\n"
        "                url = str(data['url'])\n"
        "                break\n"
        "        except Exception:\n"
        "            pass\n"
        "        time.sleep(0.05)\n"
        "    if not url:\n"
        "        print('NO_URL', flush=True)\n"
        "        os.kill(os.getpid(), signal.SIGINT)\n"
        "        return\n"
        "    print('HAVE_URL', flush=True)\n"
        "    ws_url = url.replace('http://', 'ws://', 1) + 'ws'\n"
        "    origin = 'http://127.0.0.1:' + str(int(data['port']))\n"
        "    async def _stay():\n"
        "        async with ClientSession(trust_env=False) as session:\n"
        "            async with session.ws_connect(\n"
        "                ws_url, headers={'Origin': origin}\n"
        "            ) as ws:\n"
        "                await ws.receive()\n"
        "                print('SOCKET_OPEN', flush=True)\n"
        "                Path('__ll_sock.txt').write_text('1', encoding='utf-8')\n"
        "                await asyncio.sleep(20)\n"
        "    def _run():\n"
        "        try:\n"
        "            asyncio.run(_stay())\n"
        "        except Exception as exc:\n"
        "            print('CLIENT_' + type(exc).__name__, flush=True)\n"
        "            Path('__ll_sock.txt').write_text(\n"
        "                'ERR ' + type(exc).__name__, encoding='utf-8'\n"
        "            )\n"
        "    threading.Thread(target=_run, daemon=True).start()\n"
        "    deadline = time.time() + 4\n"
        "    while time.time() < deadline and not Path('__ll_sock.txt').exists():\n"
        "        time.sleep(0.05)\n"
        "    time.sleep(0.2)\n"
        "    os.kill(os.getpid(), signal.SIGINT)\n"
        "    time.sleep(0.05)\n"
        "    os.kill(os.getpid(), signal.SIGINT)\n"
        "threading.Thread(target=hold, daemon=True).start()\n"
        "serve_web_ui(\n"
        "    pipe, lambda *a, **k: None, None, port=18771, open_browser=False\n"
        ")\n"
        "print('CLEAN')\n"
    )
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    try:
        proc = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=15,
            env=env,
        )
    finally:
        marker = root / "__ll_sock.txt"
        if marker.exists():
            marker.unlink()
        if backup is None:
            if state.exists():
                state.unlink()
        else:
            state.write_bytes(backup)
    assert proc.returncode == 0, proc.stderr
    assert "Traceback" not in proc.stderr
    assert "Traceback" not in proc.stdout
    assert "Unhandled exception" not in proc.stderr
    assert "CancelledError" not in proc.stderr
    assert "SOCKET_OPEN" in proc.stdout
    assert "CLEAN" in proc.stdout
    assert "encerrando" in proc.stdout


def test_ctrl_c_uses_signal_module_when_the_loop_cannot(monkeypatch):
    import signal

    from livelingo.web_ui import _bind_ctrl_c

    stop = asyncio.Event()
    hits = []
    scheduled = []

    class Loop:
        def add_signal_handler(self, *_args):
            raise NotImplementedError

        def call_soon_threadsafe(self, fn):
            scheduled.append(fn)

    installed = {}

    def fake_signal(sig, handler):
        installed["handler"] = handler
        return "previous"

    monkeypatch.setattr(signal, "signal", fake_signal)
    monkeypatch.setattr(signal, "getsignal", lambda _sig: "previous")
    restore = _bind_ctrl_c(Loop(), stop, lambda: hits.append(1))
    installed["handler"](signal.SIGINT, None)
    assert scheduled
    scheduled[0]()
    assert hits == [1]
    assert stop.is_set()
    restore()
    assert installed["handler"] == "previous"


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
        "Idioma",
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
    assert by_id["o"]["fill"] == "o"
    assert by_id["c"]["fill"] == "c"
    assert by_id["o"]["title"] == "Dicionário e sinônimos"
    assert "Dicionário e sinônimos" in by_id["o"]["desc"]
    assert by_id["z"]["fill"] == "z"
    assert by_id["z"]["title"] == "Lista empilhada"
    assert "volta às duas colunas" in by_id["z"]["desc"]
    assert "…" not in by_id["z"]["desc"]
    assert len(by_id["z"]["desc"]) <= 168
    assert "Exporta a sessão em Markdown" in by_id["c"]["desc"]
    assert "…" not in by_id["o"]["desc"]
    assert "…" not in by_id["c"]["desc"]
    assert len(by_id["o"]["desc"]) <= 168
    assert len(by_id["c"]["desc"]) <= 168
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
    assert "function commandReady(" in page
    assert "askingSynonym" in page
    assert "askingExport" in page
    assert 'commandReady() && !suggestOpen && ev.key === "ArrowUp"' in page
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
