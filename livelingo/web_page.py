"""
web_page.py
===========
HTML of the local meeting page and the read-only coach view.

This module holds no pipeline and no sockets. The server reloads it when
the file content changes. A browser refresh then shows the new visuals
without restarting the microphone.
"""

from __future__ import annotations

import json


def _page(title: str, body: str, token: str, *, coach: bool) -> str:
    token_js = json.dumps(token)
    coach_js = "true" if coach else "false"
    page_class = "coach-page" if coach else "meet-page"
    return f"""<!DOCTYPE html>
<html lang="pt">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover" />
<meta name="theme-color" content="#14352c" />
<title>{title}</title>
<style>
:root {{
    --paper: #efe4d2;
    --paper-2: #f7f1e6;
    --ink: #1c1915;
    --line: #d3c4ae;
    --copper: #b85c38;
    --copper-2: #e7c2b0;
    --moss: #14352c;
    --moss-2: #1d4a3e;
    --cream: #f6f1e7;
    --warn: #9a4030;
    --muted: #6f675c;
    --shadow: 0 18px 40px rgba(28, 25, 21, 0.08);
    --font-ui: Bahnschrift, Candara, "Segoe UI", sans-serif;
    --font-phrase: "Palatino Linotype", Palatino, Constantia, Georgia, serif;
  }}
  * {{ box-sizing: border-box; }}
  html, body {{ margin: 0; height: 100%; }}
  body {{
    color: var(--ink);
    font-family: var(--font-ui);
    display: flex;
    flex-direction: column;
    height: 100%;
    height: 100dvh;
    overflow: hidden;
    background:
      radial-gradient(1100px 420px at -10% -20%, #fff8ec 0%, transparent 55%),
      radial-gradient(900px 520px at 120% -10%, #d7ebe3 0%, transparent 46%),
      linear-gradient(165deg, #f3eadc 0%, var(--paper) 42%, #e7dcc8 100%);
  }}
  body::before {{
    content: "";
    pointer-events: none;
    position: fixed;
    inset: 0;
    opacity: 0.35;
    background-image: radial-gradient(rgba(28, 25, 21, 0.05) 0.6px, transparent 0.6px);
    background-size: 3px 3px;
    mix-blend-mode: multiply;
  }}
  header, main, footer, .stage-tabs, .notice, .coach-wrap {{ position: relative; z-index: 1; }}
  header {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.45rem 0.85rem;
    padding: 0.42rem 1rem;
    padding-top: calc(0.42rem + env(safe-area-inset-top));
    position: sticky;
    top: 0;
    z-index: 3;
    background: rgba(247, 241, 230, 0.86);
    backdrop-filter: blur(14px);
    border-bottom: 1px solid rgba(28, 25, 21, 0.08);
  }}
  .brand {{ display: flex; align-items: baseline; gap: 0.85rem; min-width: 0; }}
  header .mark {{
    font-family: var(--font-phrase);
    font-size: 1.45rem;
    letter-spacing: -0.02em;
    line-height: 1;
  }}
  header .pair {{
    font-size: 0.78rem;
    letter-spacing: 0.14em;
    text-transform: uppercase;
    color: var(--muted);
    white-space: nowrap;
  }}
  .lang-switch {{
    display: inline-flex;
    align-items: center;
    gap: 0.2rem;
    padding: 0.12rem 0.18rem 0.12rem 0.42rem;
    border-radius: 999px;
    background: rgba(255, 255, 255, 0.62);
    border: 1px solid var(--line);
    text-transform: none;
    letter-spacing: 0;
  }}
  .lang-switch .lang {{
    font-family: var(--font-ui);
    font-size: 0.78rem;
    font-weight: 650;
    letter-spacing: 0.12em;
    min-width: 1.7rem;
    text-align: center;
    color: var(--ink);
  }}
  #tgt-lang {{
    background: var(--moss);
    color: var(--cream);
    border-radius: 999px;
    padding: 0.32rem 0.62rem;
  }}
  #swap-lang {{
    width: 2rem;
    min-width: 2rem;
    height: 2rem;
    min-height: 2rem;
    padding: 0;
    border: 0;
    border-radius: 50%;
    background: transparent;
    color: var(--copper);
    font-size: 1.05rem;
    line-height: 1;
  }}
  #swap-lang:hover {{ color: var(--copper); background: rgba(184, 92, 56, 0.1); }}
  .swap-ico {{
    display: inline-block;
    transition: transform 0.45s cubic-bezier(0.2, 0.8, 0.2, 1);
  }}
  .lang-switch.flip .swap-ico,
  .swap-ico.turn {{ transform: rotate(180deg); }}
  .lang-switch.pending #swap-lang {{ color: var(--copper); }}
  .lang-switch.pending .swap-ico {{ animation: swap-wait 1.05s ease-in-out infinite; }}
  .lang-switch.pending::after {{
    content: "ao fim da frase";
    font-family: var(--font-ui);
    font-size: 0.62rem;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: var(--copper);
    padding-right: 0.45rem;
  }}
  @keyframes swap-wait {{
    0%, 100% {{ transform: rotate(0deg); }}
    50% {{ transform: rotate(180deg); }}
  }}
  .sr-only {{
    position: absolute;
    width: 1px;
    height: 1px;
    padding: 0;
    margin: -1px;
    overflow: hidden;
    clip: rect(0, 0, 0, 0);
    border: 0;
  }}
  header .dot {{
    display: inline-block;
    width: 0.5rem;
    height: 0.5rem;
    border-radius: 50%;
    background: var(--muted);
    margin-right: 0.35rem;
    transform: translateY(-1px);
  }}
  header .dot.live {{
    background: var(--copper);
    box-shadow: 0 0 0 4px rgba(184, 92, 56, 0.18);
  }}
  .listen-meta {{
    margin-left: auto;
    display: flex;
    align-items: baseline;
    gap: 0.7rem;
    min-width: 0;
    max-width: 100%;
  }}
  #mic {{
    font-size: 0.78rem;
    letter-spacing: 0.04em;
    color: var(--muted);
    white-space: nowrap;
    flex: 0 0 auto;
  }}
  #hist-count {{
    font-family: var(--font-phrase);
    font-size: 0.92rem;
    letter-spacing: -0.01em;
    color: var(--ink);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    min-width: 0;
  }}
  #hist-count:empty {{ display: none; }}
  .nav {{ display: flex; gap: 0.35rem; }}
  header a {{
    color: var(--moss);
    text-decoration: none;
    border: 1px solid var(--line);
    background: rgba(255, 255, 255, 0.45);
    border-radius: 999px;
    padding: 0.32rem 0.75rem;
    font-size: 0.82rem;
    min-height: 2.25rem;
    display: inline-flex;
    align-items: center;
  }}
  header a:hover {{ border-color: var(--copper); color: var(--copper); }}
  .stage-tabs {{
    display: none;
    grid-template-columns: 1fr 1fr;
    gap: 0.4rem;
    padding: 0.55rem 0.75rem 0;
  }}
  .stage-tabs button.on {{
    background: var(--moss);
    color: var(--cream);
    border-color: var(--moss);
  }}
  main {{
    flex: 1 1 auto;
    display: grid;
    grid-template-columns: minmax(0, 0.92fr) minmax(0, 1.18fr);
    grid-template-rows: minmax(0, 1fr);
    gap: 0.55rem;
    padding: 0.4rem 0.7rem 0.45rem;
    min-height: 0;
  }}
  .col {{
    display: flex;
    flex-direction: column;
    height: 100%;
    min-height: 0;
    min-width: 0;
    border-radius: 22px;
    overflow: hidden;
    box-shadow: var(--shadow);
    background: rgba(247, 241, 230, 0.78);
    border: 1px solid rgba(255, 255, 255, 0.6);
  }}
  .col.en {{
    background:
      radial-gradient(800px 280px at 80% -10%, rgba(231, 194, 176, 0.18), transparent 50%),
      linear-gradient(180deg, #102820 0%, var(--moss) 38%, var(--moss-2) 100%);
    color: var(--cream);
    border-color: rgba(255, 255, 255, 0.06);
  }}
  .col h2 {{
    margin: 0;
    padding: 0.38rem 1rem 0.1rem;
    font-size: 0.68rem;
    letter-spacing: 0.18em;
    text-transform: uppercase;
    color: var(--muted);
    font-weight: 600;
    flex: 0 0 auto;
  }}
  .col.en h2 {{ color: var(--copper-2); }}
  #heard, #translated {{
    flex: 1 1 auto;
    min-height: 0;
    height: 100%;
    overflow: auto;
    padding: 0.2rem 0.7rem 0.7rem;
    display: flex;
    flex-direction: column;
    gap: 0.4rem;
  }}
  .empty {{
    margin: 1.2rem 0.4rem;
    color: var(--muted);
    font-family: var(--font-phrase);
    font-size: 1.15rem;
  }}
  .col.en .empty {{ color: rgba(246, 241, 231, 0.55); }}
  #heard:has(.line) .empty,
  #translated:has(.line) .empty {{ display: none; }}
  .line {{
    font-family: var(--font-phrase);
    font-size: clamp(1.15rem, 1.6vw, 1.55rem);
    line-height: 1.32;
    margin: 0;
    padding: 0.55rem 0.7rem 0.65rem 0.75rem;
    border-radius: 14px;
    cursor: pointer;
    background: rgba(255, 255, 255, 0.42);
    animation: rise 0.35s ease both;
  }}
  .col.en .line {{
    background: rgba(255, 255, 255, 0.05);
    color: var(--cream);
  }}
  .line:hover {{ background: rgba(255, 255, 255, 0.7); }}
  .col.en .line:hover {{ background: rgba(255, 255, 255, 0.1); }}
  .line.on {{
    box-shadow: inset 3px 0 0 var(--copper);
    background: rgba(184, 92, 56, 0.1);
  }}
  .col.en .line.on {{
    box-shadow: inset 3px 0 0 var(--copper-2);
    background: rgba(255, 255, 255, 0.1);
  }}
  .num {{
    display: inline-block;
    min-width: 1.6rem;
    margin-right: 0.45rem;
    font-family: var(--font-ui);
    font-size: 0.68rem;
    letter-spacing: 0.08em;
    color: var(--copper);
    vertical-align: 0.15em;
  }}
  .col.en .num {{ color: var(--copper-2); }}
  .star {{
    float: right;
    border: 0;
    background: transparent;
    min-height: 0;
    min-width: 0;
    padding: 0 0.05rem 0 0.45rem;
    border-radius: 0;
    color: rgba(28, 25, 21, 0.38);
    font-size: 1.15rem;
    line-height: 1;
  }}
  .star.on {{ color: var(--copper); }}
  .col.en .star {{ display: none; }}
  #hist.on, #fav-btn.on {{
    border-color: var(--copper);
    color: var(--copper);
    background: rgba(184, 92, 56, 0.12);
  }}
  body.view-fav #heard > .empty,
  body.view-fav #translated > .empty {{ display: none; }}
  body.view-fav:not(.has-fav) #heard::after,
  body.view-fav:not(.has-fav) #translated::after {{
    content: "Nenhuma frase favorita nesta sessão.";
    display: block;
    margin: 1.2rem 0.4rem;
    color: var(--muted);
    font-family: var(--font-phrase);
    font-size: 1.15rem;
  }}
  body.view-fav:not(.has-fav) #translated::after {{
    color: rgba(246, 241, 231, 0.55);
  }}
  .ref {{
    font-size: 0.75rem;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: var(--copper);
    align-self: center;
    white-space: nowrap;
  }}
  #listen {{
    background: var(--copper);
    color: #fff8f3;
    border-color: transparent;
    min-height: 2.9rem;
    padding: 0.4rem 1.15rem;
    font-weight: 650;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    font-size: 0.82rem;
  }}
  #listen.on {{
    background: var(--moss);
    color: var(--cream);
    border-color: var(--moss);
    animation: listen-pulse 1.35s ease-in-out infinite;
  }}
  #listen.on.hot {{ animation-duration: 0.62s; }}
  @keyframes listen-pulse {{
    0%, 100% {{ box-shadow: 0 0 0 0 rgba(184, 92, 56, 0); }}
    50% {{ box-shadow: 0 0 0 7px rgba(184, 92, 56, 0.28); }}
  }}
  @keyframes rise {{
    from {{ opacity: 0; transform: translateY(8px); }}
    to {{ opacity: 1; transform: none; }}
  }}
  #heard-col {{ animation: rise 0.45s ease both; }}
  #en-col {{ animation: rise 0.45s ease 0.08s both; }}
  .coach-wrap {{
    flex: 1;
    display: flex;
    flex-direction: column;
    justify-content: center;
    padding: 6vh 8vw 10vh;
    max-width: 58rem;
  }}
  .q {{
    color: var(--copper);
    letter-spacing: 0.12em;
    text-transform: uppercase;
    font-size: 0.78rem;
    margin-bottom: 1rem;
    min-height: 1rem;
  }}
  .spoken {{
    font-family: var(--font-phrase);
    font-size: clamp(1.9rem, 5.4vw, 4.4rem);
    line-height: 1.14;
    letter-spacing: -0.03em;
    margin: 0;
    color: var(--moss);
    animation: rise 0.55s ease both;
  }}
  .trade {{
    margin-top: 1.8rem;
    max-width: 40rem;
    color: var(--ink);
    font-size: 1.05rem;
    line-height: 1.5;
  }}
  footer {{
    position: sticky;
    bottom: 0;
    z-index: 3;
    padding: 0.55rem 0.75rem calc(0.55rem + env(safe-area-inset-bottom));
    background: rgba(247, 241, 230, 0.92);
    backdrop-filter: blur(14px);
    border-top: 1px solid rgba(28, 25, 21, 0.08);
  }}
  .dock {{
    display: grid;
    grid-template-columns: auto minmax(0, 1fr);
    gap: 0.45rem 0.55rem;
    align-items: center;
  }}
  .tools {{
    display: flex;
    gap: 0.4rem;
    align-items: center;
    overflow-x: auto;
    scrollbar-width: none;
    -webkit-overflow-scrolling: touch;
  }}
  .tools::-webkit-scrollbar {{ display: none; }}
  #cmd-form {{ grid-column: 1 / -1; display: flex; }}
  button, input {{
    font: inherit;
    border: 1px solid var(--line);
    background: rgba(255, 255, 255, 0.55);
    color: var(--ink);
    border-radius: 999px;
    padding: 0.4rem 0.85rem;
    min-height: 2.5rem;
  }}
  button {{ cursor: pointer; white-space: nowrap; }}
  button:hover {{ border-color: var(--copper); color: var(--copper); }}
  #listen:hover {{ color: #fff8f3; border-color: transparent; filter: brightness(1.05); }}
  input {{
    flex: 1;
    width: 100%;
    min-width: 0;
    font-size: 1rem;
    padding-left: 1rem;
    background: #fff;
  }}
  input:focus {{ border-color: var(--copper); }}
  button:focus-visible, a:focus-visible, input:focus-visible {{
    outline: 2px solid var(--copper);
    outline-offset: 2px;
  }}
  .notice {{
    padding: 0.4rem 1rem;
    color: var(--warn);
    font-size: 0.92rem;
  }}
  .notice:empty {{ display: none; }}
  @media (max-width: 800px) {{
    .stage-tabs {{ display: grid; }}
    main {{ grid-template-columns: 1fr; padding-top: 0.45rem; }}
    #stage.pane-en #heard-col {{ display: none; }}
    #stage.pane-heard #en-col {{ display: none; }}
    .line {{ font-size: 1.28rem; }}
    header .mark {{ font-size: 1.25rem; }}
    .listen-meta {{ margin-left: 0; width: 100%; }}
  }}
  @media (max-width: 640px) {{
    .dock {{ grid-template-columns: 1fr; }}
    #listen {{ width: 100%; }}
  }}
  body.coach-page {{
    overflow: auto;
    background:
      radial-gradient(70vw 48vh at 50% 42%, rgba(231, 194, 176, 0.16), transparent 68%),
      linear-gradient(180deg, #0e221c 0%, #14352c 55%, #0c1c18 100%);
    color: var(--cream);
  }}
  body.coach-page::before {{ opacity: 0.18; mix-blend-mode: screen; }}
  body.coach-page header {{
    background: rgba(14, 34, 28, 0.78);
    border-bottom-color: rgba(255, 255, 255, 0.08);
  }}
  body.coach-page .mark,
  body.coach-page .spoken {{ color: var(--cream); }}
  body.coach-page header a {{
    color: var(--cream);
    border-color: rgba(255, 255, 255, 0.16);
    background: rgba(255, 255, 255, 0.04);
  }}
  body.coach-page .q {{ color: var(--copper-2); }}
  body.coach-page .trade {{ color: rgba(246, 241, 231, 0.78); }}
  body.coach-page .notice {{ color: #f0c2b4; }}
  @media (prefers-reduced-motion: reduce) {{
    #listen.on, #heard-col, #en-col, .line, .spoken,
    .lang-switch.pending .swap-ico {{ animation: none; }}
  }}
</style>
</head>
<body class="{page_class}">
{body}
<script>
const TOKEN = {token_js};
const COACH = {coach_js};
const base = location.pathname.replace(/\\/coach\\/?$/, "/");
const wsUrl = (location.protocol === "https:" ? "wss://" : "ws://")
  + location.host + base + (COACH ? "ws/coach" : "ws");
let ws;
let selectedN = null;
let pinned = false;
let editing = false;
let lastPair = "";
let viewMode = "all";
const favSet = new Set();
const LANG_NAME = {{
  pt: "Português", en: "Inglês", es: "Espanhol", fr: "Francês",
  de: "Alemão", it: "Italiano", zh: "Chinês", ja: "Japonês"
}};
function connect() {{
  ws = new WebSocket(wsUrl);
  ws.onmessage = (ev) => {{
    let msg;
    try {{ msg = JSON.parse(ev.data); }} catch (e) {{ return; }}
    if (msg.type === "status") paintStatus(msg);
    else if (msg.type === "history") {{
      document.querySelectorAll(".line").forEach((el) => el.remove());
      (msg.pairs || []).forEach(paintPair);
      applyFavorites(msg.favorites || []);
      if (msg.mode) setView(msg.mode);
      if ((msg.mode || "all") !== "fav") {{
        paintHistCount("Histórico — " + (msg.pairs || []).length + " frase(s) nesta sessão.");
      }}
    }}
    else if (msg.type === "clear") {{
      const nums = new Set((msg.nums || []).map((n) => String(n)));
      document.querySelectorAll(".line").forEach((el) => {{
        if (msg.side === "cls" || nums.has(el.dataset.n)) el.remove();
      }});
      const left = document.querySelectorAll("#heard .line").length;
      paintHistCount(left ? ("Histórico — " + left + " frase(s) nesta sessão.") : "");
      applyView();
    }}
    else if (msg.type === "view") {{
      if (Array.isArray(msg.nums)) applyFavorites(msg.nums);
      setView(msg.mode || "all");
    }}
    else if (msg.type === "favorites") applyFavorites(msg.nums || []);
    else if (msg.type === "pair") paintPair(msg);
    else if (msg.type === "edit") openServerEdit(msg);
    else if (msg.type === "notice") paintNotice(msg.text || "");
    else if (msg.type === "coach" || msg.type === "coach_tradeoffs" || msg.type === "coach_error") paintCoach(msg);
  }};
  ws.onclose = () => {{
    const n = document.getElementById("notice");
    if (n && !n.textContent) n.textContent = "Ligação fechada.";
  }};
}}
function send(cmd) {{
  if (COACH || !ws || ws.readyState !== 1) return;
  ws.send(JSON.stringify({{cmd}}));
}}
function sendEdit(n, text) {{
  if (COACH || !ws || ws.readyState !== 1) return;
  ws.send(JSON.stringify({{edit: n, text}}));
}}
function sendFav(n) {{
  if (COACH || !ws || ws.readyState !== 1) return;
  ws.send(JSON.stringify({{fav: Number(n)}}));
}}
function applyFavorites(nums) {{
  favSet.clear();
  (nums || []).forEach((n) => favSet.add(String(n)));
  document.querySelectorAll(".line").forEach((el) => {{
    const on = favSet.has(el.dataset.n);
    el.classList.toggle("fav", on);
    const star = el.querySelector(".star");
    if (!star) return;
    star.classList.toggle("on", on);
    star.textContent = on ? "★" : "☆";
    star.setAttribute("aria-pressed", on ? "true" : "false");
    star.setAttribute("aria-label", on ? "Tirar dos favoritos" : "Marcar favorita");
  }});
  applyView();
}}
function setView(mode) {{
  viewMode = mode === "fav" ? "fav" : "all";
  const hist = document.getElementById("hist");
  const favb = document.getElementById("fav-btn");
  if (hist) hist.classList.toggle("on", viewMode === "all");
  if (favb) favb.classList.toggle("on", viewMode === "fav");
  applyView();
}}
function applyView() {{
  const fav = viewMode === "fav";
  document.body.classList.toggle("view-fav", fav);
  let shown = 0;
  document.querySelectorAll(".line").forEach((el) => {{
    const show = !fav || favSet.has(el.dataset.n);
    el.hidden = !show;
    if (show && el.dataset.side === "heard") shown += 1;
  }});
  document.body.classList.toggle("has-fav", shown > 0);
}}
function langName(code) {{
  const key = String(code || "").toLowerCase();
  return LANG_NAME[key] || String(code || "").toUpperCase();
}}
function paintStatus(s) {{
  const pair = document.getElementById("pair");
  const mic = document.getElementById("mic");
  const dot = document.getElementById("dot");
  const listen = document.getElementById("listen");
  const src = (s.source || "").toUpperCase();
  const tgt = (s.target || "").toUpperCase();
  const srcEl = document.getElementById("src-lang");
  const tgtEl = document.getElementById("tgt-lang");
  const box = document.getElementById("lang-switch");
  const label = src + "→" + tgt;
  if (srcEl) srcEl.textContent = src || "—";
  if (tgtEl) tgtEl.textContent = tgt || "—";
  if (pair) pair.textContent = src + " → " + tgt;
  if (box) {{
    if (lastPair && lastPair !== label) {{
      box.classList.remove("flip");
      void box.offsetWidth;
      box.classList.add("flip");
    }}
    box.classList.toggle("pending", !!s.swap_pending);
  }}
  lastPair = label;
  const heardTitle = document.getElementById("heard-title");
  const enTitle = document.getElementById("en-title");
  const tabHeard = document.getElementById("tab-heard");
  const tabEn = document.getElementById("tab-en");
  if (heardTitle) heardTitle.textContent = langName(s.source);
  if (enTitle) enTitle.textContent = langName(s.target);
  if (tabHeard) tabHeard.textContent = langName(s.source);
  if (tabEn) tabEn.textContent = langName(s.target);
  if (mic) {{
    const hear = s.speaking ? "ouvindo" : (s.listen ? "escuta on" : (s.mic === "muted" ? "mudo" : "escuta off"));
    const sound = s.sound ? "som on" : "som off";
    mic.textContent = hear + " · " + sound;
  }}
  if (dot) dot.className = "dot" + (s.listen || s.speaking ? " live" : "");
  if (listen) {{
    listen.classList.toggle("on", !!s.listen);
    listen.classList.toggle("hot", !!s.listen && !!s.speaking);
    listen.textContent = s.listen ? "Escutando" : "Escuta";
    listen.setAttribute("aria-pressed", s.listen ? "true" : "false");
  }}
}}
function markSelected(n) {{
  selectedN = n == null || n === "" ? null : String(n);
  document.querySelectorAll(".line").forEach((el) => {{
    el.classList.toggle("on", !!selectedN && el.dataset.n === selectedN);
  }});
  const ref = document.getElementById("edit-ref");
  if (ref) ref.textContent = selectedN ? ("frase " + selectedN) : "";
}}
function upsertLine(parent, n, side, text) {{
  const key = String(n);
  let el = parent.querySelector('.line[data-n="' + CSS.escape(key) + '"]');
  if (!el) {{
    el = document.createElement("p");
    el.className = "line";
    el.dataset.n = key;
    el.dataset.side = side;
    parent.appendChild(el);
  }}
  el.replaceChildren();
  const num = document.createElement("span");
  num.className = "num";
  num.textContent = key;
  el.appendChild(num);
  el.appendChild(document.createTextNode(text || "—"));
  if (side === "heard") {{
    const on = favSet.has(key);
    const star = document.createElement("button");
    star.type = "button";
    star.className = "star" + (on ? " on" : "");
    star.dataset.act = "fav";
    star.dataset.n = key;
    star.textContent = on ? "★" : "☆";
    star.setAttribute("aria-pressed", on ? "true" : "false");
    star.setAttribute("aria-label", on ? "Tirar dos favoritos" : "Marcar favorita");
    el.appendChild(star);
    el.dataset.heard = text || "";
  }}
  el.classList.toggle("fav", favSet.has(key));
  return el;
}}
function paintPair(msg) {{
  const heard = document.getElementById("heard");
  const translated = document.getElementById("translated");
  if (!heard || !translated) return;
  const n = msg.n == null ? "" : String(msg.n);
  if (!n) return;
  upsertLine(heard, n, "heard", msg.heard || "");
  upsertLine(translated, n, "translated", msg.translated || "");
  if (!pinned) markSelected(n);
  else markSelected(selectedN);
  applyView();
  heard.scrollTop = heard.scrollHeight;
  translated.scrollTop = translated.scrollHeight;
}}
function clearEdit() {{
  editing = false;
  const input = document.getElementById("cmd");
  if (input && input.dataset.mode === "edit") {{
    input.dataset.mode = "";
    input.placeholder = "comando";
  }}
}}
function openServerEdit(msg) {{
  const n = msg.n == null ? "" : String(msg.n);
  const text = msg.text || "";
  const input = document.getElementById("cmd");
  if (!n || !input) {{
    paintNotice("Nenhuma frase para corrigir.");
    return;
  }}
  const heardCol = document.getElementById("heard");
  const translatedCol = document.getElementById("translated");
  if (heardCol) upsertLine(heardCol, n, "heard", text);
  if (translatedCol && !translatedCol.querySelector('.line[data-n="' + CSS.escape(n) + '"]')) {{
    upsertLine(translatedCol, n, "translated", "");
  }}
  pinned = true;
  markSelected(n);
  editing = true;
  input.dataset.mode = "edit";
  input.value = text;
  input.placeholder = "corrigir frase " + n;
  input.focus();
  input.select();
  paintNotice("Edite a frase " + n + " e pressione Enter.");
}}
function showPane(name) {{
  const stage = document.getElementById("stage");
  if (!stage) return;
  const heard = name === "heard";
  stage.classList.toggle("pane-heard", heard);
  stage.classList.toggle("pane-en", !heard);
  document.querySelectorAll("[data-act='pane']").forEach((el) => {{
    el.classList.toggle("on", el.getAttribute("data-pane") === (heard ? "heard" : "en"));
  }});
}}
function beginEdit() {{
  const input = document.getElementById("cmd");
  if (!input) return;
  if (!selectedN) {{
    paintNotice("Nenhuma frase para corrigir.");
    return;
  }}
  const row = document.querySelector('#heard .line[data-n="' + CSS.escape(selectedN) + '"]');
  const heard = row ? (row.dataset.heard || "") : "";
  editing = true;
  pinned = true;
  input.dataset.mode = "edit";
  input.value = heard;
  input.placeholder = "corrigir frase " + selectedN;
  input.focus();
  input.select();
}}
function paintHistCount(text) {{
  const hist = document.getElementById("hist-count");
  if (hist) hist.textContent = text || "";
}}
function paintNotice(text) {{
  const raw = text || "";
  if (raw.indexOf("Histórico —") === 0) {{
    paintHistCount(raw);
    const n = document.getElementById("notice");
    if (n && (n.textContent || "").indexOf("Histórico —") === 0) n.textContent = "";
    return;
  }}
  const n = document.getElementById("notice");
  if (n) n.textContent = raw;
}}
function paintCoach(msg) {{
  if (msg.type === "coach_error") {{
    paintNotice(msg.text || "");
    return;
  }}
  const spoken = document.getElementById("spoken");
  const q = document.getElementById("question");
  const trade = document.getElementById("trade");
  if (msg.type === "coach_tradeoffs") {{
    if (trade) trade.textContent = msg.text || "";
    return;
  }}
  if (q) q.textContent = msg.question || "";
  if (spoken) spoken.textContent = msg.spoken || "";
  if (trade) trade.textContent = msg.tradeoffs || "";
}}
document.addEventListener("click", (ev) => {{
  const star = ev.target.closest(".star");
  if (star && star.dataset.n) {{
    sendFav(star.dataset.n);
    return;
  }}
  const line = ev.target.closest(".line");
  if (line && line.dataset.n) {{
    pinned = true;
    markSelected(line.dataset.n);
    return;
  }}
  const b = ev.target.closest("button");
  if (!b) return;
  if (b.getAttribute("data-act") === "pane") {{
    showPane(b.getAttribute("data-pane"));
    return;
  }}
  if (b.getAttribute("data-act") === "edit") {{
    beginEdit();
    return;
  }}
  clearEdit();
  const fill = b.getAttribute("data-fill");
  if (fill) {{
    const input = document.getElementById("cmd");
    if (input) {{ input.value = fill; input.focus(); }}
    return;
  }}
  const cmd = b.getAttribute("data-cmd");
  if (cmd) send(cmd);
}});
document.addEventListener("keydown", (ev) => {{
  if (ev.key !== "Escape" || !editing) return;
  const input = document.getElementById("cmd");
  if (input) input.value = "";
  clearEdit();
  paintNotice("Correção cancelada.");
}});
const form = document.getElementById("cmd-form");
if (form) form.addEventListener("submit", (ev) => {{
  ev.preventDefault();
  const input = document.getElementById("cmd");
  const text = (input.value || "").trim();
  if (editing) {{
    const n = selectedN;
    input.value = "";
    clearEdit();
    pinned = false;
    if (!text) {{
      paintNotice("Correção cancelada.");
      return;
    }}
    sendEdit(n, text);
    return;
  }}
  send(text);
  input.value = "";
}});
const reloadLink = document.getElementById("reload");
if (reloadLink) reloadLink.addEventListener("click", (ev) => {{
  ev.preventDefault();
  location.reload();
}});
const swapBtn = document.getElementById("swap-lang");
if (swapBtn) swapBtn.addEventListener("click", () => {{
  const ico = swapBtn.querySelector(".swap-ico");
  if (!ico) return;
  ico.classList.remove("turn");
  void ico.offsetWidth;
  ico.classList.add("turn");
}});
connect();
</script>
</body>
</html>
"""


def meeting_html(token: str) -> str:
    body = """
<header>
  <div class="brand">
    <div class="mark">Livelingo 3</div>
    <div class="lang-switch" id="lang-switch">
      <span id="dot" class="dot"></span>
      <span id="src-lang" class="lang">—</span>
      <button type="button" id="swap-lang" data-cmd="g" aria-label="Inverter idiomas">
        <span class="swap-ico" aria-hidden="true">⇄</span>
      </button>
      <span id="tgt-lang" class="lang">—</span>
      <span id="pair" class="sr-only">—</span>
    </div>
  </div>
  <nav class="nav">
    <a id="coach-link" href="coach">Coach</a>
    <a id="reload" href="#">Atualizar</a>
  </nav>
  <div class="listen-meta">
    <div id="mic">…</div>
    <div id="hist-count"></div>
  </div>
</header>
<div id="notice" class="notice"></div>
<div class="stage-tabs" role="tablist">
  <button type="button" data-act="pane" data-pane="heard" id="tab-heard">Ouvido</button>
  <button type="button" data-act="pane" data-pane="en" id="tab-en" class="on">Inglês</button>
</div>
<main id="stage" class="pane-en">
  <section class="col" id="heard-col"><h2 id="heard-title">Ouvido</h2><div id="heard"><p class="empty">Ainda sem fala.</p></div></section>
  <section class="col en" id="en-col"><h2 id="en-title">Inglês</h2><div id="translated"><p class="empty">A tradução entra aqui.</p></div></section>
</main>
<footer>
  <div class="dock">
    <button type="button" id="listen" data-cmd="go" aria-pressed="false">Escuta</button>
    <div class="tools">
      <button type="button" data-cmd="n">Mudo</button>
      <button type="button" data-cmd="s">Som</button>
      <button type="button" data-cmd="x">Parar</button>
      <button type="button" data-cmd="t en">Inglês</button>
      <button type="button" data-cmd="r">Repetir</button>
      <span id="edit-ref" class="ref"></span>
      <button type="button" data-act="edit">Corrigir</button>
      <button type="button" data-fill="enew ">Digitar</button>
      <button type="button" id="hist" class="on" data-cmd="l">Histórico</button>
      <button type="button" id="fav-btn" data-cmd="fav">Favoritas</button>
      <button type="button" data-cmd="q">Sair</button>
    </div>
    <form id="cmd-form">
      <input id="cmd" autocomplete="off" placeholder="comando ou correção" />
    </form>
  </div>
</footer>
"""
    return _page("Livelingo 3", body, token, coach=False)


def coach_html(token: str) -> str:
    body = """
<header>
  <div class="brand">
    <div class="mark">Livelingo 3</div>
    <div class="pair">Coach</div>
  </div>
  <nav class="nav">
    <a id="back" href="./">Reunião</a>
    <a id="reload" href="#">Atualizar</a>
  </nav>
</header>
<div id="notice" class="notice"></div>
<div class="coach-wrap">
  <div class="q" id="question"></div>
  <p class="spoken" id="spoken">A resposta aparece aqui.</p>
  <div class="trade" id="trade"></div>
</div>
"""
    return _page("Livelingo 3 coach", body, token, coach=True)

