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
import re
import unicodedata

_FILL_N = re.compile(r"[a-z]{1,3}N$")
_WS = re.compile(r"\s+")
_MD = re.compile(r"[`*]+")


def _blurb(raw: str) -> str:
    """One readable line. Provider key names stay off the page."""
    text = raw or ""
    if "API_KEY" in text or "GROQ" in text:
        text = "Troca o modelo do Coach. A chave fica no ambiente, fora desta página."
    text = _MD.sub("", text)
    text = _WS.sub(" ", text).strip()
    if len(text) > 168:
        cut = text[:167].rsplit(" ", 1)[0].rstrip(".,;")
        text = cut + "…"
    return text


def _fill_token(token: str) -> str | None:
    """Text to drop in the command field. Keys stay as documentation."""
    head = (token or "").split("/")[0].strip()
    if not head or head.startswith(("Ctrl", "F", "↑")):
        return None
    if _FILL_N.fullmatch(head):
        return head[:-1]
    return head


def fold_search(value: str) -> str:
    """Lowercase, drop accents, and treat cedilla as c."""
    text = (value or "").replace("ç", "c").replace("Ç", "c")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return text.casefold()


def favorite_hit(query: str, heard: str, translated: str) -> bool:
    """True when a favorite should stay visible for this query."""
    needle = fold_search(query).strip()
    if not needle:
        return True
    return needle in fold_search(heard) or needle in fold_search(translated)


FAVORITE_JS = r"""
function foldSearch(value) {
  return String(value || "").replace(/ç/gi, "c").normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
}
function favoriteHit(query, heard, translated) {
  const needle = foldSearch(query).trim();
  if (!needle) return true;
  return foldSearch(heard).indexOf(needle) >= 0 || foldSearch(translated).indexOf(needle) >= 0;
}
"""

CMD_HISTORY_JS = r"""
const CMD_HISTORY_MAX = 100;
function pushCmdHistory(list, value) {
  const next = Array.isArray(list) ? list.slice() : [];
  const v = String(value || "").trim();
  if (!v) return next;
  if (next.length && next[next.length - 1] === v) return next;
  next.push(v);
  if (next.length > CMD_HISTORY_MAX) next.splice(0, next.length - CMD_HISTORY_MAX);
  return next;
}
function stepCmdHistory(list, index, draft, current, direction) {
  const items = Array.isArray(list) ? list : [];
  let i = index;
  let saved = draft == null ? "" : String(draft);
  const now = current == null ? "" : String(current);
  if (direction < 0) {
    if (!items.length) return { index: i, draft: saved, value: now, changed: false };
    if (i < 0) {
      saved = now;
      i = items.length - 1;
    } else if (i > 0) {
      i -= 1;
    } else {
      return { index: i, draft: saved, value: now, changed: false };
    }
    return { index: i, draft: saved, value: items[i], changed: true };
  }
  if (i < 0) return { index: i, draft: saved, value: now, changed: false };
  if (i < items.length - 1) {
    i += 1;
    return { index: i, draft: saved, value: items[i], changed: true };
  }
  return { index: -1, draft: "", value: saved, changed: true };
}
"""


def command_palette(lang: str = "pt") -> list[dict]:
    """Every catalog command, in the four desks the page shows."""
    from livelingo.command_help import iter_command_menu

    buckets: dict[str, list[dict]] = {}
    current = ""
    for row in iter_command_menu(lang):
        if row.get("kind") == "group":
            current = str(row.get("id") or "")
            buckets.setdefault(current, [])
            continue
        if not current:
            continue
        token = str(row.get("token") or "")
        item = {
            "id": row.get("id"),
            "token": token,
            "title": row.get("title") or token,
            "desc": _blurb(str(row.get("description") or "")),
            "fill": _fill_token(token),
        }
        if item["id"] == "f5":
            item["fill"] = "f5"
            item["desc"] = _blurb(
                "Alterna a rolagem automática das duas colunas. "
                "Ligado: frases novas vão ao fim. "
                "Desligado: a vista fica parada. "
                "Digite f5. GG e gf saltam ao fim uma vez."
            )
        elif item["id"] == "o":
            item["title"] = "Dicionário e sinônimos"
            item["desc"] = _blurb(
                "Dicionário e sinônimos. Digite o para pedir a palavra, "
                "ou o palavra. O resultado abre na página e fica gravado na sessão."
            )
        elif item["id"] == "c":
            item["desc"] = _blurb(
                "Exporta a sessão em Markdown. A transcrição fica pronta na hora, "
                "com o nome do arquivo para baixar. O resumo entra depois, no mesmo link."
            )
        elif item["id"] == "z":
            item["fill"] = "z"
            item["desc"] = _blurb(
                "Alterna a lista. z empilha a origem em cima e a tradução embaixo, "
                "com recuo. z de novo volta às duas colunas."
            )
        buckets.setdefault(current, []).append(item)
    menus = (
        ("sentence", "Sentence", ("sentence",)),
        ("audio", "Audio", ("audio",)),
        ("idiom", "Idioma", ("idiom",)),
        ("session", "Session", ("session", "coach", "keys")),
    )
    lanes = {"coach": "Coach", "keys": "Teclado"}
    out: list[dict] = []
    for mid, title, groups in menus:
        items: list[dict] = []
        for gid in groups:
            for item in buckets.get(gid) or []:
                row = dict(item)
                row["section"] = lanes.get(gid, "")
                items.append(row)
        out.append({"id": mid, "title": title, "items": items})
    return out


def _page(title: str, body: str, token: str, *, coach: bool) -> str:
    token_js = json.dumps(token)
    coach_js = "true" if coach else "false"
    page_class = "coach-page" if coach else "meet-page"
    palette_js = (
        "[]"
        if coach
        else json.dumps(command_palette("pt"), ensure_ascii=False).replace("<", "\\u003c")
    )
    from livelingo.enew_predict import LANG_ALIASES, LANG_CODES, PREDICT_JS, PT_WORDS

    pt_words_js = json.dumps(list(PT_WORDS), ensure_ascii=False)
    aliases_js = json.dumps(LANG_ALIASES, ensure_ascii=False)
    codes_js = json.dumps(sorted(LANG_CODES), ensure_ascii=False)
    predict_js = PREDICT_JS
    favorite_js = FAVORITE_JS
    cmd_history_js = CMD_HISTORY_JS
    return f"""<!DOCTYPE html>
<html lang="pt">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover" />
<meta name="theme-color" content="#f3ecdf" />
<title>{title}</title>
<script>
try {{
  var savedTheme = localStorage.getItem("livelingo-theme");
  if (savedTheme === "dark" || savedTheme === "light") {{
    document.documentElement.setAttribute("data-theme", savedTheme);
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", savedTheme === "dark" ? "#101816" : "#f3ecdf");
  }}
  var savedType = localStorage.getItem("livelingo-type");
  if (savedType === "sm" || savedType === "md" || savedType === "lg") {{
    document.documentElement.setAttribute("data-type", savedType);
  }}
}} catch (e) {{}}
</script>
<style>
:root {{
    color-scheme: light;
    --bg: #f3ecdf;
    --bg-2: #e6dccb;
    --wash-a: #fff8ee;
    --wash-b: #d5ebe4;
    --ink: #1c1915;
    --muted: #5c554c;
    --line: #d4c6b0;
    --copper: #9a4e2e;
    --copper-2: #c98464;
    --moss: #1a4338;
    --moss-2: #24584a;
    --cream: #f7f3ea;
    --on-moss: #f7f3ea;
    --on-copper: #fff8f3;
    --warn: #8d3a2c;
    --panel: rgba(255, 252, 247, 0.86);
    --panel-en: #eef4f0;
    --panel-en-ink: #14241e;
    --en-accent: #1a4338;
    --bar: rgba(247, 241, 230, 0.92);
    --field: #fffdf9;
    --chip: rgba(255, 255, 255, 0.72);
    --line-bg: rgba(255, 255, 255, 0.72);
    --line-bg-en: rgba(26, 67, 56, 0.06);
    --line-on: rgba(154, 78, 46, 0.1);
    --line-on-en: rgba(26, 67, 56, 0.12);
    --star: rgba(28, 25, 21, 0.38);
    --spoken: #1a4338;
    --shadow: 0 12px 28px rgba(28, 25, 21, 0.06);
    --grain: rgba(28, 25, 21, 0.045);
    --glow: rgba(154, 78, 46, 0.22);
    --listen-bg: #9a4e2e;
    --listen-on: #1a4338;
    --step-mic: #0c6b66;
    --step-mic-wash: rgba(12, 107, 102, 0.16);
    --step-stt: #243887;
    --step-stt-wash: rgba(36, 56, 135, 0.14);
    --step-tr: #a33b16;
    --step-tr-wash: rgba(163, 59, 22, 0.15);
    --step-tts: #8d2458;
    --step-tts-wash: rgba(141, 36, 88, 0.14);
    --step-play: #176838;
    --step-play-wash: rgba(23, 104, 56, 0.15);
    --font-ui: Bahnschrift, Candara, "Segoe UI", sans-serif;
    --font-phrase: "Palatino Linotype", Palatino, Constantia, Georgia, serif;
  }}
  html[data-theme="dark"] {{
    color-scheme: dark;
    --bg: #101816;
    --bg-2: #182420;
    --wash-a: #1b3330;
    --wash-b: #2c241c;
    --ink: #e7efe9;
    --muted: #a3b5ab;
    --line: rgba(231, 239, 233, 0.16);
    --copper: #e0a07a;
    --copper-2: #f0c2a4;
    --moss: #8fbfae;
    --moss-2: #243f36;
    --cream: #f3f7f4;
    --on-moss: #10211c;
    --on-copper: #1c120e;
    --warn: #f0b2a4;
    --panel: rgba(22, 32, 28, 0.94);
    --panel-en: #14241f;
    --panel-en-ink: #e7efe9;
    --en-accent: #8fbfae;
    --bar: rgba(16, 24, 22, 0.9);
    --field: #1c2b26;
    --chip: rgba(255, 255, 255, 0.05);
    --line-bg: rgba(255, 255, 255, 0.045);
    --line-bg-en: rgba(143, 191, 174, 0.08);
    --line-on: rgba(224, 160, 122, 0.16);
    --line-on-en: rgba(143, 191, 174, 0.14);
    --star: rgba(231, 239, 233, 0.42);
    --spoken: #f3f7f4;
    --shadow: 0 14px 32px rgba(0, 0, 0, 0.28);
    --grain: rgba(255, 255, 255, 0.035);
    --glow: rgba(224, 160, 122, 0.28);
    --listen-bg: #c47856;
    --listen-on: #8fbfae;
    --step-mic: #7ddecf;
    --step-mic-wash: rgba(125, 222, 207, 0.18);
    --step-stt: #b7c7ff;
    --step-stt-wash: rgba(183, 199, 255, 0.16);
    --step-tr: #f0b08a;
    --step-tr-wash: rgba(240, 176, 138, 0.18);
    --step-tts: #f3a8cc;
    --step-tts-wash: rgba(243, 168, 204, 0.16);
    --step-play: #9ed4bf;
    --step-play-wash: rgba(158, 212, 191, 0.18);
  }}
  @media (prefers-color-scheme: dark) {{
    html:not([data-theme="light"]) {{
      color-scheme: dark;
      --bg: #101816;
      --bg-2: #182420;
      --wash-a: #1b3330;
      --wash-b: #2c241c;
      --ink: #e7efe9;
      --muted: #a3b5ab;
      --line: rgba(231, 239, 233, 0.16);
      --copper: #e0a07a;
      --copper-2: #f0c2a4;
      --moss: #8fbfae;
      --moss-2: #243f36;
      --cream: #f3f7f4;
      --on-moss: #10211c;
      --on-copper: #1c120e;
      --warn: #f0b2a4;
      --panel: rgba(22, 32, 28, 0.94);
      --panel-en: #14241f;
      --panel-en-ink: #e7efe9;
      --en-accent: #8fbfae;
      --bar: rgba(16, 24, 22, 0.9);
      --field: #1c2b26;
      --chip: rgba(255, 255, 255, 0.05);
      --line-bg: rgba(255, 255, 255, 0.045);
      --line-bg-en: rgba(143, 191, 174, 0.08);
      --line-on: rgba(224, 160, 122, 0.16);
      --line-on-en: rgba(143, 191, 174, 0.14);
      --star: rgba(231, 239, 233, 0.42);
      --spoken: #f3f7f4;
      --shadow: 0 14px 32px rgba(0, 0, 0, 0.28);
      --grain: rgba(255, 255, 255, 0.035);
      --glow: rgba(224, 160, 122, 0.28);
      --listen-bg: #c47856;
      --listen-on: #8fbfae;
      --step-mic: #7ddecf;
      --step-mic-wash: rgba(125, 222, 207, 0.18);
      --step-stt: #b7c7ff;
      --step-stt-wash: rgba(183, 199, 255, 0.16);
      --step-tr: #f0b08a;
      --step-tr-wash: rgba(240, 176, 138, 0.18);
      --step-tts: #f3a8cc;
      --step-tts-wash: rgba(243, 168, 204, 0.16);
      --step-play: #9ed4bf;
      --step-play-wash: rgba(158, 212, 191, 0.18);
    }}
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
      radial-gradient(1100px 420px at -10% -20%, var(--wash-a) 0%, transparent 55%),
      radial-gradient(900px 520px at 120% -10%, var(--wash-b) 0%, transparent 46%),
      linear-gradient(165deg, var(--bg) 0%, var(--bg-2) 100%);
  }}
  body::before {{
    content: "";
    pointer-events: none;
    position: fixed;
    inset: 0;
    opacity: 0.55;
    background-image: radial-gradient(var(--grain) 0.6px, transparent 0.6px);
    background-size: 3px 3px;
  }}
  header, main, footer, .stage-tabs, .notice, .notice-bar, .status-line, .pipe, .coach-wrap {{ position: relative; z-index: 1; }}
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
    background: var(--bar);
    backdrop-filter: blur(16px);
    border-bottom: 1px solid var(--line);
  }}
  .brand {{ display: flex; align-items: center; gap: 0.85rem; min-width: 0; }}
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
    background: var(--chip);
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
  .lang-chip {{
    display: inline-flex;
    align-items: center;
    gap: 0.32rem;
  }}
  .lang-chip.target {{
    background: var(--moss);
    color: var(--on-moss);
    border-radius: 999px;
    padding: 0.18rem 0.55rem 0.18rem 0.22rem;
  }}
  .lang-chip.target .lang {{ color: var(--on-moss); }}
  .flag {{
    width: 1.22rem;
    height: 0.82rem;
    flex: 0 0 auto;
    display: block;
    border-radius: 2px;
    overflow: hidden;
    box-shadow:
      inset 0 0 0 1px rgba(28, 25, 21, 0.42),
      0 0 0 1px rgba(255, 252, 247, 0.42);
  }}
  .flag[hidden] {{ display: none; }}
  .flag svg {{ display: block; width: 100%; height: 100%; }}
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
  #swap-lang:hover {{ color: var(--copper); background: var(--line-on); }}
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
    box-shadow: 0 0 0 4px var(--glow);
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
  .nav {{ display: flex; flex-wrap: wrap; gap: 0.35rem; align-items: center; }}
  header a {{
    color: var(--moss);
    text-decoration: none;
    border: 1px solid var(--line);
    background: var(--chip);
    border-radius: 999px;
    padding: 0.32rem 0.75rem;
    font-size: 0.82rem;
    min-height: 2.25rem;
    display: inline-flex;
    align-items: center;
  }}
  header a:hover {{ border-color: var(--copper); color: var(--copper); }}
  .theme {{
    display: inline-flex;
    align-items: center;
    gap: 0.12rem;
    padding: 0.12rem;
    border-radius: 999px;
    border: 1px solid var(--line);
    background: var(--chip);
  }}
  header .theme a {{
    border: 0;
    background: transparent;
    color: var(--muted);
    min-height: 2rem;
    padding: 0.15rem 0.72rem;
  }}
  header .theme a.on {{
    background: var(--moss);
    color: var(--on-moss);
  }}
  header .theme a.on:hover {{ color: var(--on-moss); border-color: transparent; }}
  .stage-tabs {{
    display: none;
    grid-template-columns: 1fr 1fr;
    gap: 0.4rem;
    padding: 0.55rem 0.75rem 0;
  }}
  .fav-search {{ padding: 0.45rem 0.7rem 0; }}
  .fav-search[hidden] {{ display: none; }}
  #fav-search {{
    width: 100%;
    flex: none;
    border-radius: 999px;
    background: var(--field);
    min-height: 2.6rem;
    padding: 0.4rem 1rem;
  }}
  #fav-search:focus {{
    outline: 2px solid var(--copper);
    outline-offset: 2px;
    border-color: var(--copper);
  }}
  .fav-empty {{
    margin: 0.35rem 0.9rem 0;
    color: var(--muted);
    font-size: 0.92rem;
  }}
  .fav-empty[hidden] {{ display: none; }}
  .stage-tabs button.on {{
    background: var(--moss);
    color: var(--on-moss);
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
    background: var(--panel);
    border: 1px solid var(--line);
    border-top: 3px solid var(--copper);
  }}
  .col.en {{
    background: var(--panel-en);
    color: var(--panel-en-ink);
    border-color: var(--line);
    border-top-color: var(--en-accent);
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
  .col.en h2 {{ color: var(--en-accent); }}
  #heard, #translated, #stack {{
    position: relative;
    flex: 1 1 auto;
    min-height: 0;
    height: 100%;
    overflow: auto;
    overflow-anchor: none;
    padding: 0.35rem 0.75rem 0.85rem;
    scrollbar-width: thin;
    scrollbar-color: var(--line) transparent;
  }}
  .empty {{
    margin: 1.2rem 0.4rem;
    color: var(--muted);
    font-family: var(--font-phrase);
    font-size: 1.15rem;
  }}
  .col.en .empty {{ color: var(--muted); }}
  #heard:has(.line) .empty,
  #translated:has(.line) .empty {{ display: none; }}
  .line + .line {{ margin-top: 0.45rem; }}
  .line {{
    flex: 0 0 auto;
    font-family: var(--font-phrase);
    font-size: clamp(1.12rem, 1.45vw, 1.42rem);
    line-height: 1.48;
    margin: 0;
    padding: 0.62rem 0.75rem 0.7rem 0.8rem;
    border-radius: 14px;
    cursor: pointer;
    background: var(--line-bg);
    animation: rise 0.28s ease both;
  }}
  .col.en .line {{
    background: var(--line-bg-en);
    color: var(--panel-en-ink);
  }}
  .line:hover {{ background: var(--line-on); }}
  .col.en .line:hover {{ background: var(--line-on-en); }}
  .line.on {{
    box-shadow: inset 3px 0 0 var(--copper);
    background: var(--line-on);
  }}
  .col.en .line.on {{
    box-shadow: inset 3px 0 0 var(--en-accent);
    background: var(--line-on-en);
  }}
  /* Live Captions sit in a nested rail. Escuta stays the wide spoken card.
     Source and target share this light wash. A darker green plate on the
     translation side pulled the eye off the phrase. The two ticks are the
     caption mark. No word labels. */
  .line.lc {{
    position: relative;
    margin-left: 1.65rem;
    margin-right: 0.28rem;
    padding: 0.38rem 0.62rem 0.42rem 0.72rem;
    font-size: clamp(0.9rem, 1.08vw, 1.04rem);
    line-height: 1.36;
    letter-spacing: -0.012em;
    border-radius: 0 12px 12px 0;
    color: var(--ink);
    background-color: var(--panel);
    background-image: linear-gradient(
      color-mix(in srgb, var(--moss) 11%, var(--line-bg)),
      color-mix(in srgb, var(--moss) 11%, var(--line-bg))
    );
    box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--moss) 28%, transparent);
    animation: caption-in 0.32s ease both;
  }}
  .line.lc::before {{
    content: "";
    position: absolute;
    left: -0.95rem;
    top: 0.28rem;
    bottom: 0.28rem;
    width: 2px;
    border-radius: 2px;
    background: linear-gradient(
      var(--moss),
      color-mix(in srgb, var(--moss) 28%, transparent)
    );
  }}
  .line.lc::after {{
    content: "";
    position: absolute;
    left: -0.95rem;
    top: 0.48rem;
    width: 0.52rem;
    height: 2px;
    border-radius: 1px;
    background: var(--moss);
    box-shadow: 0 0.28rem 0 var(--moss);
  }}
  .col.en .line.lc {{
    color: var(--ink);
    background-color: var(--panel);
    background-image: linear-gradient(
      color-mix(in srgb, var(--moss) 11%, var(--line-bg)),
      color-mix(in srgb, var(--moss) 11%, var(--line-bg))
    );
  }}
  .line.lc:hover,
  .col.en .line.lc:hover {{
    background-color: var(--panel);
    background-image: linear-gradient(
      color-mix(in srgb, var(--moss) 18%, var(--line-bg)),
      color-mix(in srgb, var(--moss) 18%, var(--line-bg))
    );
  }}
  .line.lc.on,
  .col.en .line.lc.on {{
    box-shadow:
      inset 3px 0 0 var(--moss),
      inset 0 0 0 1px color-mix(in srgb, var(--moss) 45%, transparent);
    background-color: var(--panel);
    background-image: linear-gradient(
      color-mix(in srgb, var(--moss) 20%, var(--line-bg)),
      color-mix(in srgb, var(--moss) 20%, var(--line-bg))
    );
  }}
  .line.lc .num {{
    color: var(--moss);
    font-size: 0.58rem;
    min-width: 1.25rem;
    margin-right: 0.32rem;
  }}
  .col.en .line.lc .num {{ color: var(--en-accent); }}
  .line.lc .star {{ font-size: 0.95rem; }}
  .line .notes {{
    display: block;
    clear: both;
    margin: 0.32rem 0 0.05rem 1.85rem;
    font-family: var(--font-ui);
    font-size: 0.78rem;
    line-height: 1.35;
    letter-spacing: 0.01em;
    color: var(--muted);
  }}
  .line.lc .notes {{
    margin-left: 1.2rem;
    font-size: 0.72rem;
  }}
  .note {{
    display: block;
  }}
  .note .nid {{
    margin-right: 0.35rem;
    color: var(--copper);
    font-variant-numeric: tabular-nums;
  }}
  .col.en .note .nid {{ color: var(--en-accent); }}
  .line.lc + .line.lc {{ margin-top: 0.22rem; }}
  @keyframes caption-in {{
    from {{ opacity: 0; transform: translateX(8px); }}
    to {{ opacity: 1; transform: none; }}
  }}
  /* A restored session is already on screen. Animating every card pegs the CPU. */
  .line.settled,
  .line.lc.settled {{ animation: none; }}
  @media (prefers-reduced-motion: reduce) {{
    .line.lc {{ animation: none; }}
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
  .col.en .num {{ color: var(--en-accent); }}
  .star {{
    float: right;
    border: 0;
    background: transparent;
    min-height: 0;
    min-width: 0;
    padding: 0 0.05rem 0 0.45rem;
    border-radius: 0;
    color: var(--star);
    font-size: 1.15rem;
    line-height: 1;
  }}
  .star.on {{ color: var(--copper); }}
  .col.en .star {{ display: none; }}
  .copy {{
    float: right;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 1.7rem;
    height: 1.7rem;
    border: 0;
    background: transparent;
    min-height: 0;
    min-width: 0;
    padding: 0;
    border-radius: 999px;
    color: var(--en-accent);
    opacity: 0.78;
  }}
  .copy svg {{ display: block; }}
  .copy:hover,
  .copy:focus-visible {{
    opacity: 1;
    color: var(--en-accent);
    border-color: transparent;
    background: color-mix(in srgb, var(--en-accent) 16%, transparent);
  }}
  .copy.on {{
    opacity: 1;
    background: color-mix(in srgb, var(--en-accent) 18%, transparent);
  }}
  .line.lc .copy {{ width: 1.45rem; height: 1.45rem; }}
  .line.lc .copy svg {{ width: 14px; height: 14px; }}
  .col.en .num {{ cursor: pointer; }}
  .col.en .line.picked {{
    background: color-mix(in srgb, var(--en-accent) 12%, var(--line-bg-en));
  }}
  .col.en .line.lc.picked {{
    background-color: var(--panel);
    background-image: linear-gradient(
      color-mix(in srgb, var(--en-accent) 16%, var(--line-bg)),
      color-mix(in srgb, var(--en-accent) 16%, var(--line-bg))
    );
  }}
  #hist.on, #fav-btn.on, #layout-btn.on {{
    border-color: var(--copper);
    color: var(--copper);
    background: var(--line-on);
  }}
  #layout-btn {{
    display: inline-flex;
    align-items: center;
    gap: 0.32rem;
  }}
  #layout-btn kbd {{
    font-family: var(--font-ui);
    font-size: 0.72rem;
    font-weight: 700;
    line-height: 1;
    padding: 0.12rem 0.34rem;
    border-radius: 0.28rem;
    border: 1px solid var(--line);
    background: var(--field);
    color: var(--ink);
  }}
  #layout-btn.on kbd {{
    border-color: var(--copper);
    color: var(--copper);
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
    color: var(--muted);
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
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 0.45rem;
    background: var(--listen-bg);
    color: var(--on-copper);
    border-color: transparent;
    min-height: 2.9rem;
    padding: 0.4rem 0.85rem 0.4rem 1.05rem;
    font-weight: 650;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    font-size: 0.82rem;
  }}
  #listen kbd {{
    font-family: var(--font-ui);
    font-size: 0.62rem;
    font-weight: 650;
    letter-spacing: 0.03em;
    text-transform: lowercase;
    padding: 0.1rem 0.38rem 0.14rem;
    border-radius: 0.32rem;
    background: rgba(255, 248, 243, 0.2);
    border: 1px solid rgba(255, 248, 243, 0.48);
  }}
  #listen.on {{
    background: var(--listen-on);
    color: var(--on-moss);
    border-color: var(--listen-on);
    animation: listen-pulse 1.35s ease-in-out infinite;
  }}
  #listen.on.hot {{ animation-duration: 0.62s; }}
  @keyframes listen-pulse {{
    0%, 100% {{ box-shadow: 0 0 0 0 transparent; }}
    50% {{ box-shadow: 0 0 0 7px var(--glow); }}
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
    color: var(--spoken);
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
    background: var(--bar);
    backdrop-filter: blur(16px);
    border-top: 1px solid var(--line);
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
  #cmd-form {{
    grid-column: 1 / -1;
    display: flex;
    flex-direction: column;
    align-items: stretch;
    gap: 0.35rem;
  }}
  #cmd-form input {{ flex: 0 0 auto; width: 100%; }}
  .suggest {{
    display: flex;
    gap: 0.35rem;
    overflow-x: auto;
    scrollbar-width: none;
  }}
  .suggest::-webkit-scrollbar {{ display: none; }}
  .suggest[hidden] {{ display: none; }}
  .suggest-row {{
    grid-column: 1 / -1;
    display: flex;
    flex-direction: column;
    gap: 0.2rem;
  }}
  .suggest-row[hidden] {{ display: none; }}
  .suggest-hint {{
    margin: 0;
    color: var(--muted);
    font-size: 0.78rem;
    letter-spacing: 0.02em;
  }}
  .suggest button {{
    min-height: 2rem;
    padding: 0.15rem 0.75rem;
    border-color: var(--moss);
    background: var(--field);
    color: var(--moss);
    font-family: var(--font-phrase);
  }}
  .suggest button.on,
  .suggest button:hover {{
    background: var(--moss);
    color: var(--on-moss);
    border-color: var(--moss);
  }}
  button, input {{
    font: inherit;
    border: 1px solid var(--line);
    background: var(--chip);
    color: var(--ink);
    border-radius: 999px;
    padding: 0.4rem 0.85rem;
    min-height: 2.5rem;
  }}
  button {{ cursor: pointer; white-space: nowrap; }}
  button:hover {{ border-color: var(--copper); color: var(--copper); }}
  #listen:hover {{ color: var(--on-copper); border-color: transparent; }}
  #listen.on:hover {{ color: var(--on-moss); }}
  input {{
    flex: 1;
    width: 100%;
    min-width: 0;
    font-size: 1rem;
    padding-left: 1rem;
    background: var(--field);
    color: var(--ink);
  }}
  input::placeholder {{ color: var(--muted); }}
  ::selection {{ background: var(--copper-2); color: #1c1915; }}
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
  .status-line {{
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1.35fr) auto;
    align-items: center;
    column-gap: 0.75rem;
    min-height: 2.55rem;
    padding: 0.12rem 0.8rem 0.15rem 0.85rem;
  }}
  .status-line .notice {{
    margin: 0;
    padding: 0;
    min-width: 0;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}
  .status-line .notice:empty {{
    display: block;
  }}
  .status-line .pipe {{
    justify-content: center;
    padding: 0;
    min-height: 0;
  }}
  .status-line .type-size {{
    justify-self: end;
  }}
  .type-size {{
    margin-left: 0;
    flex: 0 0 auto;
    display: inline-flex;
    align-items: flex-end;
    gap: 0.04rem;
    height: 2.2rem;
    padding: 0.12rem 0.28rem 0.16rem;
    border: 1px solid var(--line);
    border-bottom: 2px solid var(--en-accent);
    border-radius: 0.9rem 0.9rem 0.28rem 0.28rem;
    background: var(--panel-en);
  }}
  .type-size a {{
    display: inline-flex;
    align-items: flex-end;
    justify-content: center;
    min-width: 1.7rem;
    height: 1.72rem;
    padding: 0 0.22rem 0.16rem;
    border-radius: 0.42rem 0.42rem 0.12rem 0.12rem;
    color: var(--en-accent);
    font-family: var(--font-phrase);
    line-height: 0.75;
    text-decoration: none;
  }}
  #type-sm {{ font-size: 0.72rem; }}
  #type-md {{ font-size: 1.05rem; }}
  #type-lg {{ font-size: 1.42rem; font-style: italic; }}
  .type-size a.on {{
    background: var(--line-on-en);
    box-shadow: inset 0 -2px 0 var(--en-accent);
  }}
  html[data-type="sm"] .col.en .line {{ font-size: 0.98rem; }}
  html[data-type="lg"] .col.en .line {{ font-size: clamp(1.55rem, 2.15vw, 2.08rem); }}
  html[data-type="sm"] .line.lc,
  html[data-type="sm"] .col.en .line.lc {{ font-size: 0.84rem; }}
  html[data-type="lg"] .line.lc,
  html[data-type="lg"] .col.en .line.lc {{ font-size: clamp(1.05rem, 1.35vw, 1.24rem); }}
  .pipe {{
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 0.65rem;
    min-width: 0;
    padding: 0;
    min-height: 1.6rem;
  }}
  .pipe-steps {{
    display: flex;
    flex-wrap: nowrap;
    align-items: center;
    gap: 0.2rem 0.12rem;
    margin: 0;
    padding: 0;
    list-style: none;
    font-family: var(--font-ui);
    font-size: 0.74rem;
    font-weight: 700;
    letter-spacing: 0.04em;
    text-transform: uppercase;
  }}
  .pipe-steps li[data-step="mic"] {{ --step: var(--step-mic); --step-wash: var(--step-mic-wash); }}
  .pipe-steps li[data-step="stt"] {{ --step: var(--step-stt); --step-wash: var(--step-stt-wash); }}
  .pipe-steps li[data-step="translate"] {{ --step: var(--step-tr); --step-wash: var(--step-tr-wash); }}
  .pipe-steps li[data-step="tts"] {{ --step: var(--step-tts); --step-wash: var(--step-tts-wash); }}
  .pipe-steps li[data-step="play"] {{ --step: var(--step-play); --step-wash: var(--step-play-wash); }}
  .pipe-steps li {{
    display: inline-flex;
    align-items: center;
    gap: 0.24rem;
    color: var(--step, var(--ink));
    font-weight: 700;
    border-radius: 999px;
    padding: 0.02rem 0.06rem;
  }}
  .pipe-mark {{
    width: 1.05rem;
    height: 1.05rem;
    flex: 0 0 auto;
    display: block;
    overflow: visible;
    fill: none;
    stroke: currentColor;
    stroke-width: 1.6;
    stroke-linecap: round;
    stroke-linejoin: round;
    opacity: 0.62;
  }}
  .pipe-mark .pipe-dot {{ fill: currentColor; stroke: none; }}
  .pipe-mark .pipe-slash {{ opacity: 0; }}
  .pipe-steps li.done .pipe-mark,
  .pipe-steps li.on .pipe-mark {{ opacity: 1; }}
  .pipe-steps li.on {{
    background: var(--step-wash);
    box-shadow: inset 0 -2px 0 var(--step);
    padding: 0.05rem 0.36rem 0.07rem;
  }}
  .pipe-steps li.on .pipe-mark {{
    animation: pipe-beat 1.15s ease-in-out infinite;
  }}
  .pipe-steps li.skip {{
    color: var(--muted);
    font-weight: 600;
    background: none;
    box-shadow: none;
    letter-spacing: 0.04em;
  }}
  .pipe-steps li.skip .pipe-mark {{ opacity: 1; }}
  .pipe-steps li.skip .pipe-slash {{ opacity: 1; }}
  .pipe-steps li:not(:last-child)::after {{
    content: "›";
    margin-left: 0.28rem;
    color: var(--muted);
    font-weight: 700;
    letter-spacing: 0;
  }}
  .pipe-steps li.done:not(:last-child)::after,
  .pipe-steps li.on:not(:last-child)::after {{ color: var(--step); }}
  @keyframes pipe-beat {{
    0%, 100% {{ transform: scale(1); }}
    50% {{ transform: scale(0.86); }}
  }}
  @media (prefers-reduced-motion: reduce) {{
    .pipe-steps li.on .pipe-mark {{ animation: none; }}
  }}
  .pipe-off {{ display: none; }}
  .pipe.nosound [data-step="tts"] .pipe-name,
  .pipe.nosound [data-step="play"] .pipe-name {{ display: none; }}
  .pipe.nosound .pipe-off {{ display: inline; }}
  .pipe-time {{
    margin: 0;
    flex: 0 0 auto;
    font-family: var(--font-phrase);
    font-size: 0.95rem;
    color: var(--ink);
    font-variant-numeric: tabular-nums;
  }}
  .pipe-time:empty {{ display: none; }}
  @media (max-width: 800px) {{
    .status-line {{
      column-gap: 0.4rem;
      row-gap: 0.2rem;
      padding-right: 0.45rem;
      grid-template-columns: minmax(0, 1fr) auto;
      grid-template-areas: "notice type" "pipe pipe";
    }}
    .status-line .notice {{ grid-area: notice; }}
    .status-line .type-size {{ grid-area: type; }}
    .status-line .pipe {{
      grid-area: pipe;
      justify-content: flex-start;
      overflow-x: auto;
      scrollbar-width: none;
    }}
    .status-line .pipe::-webkit-scrollbar {{ display: none; }}
    .pipe-steps {{
      flex: 0 0 auto;
      letter-spacing: 0.02em;
      font-size: 0.58rem;
    }}
    .pipe-steps li {{ gap: 0.14rem; }}
    .pipe-mark {{ width: 0.92rem; height: 0.92rem; }}
    .stage-tabs {{ display: grid; }}
    main {{ grid-template-columns: 1fr; padding-top: 0.45rem; }}
    #stage.pane-en #heard-col {{ display: none; }}
    #stage.pane-heard #en-col {{ display: none; }}
    body.fav-both #stage.pane-en #heard-col,
    body.fav-both #stage.pane-heard #en-col {{ display: flex; }}
    .line {{ font-size: 1.28rem; }}
    .line.lc {{ margin-left: 1.25rem; font-size: 1.02rem; }}
    html[data-type="sm"] .col.en .line {{ font-size: 1.02rem; }}
    html[data-type="lg"] .col.en .line {{ font-size: 1.72rem; }}
    html[data-type="sm"] .line.lc,
    html[data-type="sm"] .col.en .line.lc {{ font-size: 0.9rem; }}
    html[data-type="lg"] .line.lc,
    html[data-type="lg"] .col.en .line.lc {{ font-size: 1.22rem; }}
    header .mark {{ font-size: 1.25rem; }}
    .listen-meta {{ margin-left: 0; width: 100%; }}
  }}
  @media (max-width: 640px) {{
    .dock {{ grid-template-columns: 1fr; }}
    #listen {{ width: 100%; }}
  }}
  #stack-col[hidden] {{ display: none; }}
  body.layout-stack main {{
    grid-template-columns: minmax(0, 1fr);
  }}
  body.layout-stack #stage #heard-col,
  body.layout-stack #stage #en-col,
  body.layout-stack .stage-tabs {{ display: none; }}
  body.layout-stack #stack-col {{
    display: flex;
    grid-column: 1 / -1;
  }}
  #stack:has(.line) .empty {{ display: none; }}
  .pair {{
    margin: 0;
  }}
  .pair + .pair {{ margin-top: 0.55rem; }}
  body.layout-stack .pair .line[data-side="translated"] {{
    margin-left: 1.85rem;
    color: var(--panel-en-ink);
    background: color-mix(in srgb, var(--en-accent) 22%, var(--field));
    box-shadow: inset 3px 0 0 var(--en-accent);
  }}
  body.layout-stack .pair .line[data-side="translated"]:hover {{
    background: color-mix(in srgb, var(--en-accent) 30%, var(--field));
  }}
  body.layout-stack .pair .line[data-side="translated"].on {{
    background: color-mix(in srgb, var(--en-accent) 34%, var(--field));
    box-shadow: inset 3px 0 0 var(--en-accent);
  }}
  body.layout-stack .pair .line[data-side="translated"] .num {{
    color: var(--en-accent);
  }}
  body.layout-stack .pair.lc {{
    position: relative;
    margin-left: 1.65rem;
    margin-right: 0.28rem;
  }}
  body.layout-stack .pair.lc .line.lc {{
    margin-left: 0;
  }}
  body.layout-stack .pair.lc .line.lc::before,
  body.layout-stack .pair.lc .line.lc::after {{
    content: none;
  }}
  body.layout-stack .pair.lc::before {{
    content: "";
    position: absolute;
    left: -0.95rem;
    top: 0.28rem;
    bottom: 0.28rem;
    width: 2px;
    border-radius: 2px;
    background: linear-gradient(
      var(--moss),
      color-mix(in srgb, var(--moss) 28%, transparent)
    );
  }}
  body.layout-stack .pair.lc::after {{
    content: "";
    position: absolute;
    left: -0.95rem;
    top: 0.48rem;
    width: 0.52rem;
    height: 2px;
    border-radius: 1px;
    background: var(--moss);
    box-shadow: 0 0.28rem 0 var(--moss);
  }}
  body.layout-stack .pair.lc .line[data-side="translated"] {{
    margin-left: 1.75rem;
  }}
  body.coach-page {{ overflow: auto; }}
  body.coach-page .spoken {{ color: var(--spoken); }}
  body.coach-page .q {{ color: var(--copper); }}
  body.coach-page .trade {{ color: var(--muted); }}
  #cmd-help {{
    border-radius: 0.55rem;
    background: transparent;
    border-color: var(--copper);
    color: var(--copper);
    letter-spacing: 0.04em;
  }}
  .cue {{
    position: fixed;
    inset: 0;
    z-index: 30;
    display: flex;
    align-items: flex-end;
    justify-content: center;
    padding: 0;
    background: rgba(28, 25, 21, 0.42);
  }}
  .cue[hidden] {{ display: none; }}
  .sheet {{
    width: min(48rem, 100%);
    max-height: min(82dvh, 42rem);
    display: flex;
    flex-direction: column;
    background:
      linear-gradient(180deg, var(--wash-a), transparent 4.5rem),
      var(--field);
    color: var(--ink);
    border: 1px solid var(--line);
    border-bottom: 0;
    border-radius: 1.25rem 1.25rem 0 0;
    box-shadow: var(--shadow);
    overflow: hidden;
    animation: cue-in 0.28s ease;
  }}
  @keyframes cue-in {{
    from {{ opacity: 0; transform: translateY(16px); }}
    to {{ opacity: 1; transform: none; }}
  }}
  .cue-head {{
    display: flex;
    flex: 0 0 auto;
    align-items: flex-start;
    justify-content: space-between;
    gap: 1rem;
    padding: 1rem 1.1rem 0.35rem;
  }}
  .cue-kicker {{
    font-family: var(--font-phrase);
    font-size: 1.7rem;
    letter-spacing: -0.03em;
    line-height: 1;
  }}
  .cue-lead {{
    margin: 0.35rem 0 0;
    color: var(--muted);
    font-size: 0.88rem;
  }}
  .cue-tabs {{
    display: flex;
    flex: 0 0 auto;
    gap: 0.15rem;
    padding: 0.35rem 0.85rem 0;
    overflow-x: auto;
    scrollbar-width: thin;
    border-bottom: 1px solid var(--line);
  }}
  .cue button.cue-tab {{
    border: 0;
    border-bottom: 2px solid transparent;
    border-radius: 0;
    background: transparent;
    color: var(--muted);
    min-height: 2.55rem;
    padding: 0.35rem 0.7rem;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    font-size: 0.78rem;
  }}
  .cue button.cue-tab.on {{
    color: var(--ink);
    border-bottom-color: var(--copper);
  }}
  .cue-list {{
    flex: 1 1 auto;
    min-height: 0;
    overflow: auto;
    padding: 0.15rem 0.85rem 1.1rem;
  }}
  .cue-lane {{
    margin: 0.85rem 0.2rem 0.15rem;
    color: var(--moss);
    font-size: 0.72rem;
    letter-spacing: 0.16em;
    text-transform: uppercase;
  }}
  .cue button.cue-row {{
    width: 100%;
    display: grid;
    grid-template-columns: 6.4rem minmax(0, 1fr);
    gap: 0.65rem;
    align-items: start;
    text-align: left;
    border: 0;
    border-bottom: 1px solid var(--line);
    border-radius: 0;
    background: transparent;
    min-height: 0;
    padding: 0.55rem 0.25rem;
    white-space: normal;
  }}
  .cue button.cue-row:hover {{
    background: var(--line-on);
    color: inherit;
  }}
  .cue-token {{
    font-family: var(--font-phrase);
    color: var(--copper);
    font-size: 1.02rem;
    line-height: 1.3;
  }}
  .cue-text {{ display: flex; flex-direction: column; gap: 0.12rem; min-width: 0; }}
  .cue-title {{ font-weight: 650; line-height: 1.3; }}
  .cue-desc {{ color: var(--muted); font-size: 0.86rem; line-height: 1.35; }}
  #dict-body {{ padding-top: 0.4rem; }}
  .dict-line {{
    margin: 0.15rem 0;
    line-height: 1.45;
    white-space: pre-wrap;
  }}
  .dict-line.blank {{ height: 0.45rem; }}
  #dict-body strong {{ font-weight: 650; }}
  .export-bar {{
    display: flex;
    align-items: center;
    gap: 0.75rem;
    margin: 0 0.85rem 0.35rem;
    padding: 0.5rem 0.7rem 0.5rem 0.85rem;
    border: 1px solid var(--line);
    border-left: 3px solid var(--moss);
    border-radius: 0.7rem;
    background:
      linear-gradient(90deg, color-mix(in srgb, var(--moss) 12%, var(--panel)), var(--panel));
    color: var(--ink);
  }}
  .export-bar[hidden] {{ display: none; }}
  .export-mark {{
    flex: 0 0 auto;
    width: 0.55rem;
    height: 0.55rem;
    border-radius: 50%;
    background: var(--moss);
  }}
  .export-bar[data-phase="work"] .export-mark,
  .export-bar[data-phase="summary"] .export-mark {{
    animation: export-pulse 1.1s ease-in-out infinite;
  }}
  .export-bar[data-phase="error"] .export-mark,
  .export-bar[data-phase="busy"] .export-mark {{
    background: var(--warn);
  }}
  @keyframes export-pulse {{
    0%, 100% {{ opacity: 1; }}
    50% {{ opacity: 0.35; }}
  }}
  #export-text {{
    margin: 0;
    flex: 1 1 auto;
    min-width: 0;
    font-size: 0.92rem;
    line-height: 1.35;
  }}
  #export-link {{
    flex: 0 1 auto;
    max-width: 18rem;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    color: var(--moss);
    font-family: var(--font-phrase);
    font-size: 0.98rem;
    text-underline-offset: 0.16em;
  }}
  #export-link[hidden] {{ display: none; }}
  #export-dismiss {{
    flex: 0 0 auto;
    min-height: 2rem;
    padding: 0.15rem 0.7rem;
    background: transparent;
    color: var(--muted);
  }}
  @media (max-width: 800px) {{
    .export-bar {{ flex-wrap: wrap; margin-left: 0.45rem; margin-right: 0.45rem; }}
    #export-link {{ max-width: 100%; }}
  }}
  @media (min-width: 800px) {{
    .cue {{ align-items: center; padding: 1.5rem; }}
    .sheet {{
      border-bottom: 1px solid var(--line);
      border-radius: 1.25rem;
    }}
  }}
  @media (prefers-reduced-motion: reduce) {{
    #listen.on, #heard-col, #en-col, .line, .spoken,
    .lang-switch.pending .swap-ico, .sheet, .export-mark {{ animation: none; }}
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
let wsTries = 0;
let wsGen = 0;
let selectedN = null;
let pinned = false;
let editing = false;
let commenting = false;
let commentN = "";
let askingTarget = false;
let askingSynonym = false;
let askingExport = false;
let pageTarget = "EN";
let lastPair = "";
let viewMode = "all";
let listStale = false;
let autoScroll = true;
let followTail = true;
let cueGroup = "sentence";
let suggestHold = false;
let suggestIndex = 0;
let cmdHistory = [];
let cmdHistoryI = -1;
let cmdDraft = "";
const CMD_HISTORY_KEY = "livelingo-cmd-history";
const CMD_HINT = "comando · ↑ histórico · Ctrl+U apaga";
const COMMANDS = {palette_js};
const PT_WORDS = {pt_words_js};
const LANG_ALIASES = {aliases_js};
const LANG_CODES = {codes_js};
{predict_js}
{favorite_js}
{cmd_history_js}
const favSet = new Set();
const copySet = new Set();
let copyAnchor = "";
let archiveWords = [];
const LANG_NAME = {{
  pt: "Português", en: "Inglês", es: "Espanhol", fr: "Francês",
  de: "Alemão", it: "Italiano", zh: "Chinês", ja: "Japonês"
}};
function currentTheme() {{
  const set = document.documentElement.getAttribute("data-theme");
  if (set === "dark" || set === "light") return set;
  if (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) return "dark";
  return "light";
}}
function applyTheme(mode, persist) {{
  const dark = mode === "dark";
  document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute("content", dark ? "#101816" : "#f3ecdf");
  const lightBtn = document.getElementById("theme-light");
  const darkBtn = document.getElementById("theme-dark");
  if (lightBtn) {{
    lightBtn.classList.toggle("on", !dark);
    lightBtn.setAttribute("aria-pressed", dark ? "false" : "true");
  }}
  if (darkBtn) {{
    darkBtn.classList.toggle("on", dark);
    darkBtn.setAttribute("aria-pressed", dark ? "true" : "false");
  }}
  if (persist) {{
    try {{ localStorage.setItem("livelingo-theme", dark ? "dark" : "light"); }} catch (e) {{}}
  }}
}}
applyTheme(currentTheme(), false);
document.querySelectorAll("[data-theme-pick]").forEach((el) => {{
  el.addEventListener("click", (ev) => {{
    ev.preventDefault();
    applyTheme(el.getAttribute("data-theme-pick"), true);
  }});
}});
function currentType() {{
  const set = document.documentElement.getAttribute("data-type");
  if (set === "sm" || set === "md" || set === "lg") return set;
  return "md";
}}
function applyType(size, persist) {{
  const mode = size === "sm" || size === "lg" ? size : "md";
  document.documentElement.setAttribute("data-type", mode);
  ["sm", "md", "lg"].forEach((id) => {{
    const el = document.getElementById("type-" + id);
    if (!el) return;
    const on = id === mode;
    el.classList.toggle("on", on);
    el.setAttribute("aria-pressed", on ? "true" : "false");
  }});
  if (persist) {{
    try {{ localStorage.setItem("livelingo-type", mode); }} catch (e) {{}}
  }}
}}
applyType(currentType(), false);
document.querySelectorAll("[data-type-pick]").forEach((el) => {{
  el.addEventListener("click", (ev) => {{
    ev.preventDefault();
    applyType(el.getAttribute("data-type-pick"), true);
    alignPairHeights();
    if (autoScroll && followTail) stickToTail();
    else syncColumnScroll();
  }});
}});
function connect() {{
  const gen = ++wsGen;
  ws = new WebSocket(wsUrl);
  ws.onopen = () => {{
    if (gen !== wsGen) return;
    wsTries = 0;
    const n = document.getElementById("notice");
    if (n && n.dataset.link === "1") {{
      n.textContent = "";
      n.dataset.link = "";
    }}
  }};
  ws.onmessage = (ev) => {{
    let msg;
    try {{ msg = JSON.parse(ev.data); }} catch (e) {{ return; }}
    if (msg.type === "status") paintStatus(msg);
    else if (msg.type === "stage") noteStage(msg.stage, msg.sound);
    else if (msg.type === "history") {{
      if (Array.isArray(msg.words)) archiveWords = msg.words;
      notesByN = new Map();
      (msg.pairs || []).forEach((pair) => {{
        if (pair && pair.n != null) rememberNotes(pair.n, pair.notes);
      }});
      favSet.clear();
      (msg.favorites || []).forEach((n) => favSet.add(String(n)));
      paintHistory(msg.pairs || []);
      listStale = false;
      if (msg.mode) setView(msg.mode);
      else applyView();
      const pairs = msg.pairs || [];
      const last = pairs.length ? pairs[pairs.length - 1].n : null;
      if (!pinned) markSelected(last);
      else markSelected(selectedN);
      stickToTail();
      paintSuggest();
      if ((msg.mode || "all") !== "fav") {{
        paintHistCount("Histórico — " + pairs.length + " frase(s) nesta sessão.");
      }}
    }}
    else if (msg.type === "words") {{
      if (Array.isArray(msg.words)) {{
        archiveWords = msg.words;
        paintSuggest();
      }}
    }}
    else if (msg.type === "clear") {{
      const nums = new Set((msg.nums || []).map((n) => String(n)));
      document.querySelectorAll(".line").forEach((el) => {{
        if (msg.side === "cls" || nums.has(el.dataset.n)) el.remove();
      }});
      document.querySelectorAll(".pair").forEach((pair) => {{
        if (!pair.querySelector(".line")) pair.remove();
      }});
      listStale = true;
      if (msg.side === "cls") copySet.clear();
      else nums.forEach((n) => copySet.delete(String(n)));
      if (copyAnchor && !copySet.has(copyAnchor)) copyAnchor = "";
      paintCopyPicks();
      const left = document.querySelectorAll('.line[data-side="heard"]').length;
      paintHistCount(left ? ("Histórico — " + left + " frase(s) nesta sessão.") : "");
      applyView();
      paintSuggest();
    }}
    else if (msg.type === "view") {{
      if (Array.isArray(msg.nums)) applyFavorites(msg.nums);
      setView(msg.mode || "all");
    }}
    else if (msg.type === "favorites") applyFavorites(msg.nums || []);
    else if (msg.type === "scroll") jumpColumns(msg.edge === "top" ? "top" : "bottom");
    else if (msg.type === "pair") paintPair(msg);
    else if (msg.type === "edit") openServerEdit(msg);
    else if (msg.type === "comment") openServerComment(msg);
    else if (msg.type === "note") addNote(msg.n, msg.id, msg.text);
    else if (msg.type === "note-del") dropNote(msg.id);
    else if (msg.type === "ask") openAsk(msg);
    else if (msg.type === "synonym") openDict(msg);
    else if (msg.type === "export") paintExport(msg);
    else if (msg.type === "download") saveMarkdown(msg);
    else if (msg.type === "notice") paintNotice(msg.text || "");
    else if (msg.type === "coach" || msg.type === "coach_tradeoffs" || msg.type === "coach_error") paintCoach(msg);
  }};
  ws.onclose = () => {{
    if (gen !== wsGen) return;
    const n = document.getElementById("notice");
    if (n) {{
      n.dataset.link = "1";
      n.textContent = wsTries >= 5
        ? "Sem ligação com o LiveLingo. Se o aplicativo fechou, abra de novo."
        : "Ligação caiu. A religar…";
    }}
    const wait = Math.min(8000, 500 * Math.pow(2, Math.min(wsTries, 4)));
    wsTries += 1;
    setTimeout(connect, wait);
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
function sendComment(n, text) {{
  if (COACH || !ws || ws.readyState !== 1) return;
  ws.send(JSON.stringify({{comment: n, text}}));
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
  const next = mode === "fav" ? "fav" : "all";
  const entered = next === "fav" && viewMode !== "fav";
  viewMode = next;
  const hist = document.getElementById("hist");
  const favb = document.getElementById("fav-btn");
  if (hist) hist.classList.toggle("on", viewMode === "all");
  if (favb) favb.classList.toggle("on", viewMode === "fav");
  applyView();
  if (entered) {{
    const input = document.getElementById("fav-search");
    if (input) input.focus();
  }}
}}
function lineBody(el) {{
  return el ? (el.dataset.text || "") : "";
}}
function applyView() {{
  const fav = viewMode === "fav";
  document.body.classList.toggle("view-fav", fav);
  const row = document.getElementById("fav-search-row");
  if (row) row.hidden = !fav;
  const input = document.getElementById("fav-search");
  const query = fav && input ? (input.value || "") : "";
  const filtering = fav && foldSearch(query).trim().length > 0;
  document.body.classList.toggle("fav-both", filtering);
  const keep = new Set();
  if (fav) {{
    document.querySelectorAll('.line[data-side="heard"]').forEach((el) => {{
      if (!favSet.has(el.dataset.n)) return;
      const other = document.querySelector('.line[data-side="translated"][data-n="' + CSS.escape(el.dataset.n) + '"]');
      if (favoriteHit(query, lineBody(el), lineBody(other))) keep.add(el.dataset.n);
    }});
  }}
  let shown = 0;
  document.querySelectorAll(".line").forEach((el) => {{
    let show = !fav || favSet.has(el.dataset.n);
    if (show && filtering && !keep.has(el.dataset.n)) show = false;
    el.hidden = !show;
    if (show && el.dataset.side === "heard") shown += 1;
  }});
  document.querySelectorAll(".pair").forEach((pair) => {{
    const src = pair.querySelector('.line[data-side="heard"]');
    pair.hidden = !!(src && src.hidden);
  }});
  const empty = document.getElementById("fav-empty");
  if (empty) empty.hidden = !(filtering && shown === 0);
  document.body.classList.toggle("has-fav", shown > 0);
  alignPairHeights();
  syncColumnScroll();
}}
function langName(code) {{
  const key = String(code || "").toLowerCase();
  return LANG_NAME[key] || String(code || "").toUpperCase();
}}
const PIPE = ["mic", "stt", "translate", "tts", "play"];
let pipeStage = "idle";
let pipeSince = 0;
let pipeSound = true;
const pipeSamples = {{ mic: [], stt: [], translate: [], tts: [], play: [] }};
function normalizeStage(stage) {{
  const raw = String(stage || "idle").toLowerCase();
  if (raw === "trad" || raw === "tr" || raw === "translating") return "translate";
  if (raw === "listen" || raw === "listening" || raw === "vad" || raw === "hearing") return "mic";
  if (raw === "cable" || raw === "out" || raw === "playback" || raw === "playing" || raw === "ready") return "play";
  if (raw === "done" || raw === "ready_text" || raw === "complete") return "idle";
  if (PIPE.indexOf(raw) < 0 && raw !== "idle") return "idle";
  return raw;
}}
function rememberPipe() {{
  if (!pipeSince || pipeStage === "idle") return;
  const sec = (Date.now() - pipeSince) / 1000;
  if (sec < 0.2 || sec > 180) return;
  const bag = pipeSamples[pipeStage];
  if (!bag) return;
  bag.push(sec);
  if (bag.length > 5) bag.shift();
}}
function noteStage(stage, sound) {{
  if (typeof sound === "boolean") pipeSound = sound;
  let next = normalizeStage(stage);
  if (!pipeSound && (next === "tts" || next === "play")) next = "idle";
  const changed = next !== pipeStage;
  if (changed) rememberPipe();
  pipeStage = next;
  if (next === "idle") pipeSince = 0;
  else if (changed) pipeSince = Date.now();
  paintPipe();
}}
function paintPipe() {{
  const bar = document.getElementById("pipe");
  if (!bar) return;
  bar.classList.toggle("nosound", !pipeSound);
  const active = PIPE.indexOf(pipeStage);
  bar.querySelectorAll("[data-step]").forEach((el) => {{
    const key = el.getAttribute("data-step");
    const i = PIPE.indexOf(key);
    const skipped = !pipeSound && (key === "tts" || key === "play");
    el.classList.toggle("skip", skipped);
    el.classList.toggle("on", !skipped && i === active);
    el.classList.toggle("done", !skipped && active >= 0 && i < active);
  }});
  const time = document.getElementById("pipe-time");
  if (!time) return;
  if (active < 0) {{
    time.textContent = "";
    return;
  }}
  const elapsed = Math.max(0, Math.round((Date.now() - pipeSince) / 1000));
  const samples = pipeSamples[pipeStage] || [];
  let text = elapsed + "s";
  if (samples.length) {{
    const avg = Math.max(1, Math.round(samples.reduce((sum, n) => sum + n, 0) / samples.length));
    text += " · cerca de " + avg + "s";
  }}
  time.textContent = text;
}}
setInterval(() => {{ if (pipeStage !== "idle") paintPipe(); }}, 1000);
const FLAG = {{
  pt: '<svg viewBox="0 0 18 12" aria-hidden="true"><rect width="18" height="12" fill="#009b3a"/><polygon points="9,1.15 16.35,6 9,10.85 1.65,6" fill="#ffdf00"/><circle cx="9" cy="6" r="2.15" fill="#002776"/></svg>',
  en: '<svg viewBox="0 0 18 12" aria-hidden="true"><rect width="18" height="12" fill="#b22234"/><rect y="1.71" width="18" height="1.72" fill="#fff"/><rect y="5.14" width="18" height="1.72" fill="#fff"/><rect y="8.57" width="18" height="1.72" fill="#fff"/><rect width="7.6" height="6.86" fill="#3c3b6e"/><g fill="#fff"><circle cx="1.7" cy="1.35" r="0.36"/><circle cx="3.5" cy="1.35" r="0.36"/><circle cx="5.3" cy="1.35" r="0.36"/><circle cx="2.6" cy="2.55" r="0.36"/><circle cx="4.4" cy="2.55" r="0.36"/><circle cx="1.7" cy="3.75" r="0.36"/><circle cx="3.5" cy="3.75" r="0.36"/><circle cx="5.3" cy="3.75" r="0.36"/><circle cx="2.6" cy="4.95" r="0.36"/><circle cx="4.4" cy="4.95" r="0.36"/></g></svg>',
  es: '<svg viewBox="0 0 18 12" aria-hidden="true"><rect width="18" height="12" fill="#c60b1e"/><rect y="3" width="18" height="6" fill="#ffc400"/></svg>',
  fr: '<svg viewBox="0 0 18 12" aria-hidden="true"><rect width="6" height="12" fill="#0055a4"/><rect x="6" width="6" height="12" fill="#fff"/><rect x="12" width="6" height="12" fill="#ef4135"/></svg>',
  de: '<svg viewBox="0 0 18 12" aria-hidden="true"><rect width="18" height="4" fill="#000"/><rect y="4" width="18" height="4" fill="#dd0000"/><rect y="8" width="18" height="4" fill="#ffce00"/></svg>',
  it: '<svg viewBox="0 0 18 12" aria-hidden="true"><rect width="6" height="12" fill="#009246"/><rect x="6" width="6" height="12" fill="#fff"/><rect x="12" width="6" height="12" fill="#ce2b37"/></svg>',
  zh: '<svg viewBox="0 0 18 12" aria-hidden="true"><rect width="18" height="12" fill="#de2910"/><polygon points="3.7,1.7 4.25,3.25 5.9,3.25 4.55,4.2 5.05,5.8 3.7,4.85 2.35,5.8 2.85,4.2 1.5,3.25 3.15,3.25" fill="#ffde00"/></svg>',
  ja: '<svg viewBox="0 0 18 12" aria-hidden="true"><rect width="18" height="12" fill="#fff"/><circle cx="9" cy="6" r="2.65" fill="#bc002d"/></svg>'
}};
function paintFlag(id, code) {{
  const el = document.getElementById(id);
  if (!el) return;
  const key = String(code || "").toLowerCase().slice(0, 2);
  if (el.dataset.code === key) return;
  el.dataset.code = key;
  el.innerHTML = FLAG[key] || "";
  el.hidden = !FLAG[key];
}}
function paintStatus(s) {{
  const pair = document.getElementById("pair");
  const mic = document.getElementById("mic");
  const dot = document.getElementById("dot");
  const listen = document.getElementById("listen");
  const src = (s.source || "").toUpperCase();
  const tgt = (s.target || "").toUpperCase();
  if (tgt) pageTarget = tgt;
  const srcEl = document.getElementById("src-lang");
  const tgtEl = document.getElementById("tgt-lang");
  const box = document.getElementById("lang-switch");
  const label = src + "→" + tgt;
  if (srcEl) srcEl.textContent = src || "—";
  if (tgtEl) tgtEl.textContent = tgt || "—";
  paintFlag("src-flag", s.source);
  paintFlag("tgt-flag", s.target);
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
  const stackTitle = document.getElementById("stack-title");
  if (heardTitle) heardTitle.textContent = langName(s.source);
  if (enTitle) enTitle.textContent = langName(s.target);
  if (tabHeard) tabHeard.textContent = langName(s.source);
  if (tabEn) tabEn.textContent = langName(s.target);
  if (stackTitle) stackTitle.textContent = langName(s.source) + " · " + langName(s.target);
  if (mic) {{
    const hear = s.speaking ? "ouvindo" : (s.listen ? "escuta on" : (s.mic === "muted" ? "mudo" : "escuta off"));
    const sound = s.sound ? "som on" : "som off";
    mic.textContent = hear + " · " + sound;
  }}
  pipeSound = !!s.sound;
  paintPipe();
  if (dot) dot.className = "dot" + (s.listen || s.speaking ? " live" : "");
  if (listen) {{
    listen.classList.toggle("on", !!s.listen);
    listen.classList.toggle("hot", !!s.listen && !!s.speaking);
    const label = document.getElementById("listen-label");
    if (label) label.textContent = s.listen ? "Escutando" : "Escuta";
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
function alignPairHeights() {{
  // Clearing minHeight shrinks the list and the browser clamps scrollTop.
  // Putting the height back does not undo that clamp, so r / r999 would jump.
  const saved = rememberColumnScroll();
  try {{
    if (stacked) {{
      document.querySelectorAll(".line").forEach((el) => {{
        if (el.style.minHeight) el.style.minHeight = "";
      }});
      return;
    }}
    const heard = document.getElementById("heard");
    const translated = document.getElementById("translated");
    if (!heard || !translated) return;
    const mates = new Map();
    translated.querySelectorAll(".line").forEach((el) => mates.set(el.dataset.n, el));
    const pairs = [];
    heard.querySelectorAll(".line").forEach((src) => {{
      const tgt = mates.get(src.dataset.n);
      if (!tgt) return;
      if (src.style.minHeight) src.style.minHeight = "";
      if (tgt.style.minHeight) tgt.style.minHeight = "";
      pairs.push([src, tgt]);
    }});
    if (!pairs.length) return;
    // One layout for the whole session. Writing minHeight inside the read
    // forces a new layout on every phrase and freezes a long meeting.
    void heard.offsetHeight;
    const heights = [];
    pairs.forEach(([src, tgt]) => {{
      if (src.hidden || tgt.hidden) {{
        heights.push(0);
        return;
      }}
      heights.push(Math.max(src.offsetHeight, tgt.offsetHeight));
    }});
    pairs.forEach(([src, tgt], i) => {{
      const h = heights[i];
      if (!h) return;
      const px = h + "px";
      src.style.minHeight = px;
      tgt.style.minHeight = px;
    }});
  }} finally {{
    restoreColumnScroll(saved);
  }}
}}
let scrollLock = false;
function rememberColumnScroll() {{
  const saved = [];
  ["heard", "translated", "stack"].forEach((id) => {{
    const el = document.getElementById(id);
    if (el) saved.push([el, el.scrollTop]);
  }});
  return saved;
}}
function restoreColumnScroll(saved) {{
  scrollLock = true;
  (saved || []).forEach(([el, top]) => {{
    if (el.scrollTop !== top) el.scrollTop = top;
  }});
  scrollLock = false;
}}
function syncColumnScroll(from) {{
  if (stacked || scrollLock) return;
  const heard = document.getElementById("heard");
  const translated = document.getElementById("translated");
  if (!heard || !translated) return;
  const src = from === translated ? translated : heard;
  const dst = src === heard ? translated : heard;
  if (dst.scrollTop === src.scrollTop) return;
  scrollLock = true;
  dst.scrollTop = src.scrollTop;
  scrollLock = false;
}}
function bindColumnScroll() {{
  const heard = document.getElementById("heard");
  const translated = document.getElementById("translated");
  if (!heard || !translated || heard.dataset.sync === "1") return;
  heard.dataset.sync = "1";
  heard.addEventListener("scroll", () => syncColumnScroll(heard));
  translated.addEventListener("scroll", () => syncColumnScroll(translated));
}}
function alignMate(line) {{
  if (stacked) return;
  const n = line && line.dataset.n;
  if (!n) return;
  const from = line.closest("#heard, #translated");
  if (!from) return;
  const otherId = from.id === "heard" ? "translated" : "heard";
  const other = document.getElementById(otherId);
  if (!other) return;
  const mate = other.querySelector('.line[data-n="' + CSS.escape(n) + '"]');
  if (!mate || mate.hidden) return;
  const opened = other.clientHeight === 0;
  if (opened) showPane(otherId === "heard" ? "heard" : "en");
  const viewTop = opened ? 0 : (line.offsetTop - from.scrollTop);
  const max = Math.max(0, other.scrollHeight - other.clientHeight);
  other.scrollTop = Math.max(0, Math.min(max, mate.offsetTop - viewTop));
}}
function lineSelector(side, n) {{
  return '.line[data-side="' + side + '"][data-n="' + CSS.escape(String(n)) + '"]';
}}
function upsertLine(parent, n, side, text, panel, batch) {{
  const key = String(n);
  const caption = panel === "lc";
  const sel = lineSelector(side, key);
  let el = batch ? null : document.querySelector(sel);
  if (!el && parent && parent.querySelector) el = parent.querySelector(sel);
  if (!el) {{
    el = document.createElement("p");
    el.className = batch ? "line settled" : "line";
    el.dataset.n = key;
    el.dataset.side = side;
    parent.appendChild(el);
  }}
  el.classList.toggle("lc", caption);
  el.setAttribute("aria-roledescription", caption ? "legenda" : "fala");
  el.replaceChildren();
  const num = document.createElement("span");
  num.className = "num";
  num.textContent = key;
  el.appendChild(num);
  el.appendChild(document.createTextNode(text || "—"));
  el.dataset.text = text || "";
  if (side === "translated") {{
    num.title = "Marcar para copiar";
    num.setAttribute("role", "checkbox");
    num.setAttribute("aria-checked", copySet.has(key) ? "true" : "false");
    const copy = document.createElement("button");
    copy.type = "button";
    copy.className = "copy" + (copySet.has(key) ? " on" : "");
    copy.dataset.act = "copy";
    copy.dataset.n = key;
    copy.setAttribute("aria-label", "Copiar frase");
    copy.appendChild(copyIcon());
    el.appendChild(copy);
    el.classList.toggle("picked", copySet.has(key));
  }}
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
  fillNotes(el, notesByN.get(key) || []);
  if (!batch && stacked) placeOne(key);
  return el;
}}
function copyIcon() {{
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("width", "16");
  svg.setAttribute("height", "16");
  svg.setAttribute("aria-hidden", "true");
  const front = document.createElementNS("http://www.w3.org/2000/svg", "rect");
  front.setAttribute("x", "8");
  front.setAttribute("y", "7.5");
  front.setAttribute("width", "11");
  front.setAttribute("height", "12.5");
  front.setAttribute("rx", "1.6");
  front.setAttribute("fill", "none");
  front.setAttribute("stroke", "currentColor");
  front.setAttribute("stroke-width", "1.8");
  const back = document.createElementNS("http://www.w3.org/2000/svg", "path");
  back.setAttribute("d", "M6.2 16.2H4.8V4.2h9.4V6.6");
  back.setAttribute("fill", "none");
  back.setAttribute("stroke", "currentColor");
  back.setAttribute("stroke-width", "1.8");
  back.setAttribute("stroke-linejoin", "round");
  svg.appendChild(back);
  svg.appendChild(front);
  return svg;
}}
function visibleTargetLines() {{
  return Array.from(document.querySelectorAll('.line[data-side="translated"]')).filter((el) => !el.hidden);
}}
function paintCopyPicks() {{
  const many = copySet.size > 1;
  document.querySelectorAll('.line[data-side="translated"]').forEach((el) => {{
    const on = copySet.has(el.dataset.n);
    el.classList.toggle("picked", on);
    const num = el.querySelector(":scope > .num");
    if (num) num.setAttribute("aria-checked", on ? "true" : "false");
    const btn = el.querySelector(":scope > .copy");
    if (!btn) return;
    btn.classList.toggle("on", on);
    btn.setAttribute("aria-label", on && many ? ("Copiar " + copySet.size + " frases") : "Copiar frase");
  }});
}}
function pickTargetLine(n, shift) {{
  const key = String(n);
  const ids = visibleTargetLines().map((el) => el.dataset.n);
  const anchor = ids.indexOf(copyAnchor);
  const here = ids.indexOf(key);
  if (shift && anchor >= 0 && here >= 0) {{
    copySet.clear();
    const lo = Math.min(anchor, here);
    const hi = Math.max(anchor, here);
    for (let i = lo; i <= hi; i++) copySet.add(ids[i]);
  }} else if (copySet.has(key)) {{
    copySet.delete(key);
    copyAnchor = key;
  }} else {{
    copySet.add(key);
    copyAnchor = key;
  }}
  paintCopyPicks();
  if (!copySet.size) paintNotice("Seleção de cópia desfeita.");
  else if (copySet.size === 1) paintNotice("Frase marcada. O ícone copia esta frase.");
  else paintNotice(copySet.size + " frases marcadas. O ícone copia todas.");
}}
function phrasesForCopy(n) {{
  const key = String(n);
  const usable = (el) => {{
    const text = el && el.dataset.text ? el.dataset.text : "";
    return text && text !== "—";
  }};
  if (copySet.size > 1 && copySet.has(key)) {{
    return visibleTargetLines().filter((el) => copySet.has(el.dataset.n) && usable(el)).map((el) => el.dataset.text);
  }}
  const one = document.querySelector(lineSelector("translated", key));
  return usable(one) ? [one.dataset.text] : [];
}}
function writeClipboardFallback(text) {{
  const area = document.createElement("textarea");
  area.value = text;
  area.setAttribute("readonly", "");
  area.style.position = "fixed";
  area.style.top = "0";
  area.style.left = "0";
  area.style.opacity = "0";
  document.body.appendChild(area);
  area.focus();
  area.select();
  let ok = false;
  try {{ ok = document.execCommand("copy"); }} catch (e) {{ ok = false; }}
  area.remove();
  return ok;
}}
function writeClipboard(text) {{
  const clip = navigator.clipboard;
  if (clip && clip.writeText) {{
    return clip.writeText(text).then(() => true, () => writeClipboardFallback(text));
  }}
  return Promise.resolve(writeClipboardFallback(text));
}}
function copyTargetPhrase(n) {{
  const parts = phrasesForCopy(n);
  if (!parts.length) {{
    paintNotice("Nada para copiar.");
    return;
  }}
  writeClipboard(parts.join("\\n\\n")).then((ok) => {{
    if (!ok) {{
      paintNotice("Não foi possível copiar.");
      return;
    }}
    paintNotice(parts.length === 1 ? "Frase copiada." : (parts.length + " frases copiadas."));
  }});
}}
let notesByN = new Map();
function rememberNotes(n, notes) {{
  const key = String(n);
  const clean = [];
  (notes || []).forEach((item) => {{
    const id = item && item.id != null ? String(item.id) : "";
    const text = item && item.text ? String(item.text) : "";
    if (!id || !text) return;
    clean.push({{ id: id, text: text }});
  }});
  if (clean.length) notesByN.set(key, clean);
  else notesByN.delete(key);
}}
function fillNotes(el, list) {{
  let box = el.querySelector(":scope > .notes");
  if (!list.length) {{
    if (box) box.remove();
    return;
  }}
  if (!box) {{
    box = document.createElement("span");
    box.className = "notes";
    el.appendChild(box);
  }}
  box.replaceChildren();
  list.forEach((item) => {{
    const row = document.createElement("span");
    row.className = "note";
    row.dataset.id = item.id;
    const nid = document.createElement("span");
    nid.className = "nid";
    nid.textContent = "#" + item.id;
    row.appendChild(nid);
    row.appendChild(document.createTextNode(item.text));
    box.appendChild(row);
  }});
}}
function paintNotes(n) {{
  const key = String(n);
  const list = notesByN.get(key) || [];
  document.querySelectorAll('.line[data-n="' + CSS.escape(key) + '"]').forEach((el) => {{
    fillNotes(el, list);
  }});
  alignPairHeights();
}}
function addNote(n, id, text) {{
  const key = String(n);
  const sid = id == null ? "" : String(id);
  const body = text ? String(text) : "";
  if (!key || !sid || !body) return;
  const list = (notesByN.get(key) || []).slice();
  if (!list.some((item) => item.id === sid)) list.push({{ id: sid, text: body }});
  notesByN.set(key, list);
  paintNotes(key);
}}
function dropNote(id) {{
  const sid = id == null ? "" : String(id);
  if (!sid) return;
  notesByN.forEach((list, key) => {{
    const next = list.filter((item) => item.id !== sid);
    if (next.length) notesByN.set(key, next);
    else notesByN.delete(key);
    paintNotes(key);
  }});
}}
let stickQueued = false;
function newestLine(el) {{
  const lines = el.querySelectorAll(".line");
  for (let i = lines.length - 1; i >= 0; i--) {{
    if (!lines[i].hidden) return lines[i];
  }}
  return null;
}}
function tailScrollTop(offsetTop, offsetHeight, scrollHeight, clientHeight) {{
  if (clientHeight <= 0) return scrollHeight;
  // A phrase taller than the pane is read from its first line.
  if (offsetHeight >= clientHeight) return offsetTop;
  return Math.max(0, scrollHeight - clientHeight);
}}
function offsetInScroller(node, scroller) {{
  let top = 0;
  let el = node;
  while (el && el !== scroller) {{
    top += el.offsetTop;
    const next = el.offsetParent;
    if (!next || !scroller.contains(next)) break;
    el = next;
  }}
  return top;
}}
function stickOne(el) {{
  const last = newestLine(el);
  if (!last) {{
    el.scrollTop = el.scrollHeight;
    return;
  }}
  el.scrollTop = tailScrollTop(
    offsetInScroller(last, el), last.offsetHeight, el.scrollHeight, el.clientHeight
  );
}}
function scrollBoxes() {{
  const ids = stacked ? ["stack"] : ["heard", "translated"];
  return ids.map((id) => document.getElementById(id)).filter(Boolean);
}}
function stickToTail() {{
  if (!autoScroll || !followTail) return;
  alignPairHeights();
  scrollBoxes().forEach(stickOne);
  if (stickQueued) return;
  stickQueued = true;
  requestAnimationFrame(() => {{
    requestAnimationFrame(() => {{
      stickQueued = false;
      if (!autoScroll || !followTail) return;
      scrollBoxes().forEach(stickOne);
    }});
  }});
}}
function followListen() {{
  pinned = false;
  followTail = true;
  stickToTail();
}}
let goAt = 0;
function sendGo() {{
  const now = Date.now();
  if (now - goAt < 350) return;
  goAt = now;
  followListen();
  send("go");
}}
function paintPair(msg, batch, heardParent, translatedParent) {{
  const heard = heardParent || document.getElementById("heard");
  const translated = translatedParent || document.getElementById("translated");
  if (!heard || !translated || !msg) return;
  const n = msg.n == null ? "" : String(msg.n);
  if (!n) return;
  const panel = msg.panel === "lc" ? "lc" : "voz";
  upsertLine(heard, n, "heard", msg.heard || "", panel, !!batch);
  upsertLine(translated, n, "translated", msg.translated || "", panel, !!batch);
  if (batch) return;
  if (!pinned) markSelected(n);
  else markSelected(selectedN);
  applyView();
  stickToTail();
  paintSuggest();
}}
function paintHistory(pairs) {{
  document.querySelectorAll(".pair").forEach((el) => el.remove());
  document.querySelectorAll(".line").forEach((el) => el.remove());
  const heard = document.getElementById("heard");
  const translated = document.getElementById("translated");
  if (!heard || !translated) return;
  const heardEmpty = heard.querySelector(":scope > .empty");
  const translatedEmpty = translated.querySelector(":scope > .empty");
  if (heardEmpty) heardEmpty.remove();
  if (translatedEmpty) translatedEmpty.remove();
  const heardFrag = document.createDocumentFragment();
  const translatedFrag = document.createDocumentFragment();
  if (heardEmpty) heardFrag.appendChild(heardEmpty);
  if (translatedEmpty) translatedFrag.appendChild(translatedEmpty);
  (pairs || []).forEach((pair) => paintPair(pair, true, heardFrag, translatedFrag));
  heard.replaceChildren(heardFrag);
  translated.replaceChildren(translatedFrag);
  if (stacked) gatherStack();
}}
function linesOnScreen() {{
  return !!document.querySelector(".line");
}}
function bareListCommand(text) {{
  let raw = (text || "").trim();
  if (raw.length >= 2 && raw.charAt(0) === "[" && raw.charAt(raw.length - 1) === "]") {{
    raw = raw.slice(1, -1).trim();
  }}
  const low = raw.toLowerCase();
  if (low === "l" || low === "fav") return low;
  return "";
}}
function showSavedList(mode) {{
  const fav = mode === "fav";
  if (!listStale && linesOnScreen()) {{
    if (!fav) followTail = true;
    setView(fav ? "fav" : "all");
    if (fav && favSet.size === 0) paintNotice("Nenhuma frase favorita nesta sessão.");
    if (!fav) {{
      const count = document.querySelectorAll('.line[data-side="heard"]').length;
      paintHistCount("Histórico — " + count + " frase(s) nesta sessão.");
    }}
    stickToTail();
    return;
  }}
  if (fav) send("fav");
  else send("l");
}}
function toggleAutoScroll() {{
  autoScroll = !autoScroll;
  if (autoScroll) {{
    followTail = true;
    stickToTail();
    paintNotice("Rolagem automática ligada.");
    return;
  }}
  paintNotice("Rolagem automática desligada.");
}}
let stacked = false;
function currentLayout() {{
  try {{
    return localStorage.getItem("livelingo-layout") === "stack" ? "stack" : "columns";
  }} catch (e) {{
    return "columns";
  }}
}}
function rememberLayout(mode) {{
  try {{ localStorage.setItem("livelingo-layout", mode); }} catch (e) {{}}
}}
function lineNum(el) {{
  const n = parseInt(el && el.dataset ? el.dataset.n : "", 10);
  return Number.isFinite(n) ? n : 0;
}}
function linesBySide(side) {{
  return Array.from(document.querySelectorAll('.line[data-side="' + side + '"]'))
    .sort((a, b) => lineNum(a) - lineNum(b));
}}
function placeOne(n) {{
  if (!stacked) return;
  const stack = document.getElementById("stack");
  if (!stack) return;
  const key = String(n);
  const src = document.querySelector(lineSelector("heard", key));
  const tgt = document.querySelector(lineSelector("translated", key));
  if (!src && !tgt) return;
  let pair = stack.querySelector('.pair[data-n="' + CSS.escape(key) + '"]');
  if (!pair) {{
    pair = document.createElement("article");
    pair.className = "pair";
    pair.dataset.n = key;
    stack.appendChild(pair);
  }}
  const caption = (src && src.classList.contains("lc")) || (tgt && tgt.classList.contains("lc"));
  pair.classList.toggle("lc", !!caption);
  if (src) pair.appendChild(src);
  if (tgt) pair.appendChild(tgt);
}}
function gatherStack() {{
  linesBySide("heard").forEach((src) => placeOne(src.dataset.n));
  linesBySide("translated").forEach((tgt) => placeOne(tgt.dataset.n));
  const stack = document.getElementById("stack");
  if (!stack) return;
  Array.from(stack.querySelectorAll(".pair"))
    .sort((a, b) => lineNum(a) - lineNum(b))
    .forEach((pair) => stack.appendChild(pair));
}}
function scatterColumns() {{
  const heard = document.getElementById("heard");
  const translated = document.getElementById("translated");
  if (!heard || !translated) return;
  linesBySide("heard").forEach((el) => heard.appendChild(el));
  linesBySide("translated").forEach((el) => translated.appendChild(el));
  document.querySelectorAll("#stack .pair").forEach((pair) => pair.remove());
}}
function applyLayout(mode, announce) {{
  const next = mode === "stack" ? "stack" : "columns";
  stacked = next === "stack";
  document.body.classList.toggle("layout-stack", stacked);
  const stackCol = document.getElementById("stack-col");
  if (stackCol) stackCol.hidden = !stacked;
  if (stacked) gatherStack();
  else scatterColumns();
  rememberLayout(next);
  const layoutBtn = document.getElementById("layout-btn");
  if (layoutBtn) {{
    layoutBtn.classList.toggle("on", stacked);
    layoutBtn.setAttribute("aria-pressed", stacked ? "true" : "false");
  }}
  applyView();
  alignPairHeights();
  stickToTail();
  if (!(autoScroll && followTail)) syncColumnScroll();
  if (announce) paintNotice(stacked ? "Lista empilhada." : "Duas colunas.");
}}
function toggleLayout() {{
  applyLayout(stacked ? "columns" : "stack", true);
}}
function bareReplay(text) {{
  let raw = (text || "").trim();
  if (raw.length >= 2 && raw.charAt(0) === "[" && raw.charAt(raw.length - 1) === "]") {{
    raw = raw.slice(1, -1).trim();
  }}
  return /^r(?:s)?\\d*$/i.test(raw);
}}
function bareLayout(text) {{
  let raw = (text || "").trim();
  if (raw.length >= 2 && raw.charAt(0) === "[" && raw.charAt(raw.length - 1) === "]") {{
    raw = raw.slice(1, -1).trim();
  }}
  return raw.toLowerCase() === "z";
}}
function bareAutoScroll(text) {{
  let raw = (text || "").trim();
  if (raw.length >= 2 && raw.charAt(0) === "[" && raw.charAt(raw.length - 1) === "]") {{
    raw = raw.slice(1, -1).trim();
  }}
  return raw.toLowerCase() === "f5";
}}
function jumpColumns(edge) {{
  const top = edge === "top";
  if (top) followTail = false;
  else if (autoScroll) followTail = true;
  scrollBoxes().forEach((el) => {{
    el.scrollTop = top ? 0 : el.scrollHeight;
  }});
}}
function heardPhrases() {{
  const lines = [];
  document.querySelectorAll('.line[data-side="heard"]').forEach((el) => {{
    lines.push(el.dataset.heard || "");
  }});
  return lines;
}}
function setSuggestOpen(open) {{
  const row = document.getElementById("suggest-row");
  const box = document.getElementById("suggest");
  if (row) row.hidden = !open;
  if (box) box.hidden = !open;
}}
function paintSuggest() {{
  const box = document.getElementById("suggest");
  const input = document.getElementById("cmd");
  if (!box || !input) return;
  if (editing || commenting || askingTarget || askingSynonym || askingExport || suggestHold) {{
    box.replaceChildren();
    setSuggestOpen(false);
    return;
  }}
  const words = enewSuggestions(input.value || "", heardPhrases(), archiveWords);
  box.replaceChildren();
  if (!words.length) {{
    setSuggestOpen(false);
    return;
  }}
  if (suggestIndex >= words.length) suggestIndex = 0;
  words.forEach((word, i) => {{
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "chip" + (i === suggestIndex ? " on" : "");
    chip.setAttribute("data-act", "suggest");
    chip.setAttribute("data-word", word);
    chip.setAttribute("role", "option");
    chip.setAttribute("aria-selected", i === suggestIndex ? "true" : "false");
    chip.textContent = word;
    box.appendChild(chip);
  }});
  setSuggestOpen(true);
}}
function moveSuggest(delta) {{
  const box = document.getElementById("suggest");
  if (!box) return;
  const chips = box.querySelectorAll("[data-act='suggest']");
  if (!chips.length) return;
  suggestIndex = (suggestIndex + delta + chips.length) % chips.length;
  chips.forEach((chip, i) => {{
    const on = i === suggestIndex;
    chip.classList.toggle("on", on);
    chip.setAttribute("aria-selected", on ? "true" : "false");
  }});
  const current = chips[suggestIndex];
  if (current && current.scrollIntoView) {{
    current.scrollIntoView({{ block: "nearest", inline: "nearest" }});
  }}
}}
function acceptSuggest(word) {{
  const input = document.getElementById("cmd");
  if (!input || !word) return;
  suggestHold = false;
  suggestIndex = 0;
  input.value = enewApply(input.value || "", word);
  const end = input.value.length;
  input.focus();
  try {{ input.setSelectionRange(end, end); }} catch (e) {{}}
  paintSuggest();
}}
function loadCmdHistory() {{
  cmdHistory = [];
  cmdHistoryI = -1;
  cmdDraft = "";
  try {{
    const raw = localStorage.getItem(CMD_HISTORY_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    if (!Array.isArray(parsed)) return;
    parsed.forEach((row) => {{
      if (typeof row === "string") cmdHistory = pushCmdHistory(cmdHistory, row);
    }});
  }} catch (e) {{
    cmdHistory = [];
  }}
}}
function storeCmdHistory() {{
  try {{
    localStorage.setItem(CMD_HISTORY_KEY, JSON.stringify(cmdHistory.slice(-CMD_HISTORY_MAX)));
  }} catch (e) {{}}
}}
function rememberCommand(value) {{
  const next = pushCmdHistory(cmdHistory, value);
  const grew = next.length !== cmdHistory.length;
  cmdHistory = next;
  cmdHistoryI = -1;
  cmdDraft = "";
  if (grew) storeCmdHistory();
}}
function applyHistoryStep(direction) {{
  const input = document.getElementById("cmd");
  if (!input) return;
  const step = stepCmdHistory(cmdHistory, cmdHistoryI, cmdDraft, input.value || "", direction);
  cmdHistoryI = step.index;
  cmdDraft = step.draft;
  if (!step.changed) return;
  input.value = step.value;
  const end = input.value.length;
  try {{ input.setSelectionRange(end, end); }} catch (e) {{}}
  suggestHold = true;
  suggestIndex = 0;
  paintSuggest();
}}
function openTargetAsk(msg) {{
  const input = document.getElementById("cmd");
  if (!input) return;
  askingTarget = true;
  const current = String((msg && msg.current) || pageTarget || "EN").toUpperCase();
  pageTarget = current;
  const list = (msg && Array.isArray(msg.codes) && msg.codes.length) ? msg.codes : (LANG_CODES || []);
  const codes = list.map((code) => String(code).toUpperCase()).join(", ") || "EN, PT, ES, FR, DE, IT, ZH, JA";
  input.dataset.mode = "target";
  input.value = "";
  input.placeholder = "ES, EN, FR…";
  input.focus();
  paintNotice((msg && msg.text) || ("Idioma destino atual: " + current + ". Códigos: " + codes));
  suggestHold = true;
  suggestIndex = 0;
  paintSuggest();
}}
function cancelTargetAsk() {{
  askingTarget = false;
  const input = document.getElementById("cmd");
  if (input) {{
    input.value = "";
    if (input.dataset.mode === "target") input.dataset.mode = "";
    input.placeholder = CMD_HINT;
  }}
  suggestHold = false;
  suggestIndex = 0;
  paintSuggest();
  paintNotice("Idioma destino inalterado.");
}}
function commandReady() {{
  return !editing && !commenting && !askingTarget && !askingSynonym && !askingExport;
}}
function clearPromptModes() {{
  askingTarget = false;
  askingSynonym = false;
  askingExport = false;
  const input = document.getElementById("cmd");
  if (!input) return;
  if (input.dataset.mode === "target" || input.dataset.mode === "synonym" || input.dataset.mode === "export") {{
    input.dataset.mode = "";
    input.placeholder = CMD_HINT;
  }}
}}
function openAsk(msg) {{
  const kind = msg && msg.kind;
  if (kind === "synonym") openSynonymAsk(msg);
  else if (kind === "export") openExportAsk(msg);
  else openTargetAsk(msg);
}}
function openSynonymAsk(msg) {{
  const input = document.getElementById("cmd");
  if (!input) return;
  clearEdit();
  clearComment();
  clearPromptModes();
  askingSynonym = true;
  input.dataset.mode = "synonym";
  input.value = "";
  input.placeholder = "palavra em inglês";
  input.focus();
  paintNotice((msg && msg.text) || "Digite a palavra em inglês e pressione Enter.");
  suggestHold = true;
  suggestIndex = 0;
  paintSuggest();
}}
function openExportAsk(msg) {{
  const input = document.getElementById("cmd");
  if (!input) return;
  clearEdit();
  clearComment();
  clearPromptModes();
  askingExport = true;
  input.dataset.mode = "export";
  input.value = "";
  input.placeholder = "título do arquivo";
  input.focus();
  paintNotice((msg && msg.text) || "Digite o título do arquivo e pressione Enter.");
  suggestHold = true;
  suggestIndex = 0;
  paintSuggest();
}}
function appendRich(parent, line) {{
  const re = /\\*\\*(.+?)\\*\\*/g;
  let last = 0;
  let match;
  while ((match = re.exec(line))) {{
    parent.appendChild(document.createTextNode(line.slice(last, match.index)));
    const strong = document.createElement("strong");
    strong.textContent = match[1];
    parent.appendChild(strong);
    last = match.index + match[0].length;
  }}
  parent.appendChild(document.createTextNode(line.slice(last)));
}}
function openDict(msg) {{
  const sheet = document.getElementById("dict");
  const title = document.getElementById("dict-title");
  const body = document.getElementById("dict-body");
  if (!sheet || !body) return;
  const word = String((msg && msg.word) || "").trim();
  if (title) title.textContent = word ? word.toUpperCase() : "Sinônimos";
  body.replaceChildren();
  const raw = String((msg && msg.text) || "").replace(/\\r\\n/g, "\\n");
  const lines = raw ? raw.split("\\n") : ["Sem resultado."];
  lines.forEach((line) => {{
    const row = document.createElement("p");
    row.className = "dict-line" + (line.trim() ? "" : " blank");
    appendRich(row, line);
    body.appendChild(row);
  }});
  closeCommands();
  sheet.hidden = false;
  const close = document.getElementById("dict-close");
  if (close) close.focus();
  paintNotice(word ? ("Sinônimos de " + word + ".") : "Consulta pronta.");
}}
function closeDict() {{
  const sheet = document.getElementById("dict");
  if (sheet) sheet.hidden = true;
  const input = document.getElementById("cmd");
  if (input) input.focus();
}}
function paintExport(msg) {{
  const bar = document.getElementById("export-bar");
  if (!bar) return;
  const text = document.getElementById("export-text");
  const link = document.getElementById("export-link");
  const phase = String((msg && msg.phase) || "work");
  bar.dataset.phase = phase;
  bar.hidden = false;
  if (text) text.textContent = String((msg && msg.text) || "");
  if (!link) return;
  const name = String((msg && msg.name) || "").trim();
  if (name) {{
    link.hidden = false;
    link.textContent = name;
    let root = (typeof base === "string" && base) ? base : "/";
    if (!root.endsWith("/")) root += "/";
    link.href = root + "export/" + encodeURIComponent(name);
    link.setAttribute("download", name);
    link.setAttribute("aria-label", "Baixar " + name);
    return;
  }}
  if (phase === "work" || phase === "error") {{
    link.hidden = true;
    link.removeAttribute("href");
    link.textContent = "";
  }}
}}
function dismissExport() {{
  const bar = document.getElementById("export-bar");
  if (bar) bar.hidden = true;
}}
function saveMarkdown(msg) {{
  const name = (msg && msg.name) || "sessao.md";
  const text = (msg && msg.text) || "";
  paintNotice((msg && msg.notice) || ("Export .md gerado: '" + name + "'"));
  try {{
    const blob = new Blob([text], {{ type: "text/markdown;charset=utf-8" }});
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = name;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1500);
  }} catch (e) {{
    paintNotice("Não foi possível baixar o arquivo.");
  }}
}}
function clearCmdLine() {{
  const input = document.getElementById("cmd");
  if (!input) return;
  input.value = "";
  cmdHistoryI = -1;
  cmdDraft = "";
  suggestHold = true;
  suggestIndex = 0;
  paintSuggest();
}}
let commandBusy = false;
function submitCommand() {{
  if (commandBusy) return;
  commandBusy = true;
  try {{
    const input = document.getElementById("cmd");
    if (!input) return;
    const text = (input.value || "").trim();
    if (editing) {{
      const n = selectedN;
      input.value = "";
      clearEdit();
      pinned = false;
      suggestIndex = 0;
      cmdHistoryI = -1;
      cmdDraft = "";
      if (!text) {{
        paintNotice("Correção cancelada.");
        return;
      }}
      sendEdit(n, text);
      return;
    }}
    if (commenting || input.dataset.mode === "comment") {{
      const n = commentN || selectedN;
      input.value = "";
      clearComment();
      pinned = false;
      suggestIndex = 0;
      cmdHistoryI = -1;
      cmdDraft = "";
      if (!text) {{
        paintNotice("Comentário cancelado.");
        return;
      }}
      sendComment(n, text);
      return;
    }}
    if (askingTarget || input.dataset.mode === "target") {{
      askingTarget = false;
      input.dataset.mode = "";
      input.placeholder = CMD_HINT;
      input.value = "";
      suggestIndex = 0;
      suggestHold = false;
      if (!text) {{
        paintNotice("Idioma destino inalterado.");
        paintSuggest();
        return;
      }}
      const line = "t " + text;
      rememberCommand(line);
      send(line);
      paintSuggest();
      return;
    }}
    if (askingSynonym || input.dataset.mode === "synonym") {{
      askingSynonym = false;
      input.dataset.mode = "";
      input.placeholder = CMD_HINT;
      input.value = "";
      suggestIndex = 0;
      suggestHold = false;
      if (!text) {{
        paintNotice("Consulta cancelada.");
        paintSuggest();
        return;
      }}
      const line = "o " + text;
      rememberCommand(line);
      send(line);
      paintNotice("Consultando “" + text + "”…");
      paintSuggest();
      return;
    }}
    if (askingExport || input.dataset.mode === "export") {{
      askingExport = false;
      input.dataset.mode = "";
      input.placeholder = CMD_HINT;
      input.value = "";
      suggestIndex = 0;
      suggestHold = false;
      if (!text) {{
        paintNotice("Exportação cancelada.");
        paintSuggest();
        return;
      }}
      const line = "c " + text;
      rememberCommand(line);
      send(line);
      paintSuggest();
      return;
    }}
    if (/^\\[?o\\]?$/i.test(text)) {{
      input.value = "";
      openSynonymAsk(null);
      return;
    }}
    if (/^\\[?t\\]?$/i.test(text)) {{
      input.value = "";
      openTargetAsk(null);
      return;
    }}
    if (bareAutoScroll(text)) {{
      input.value = "";
      rememberCommand(text);
      suggestHold = false;
      suggestIndex = 0;
      toggleAutoScroll();
      paintSuggest();
      return;
    }}
    if (bareLayout(text)) {{
      input.value = "";
      rememberCommand(text);
      suggestHold = false;
      suggestIndex = 0;
      toggleLayout();
      paintSuggest();
      return;
    }}
    const listed = bareListCommand(text);
    if (listed) {{
      input.value = "";
      rememberCommand(text);
      suggestHold = false;
      suggestIndex = 0;
      showSavedList(listed);
      paintSuggest();
      return;
    }}
    if (text) {{
      if (!bareReplay(text)) followTail = true;
      rememberCommand(text);
      send(text);
    }}
    input.value = "";
    suggestHold = false;
    suggestIndex = 0;
    paintSuggest();
  }} finally {{
    commandBusy = false;
  }}
}}
function clearEdit() {{
  editing = false;
  const input = document.getElementById("cmd");
  if (input && input.dataset.mode === "edit") {{
    input.dataset.mode = "";
    input.placeholder = CMD_HINT;
  }}
  paintSuggest();
}}
function clearComment() {{
  commenting = false;
  commentN = "";
  const input = document.getElementById("cmd");
  if (input && input.dataset.mode === "comment") {{
    input.dataset.mode = "";
    input.placeholder = CMD_HINT;
  }}
  paintSuggest();
}}
function openServerComment(msg) {{
  const n = msg.n == null ? "" : String(msg.n);
  const input = document.getElementById("cmd");
  if (!n || !input) {{
    paintNotice("Nenhuma frase para comentar.");
    return;
  }}
  clearEdit();
  clearPromptModes();
  commentN = n;
  commenting = true;
  pinned = true;
  markSelected(n);
  input.dataset.mode = "comment";
  input.value = "";
  input.placeholder = "comentar frase " + n;
  input.focus();
  paintNotice("Escreva o comentário da frase " + n + " e pressione Enter.");
  paintSuggest();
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
  if (translatedCol && !document.querySelector(lineSelector("translated", n))) {{
    upsertLine(translatedCol, n, "translated", "");
  }}
  pinned = true;
  markSelected(n);
  clearPromptModes();
  editing = true;
  input.dataset.mode = "edit";
  input.value = text;
  input.placeholder = "corrigir frase " + n;
  input.focus();
  input.select();
  paintNotice("Edite a frase " + n + " e pressione Enter.");
  paintSuggest();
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
  const row = document.querySelector(lineSelector("heard", selectedN));
  const heard = row ? (row.dataset.heard || "") : "";
  editing = true;
  pinned = true;
  input.dataset.mode = "edit";
  input.value = heard;
  input.placeholder = "corrigir frase " + selectedN;
  input.focus();
  input.select();
  paintSuggest();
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
  if (n) {{
    n.textContent = raw;
    n.dataset.link = "";
  }}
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
function openCommands() {{
  const cue = document.getElementById("cue");
  if (!cue) return;
  if (!cue.dataset.ready) {{
    paintCueTabs();
    cue.dataset.ready = "1";
  }}
  paintCueList(cueGroup);
  cue.hidden = false;
  const close = document.getElementById("cue-close");
  if (close) close.focus();
}}
function closeCommands() {{
  const cue = document.getElementById("cue");
  if (!cue) return;
  cue.hidden = true;
  const opener = document.getElementById("cmd-help");
  if (opener) opener.focus();
}}
function paintCueTabs() {{
  const host = document.getElementById("cue-tabs");
  if (!host) return;
  host.replaceChildren();
  (COMMANDS || []).forEach((group) => {{
    const tab = document.createElement("button");
    tab.type = "button";
    tab.className = "cue-tab" + (group.id === cueGroup ? " on" : "");
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-selected", group.id === cueGroup ? "true" : "false");
    tab.dataset.group = group.id;
    const count = (group.items || []).length;
    tab.textContent = group.title + " " + count;
    tab.addEventListener("click", () => {{
      cueGroup = group.id;
      host.querySelectorAll(".cue-tab").forEach((el) => {{
        const on = el.dataset.group === cueGroup;
        el.classList.toggle("on", on);
        el.setAttribute("aria-selected", on ? "true" : "false");
      }});
      paintCueList(cueGroup);
    }});
    host.appendChild(tab);
  }});
}}
function paintCueList(id) {{
  const list = document.getElementById("cue-list");
  if (!list) return;
  list.replaceChildren();
  const group = (COMMANDS || []).find((item) => item.id === id);
  let lane = "";
  ((group && group.items) || []).forEach((item) => {{
    const section = item.section || "";
    if (section && section !== lane) {{
      lane = section;
      const mark = document.createElement("div");
      mark.className = "cue-lane";
      mark.textContent = section;
      list.appendChild(mark);
    }}
    const row = document.createElement("button");
    row.type = "button";
    row.className = "cue-row";
    if (item.fill) row.dataset.fill = item.fill;
    const token = document.createElement("span");
    token.className = "cue-token";
    token.textContent = item.token || "";
    const text = document.createElement("span");
    text.className = "cue-text";
    const title = document.createElement("span");
    title.className = "cue-title";
    title.textContent = item.title || "";
    const desc = document.createElement("span");
    desc.className = "cue-desc";
    desc.textContent = item.desc || "";
    text.appendChild(title);
    text.appendChild(desc);
    row.appendChild(token);
    row.appendChild(text);
    list.appendChild(row);
  }});
}}
document.addEventListener("click", (ev) => {{
  const cue = document.getElementById("cue");
  if (cue && ev.target === cue) {{
    closeCommands();
    return;
  }}
  const dict = document.getElementById("dict");
  if (dict && ev.target === dict) {{
    closeDict();
    return;
  }}
  const star = ev.target.closest(".star");
  if (star && star.dataset.n) {{
    sendFav(star.dataset.n);
    return;
  }}
  const copyBtn = ev.target.closest(".copy");
  if (copyBtn && copyBtn.dataset.n) {{
    copyTargetPhrase(copyBtn.dataset.n);
    return;
  }}
  const line = ev.target.closest(".line");
  const marking = line && line.closest("#translated") && (
    ev.shiftKey || ev.metaKey || ev.ctrlKey || ev.target.closest(".num")
  );
  if (marking && line.dataset.n) {{
    pickTargetLine(line.dataset.n, ev.shiftKey);
    return;
  }}
  if (line && line.dataset.n) {{
    pinned = true;
    followTail = false;
    markSelected(line.dataset.n);
    alignMate(line);
    return;
  }}
  const b = ev.target.closest("button");
  if (!b) return;
  if (b.id === "export-dismiss") {{
    dismissExport();
    return;
  }}
  if (b.id === "dict-close") {{
    closeDict();
    return;
  }}
  if (b.getAttribute("data-act") === "suggest") {{
    acceptSuggest(b.getAttribute("data-word"));
    return;
  }}
  if (b.closest("#cue")) {{
    if (b.id === "cue-close") closeCommands();
    const picked = b.getAttribute("data-fill");
    if (picked) {{
      const input = document.getElementById("cmd");
      if (input) {{ input.value = picked; input.focus(); }}
      cmdHistoryI = -1;
      cmdDraft = "";
      closeCommands();
      paintSuggest();
    }}
    return;
  }}
  if (b.getAttribute("data-act") === "commands") {{
    openCommands();
    return;
  }}
  if (b.getAttribute("data-act") === "layout") {{
    toggleLayout();
    return;
  }}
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
    cmdHistoryI = -1;
    cmdDraft = "";
    suggestHold = false;
    paintSuggest();
    return;
  }}
  const cmd = b.getAttribute("data-cmd");
  if (cmd === "fav" && b.id === "fav-btn" && viewMode === "fav") {{
    followTail = true;
    showSavedList("all");
    return;
  }}
  if (cmd === "l" || cmd === "fav") {{
    showSavedList(cmd === "fav" ? "fav" : "all");
    return;
  }}
  if (cmd === "go") {{
    sendGo();
    return;
  }}
  if (cmd) send(cmd);
}});
function layoutByKey(ev) {{
  if (ev.repeat || ev.ctrlKey || ev.altKey || ev.metaKey || ev.isComposing) return false;
  if (ev.key !== "z" && ev.key !== "Z") return false;
  const cue = document.getElementById("cue");
  if (cue && !cue.hidden) return false;
  const dict = document.getElementById("dict");
  if (dict && !dict.hidden) return false;
  const target = ev.target;
  const tag = target && target.tagName ? target.tagName.toLowerCase() : "";
  if (target && (target.id === "fav-search" || target.isContentEditable || tag === "textarea" || tag === "select")) return false;
  if (target && tag === "input" && target.id !== "cmd") return false;
  if (target && target.id === "cmd") {{
    const busy = editing || commenting || askingTarget || askingSynonym || askingExport;
    if (busy || (target.value || "").trim()) return false;
  }}
  ev.preventDefault();
  toggleLayout();
  return true;
}}
function listenBySpace(ev) {{
  if (ev.repeat || ev.ctrlKey || ev.altKey || ev.metaKey || ev.isComposing) return false;
  if (ev.key !== " " && ev.code !== "Space") return false;
  const listen = document.getElementById("listen");
  if (!listen) return false;
  const cue = document.getElementById("cue");
  if (cue && !cue.hidden) return false;
  const target = ev.target;
  const tag = target && target.tagName ? target.tagName.toLowerCase() : "";
  const onListen = !!(target && target.closest && target.closest("#listen"));
  if (!onListen && target && (target.id === "cmd" || target.id === "fav-search" || target.isContentEditable || tag === "input" || tag === "textarea" || tag === "select" || tag === "button" || tag === "a")) return false;
  ev.preventDefault();
  sendGo();
  return true;
}}
document.addEventListener("keydown", (ev) => {{
  if (listenBySpace(ev)) return;
  if (layoutByKey(ev)) return;
  const inCmd = ev.target && ev.target.id === "cmd";
  const box = document.getElementById("suggest");
  const suggestOpen = box && !box.hidden && box.querySelector("[data-act='suggest']");
  if (inCmd && ev.ctrlKey && !ev.altKey && !ev.metaKey && (ev.key === "u" || ev.key === "U")) {{
    ev.preventDefault();
    ev.stopPropagation();
    clearCmdLine();
    return;
  }}
  if (inCmd && suggestOpen && (ev.key === "ArrowRight" || ev.key === "ArrowDown")) {{
    ev.preventDefault();
    moveSuggest(1);
    return;
  }}
  if (inCmd && suggestOpen && (ev.key === "ArrowLeft" || ev.key === "ArrowUp")) {{
    ev.preventDefault();
    moveSuggest(-1);
    return;
  }}
  if (inCmd && commandReady() && !suggestOpen && ev.key === "ArrowUp") {{
    ev.preventDefault();
    applyHistoryStep(-1);
    return;
  }}
  if (inCmd && commandReady() && !suggestOpen && ev.key === "ArrowDown") {{
    ev.preventDefault();
    applyHistoryStep(1);
    return;
  }}
  if (ev.key === "Tab" && inCmd && suggestOpen) {{
    const chips = box.querySelectorAll("[data-act='suggest']");
    const picked = chips[suggestIndex] || chips[0];
    if (picked) {{
      ev.preventDefault();
      acceptSuggest(picked.getAttribute("data-word"));
      return;
    }}
  }}
  if (ev.key === "Enter" && inCmd && !ev.isComposing) {{
    ev.preventDefault();
    submitCommand();
    return;
  }}
  if (ev.key === "Escape" && ev.target && ev.target.id === "fav-search") {{
    if (ev.target.value) {{
      ev.preventDefault();
      ev.target.value = "";
      applyView();
    }}
    return;
  }}
  if (ev.key !== "Escape") return;
  if (box && !box.hidden) {{
    suggestHold = true;
    suggestIndex = 0;
    box.replaceChildren();
    setSuggestOpen(false);
    return;
  }}
  const cue = document.getElementById("cue");
  if (cue && !cue.hidden) {{
    closeCommands();
    return;
  }}
  const dict = document.getElementById("dict");
  if (dict && !dict.hidden) {{
    ev.preventDefault();
    closeDict();
    return;
  }}
  if (editing) {{
    const input = document.getElementById("cmd");
    if (input) input.value = "";
    clearEdit();
    paintNotice("Correção cancelada.");
    return;
  }}
  if (commenting) {{
    const input = document.getElementById("cmd");
    if (input) input.value = "";
    clearComment();
    paintNotice("Comentário cancelado.");
    return;
  }}
  if (askingTarget) {{
    ev.preventDefault();
    cancelTargetAsk();
    return;
  }}
  if (askingSynonym) {{
    ev.preventDefault();
    const input = document.getElementById("cmd");
    if (input) input.value = "";
    clearPromptModes();
    suggestHold = false;
    paintNotice("Consulta cancelada.");
    paintSuggest();
    return;
  }}
  if (askingExport) {{
    ev.preventDefault();
    const input = document.getElementById("cmd");
    if (input) input.value = "";
    clearPromptModes();
    suggestHold = false;
    paintNotice("Exportação cancelada.");
    paintSuggest();
    return;
  }}
  if (inCmd) {{
    const input = document.getElementById("cmd");
    if (input && input.value) {{
      ev.preventDefault();
      clearCmdLine();
      return;
    }}
  }}
  if (copySet.size) {{
    ev.preventDefault();
    copySet.clear();
    copyAnchor = "";
    paintCopyPicks();
    paintNotice("Seleção de cópia desfeita.");
  }}
}});
const form = document.getElementById("cmd-form");
if (form) form.addEventListener("submit", (ev) => {{
  ev.preventDefault();
  submitCommand();
}});
const cmdInput = document.getElementById("cmd");
if (cmdInput) {{
  loadCmdHistory();
  cmdInput.addEventListener("input", () => {{
    suggestHold = false;
    suggestIndex = 0;
    paintSuggest();
  }});
}}
const favSearch = document.getElementById("fav-search");
if (favSearch) favSearch.addEventListener("input", () => applyView());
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
bindColumnScroll();
window.addEventListener("resize", () => {{
  alignPairHeights();
  if (autoScroll && followTail) stickToTail();
  else syncColumnScroll();
}});
applyLayout(currentLayout(), false);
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
      <span class="lang-chip">
        <span class="flag" id="src-flag" hidden></span>
        <span id="src-lang" class="lang">—</span>
      </span>
      <button type="button" id="swap-lang" data-cmd="g" aria-label="Inverter idiomas">
        <span class="swap-ico" aria-hidden="true">⇄</span>
      </button>
      <span class="lang-chip target">
        <span class="flag" id="tgt-flag" hidden></span>
        <span id="tgt-lang" class="lang">—</span>
      </span>
      <span id="pair" class="sr-only">—</span>
    </div>
  </div>
  <nav class="nav">
    <div class="theme" role="group" aria-label="Tema">
      <a id="theme-light" href="#" data-theme-pick="light" aria-pressed="false">Claro</a>
      <a id="theme-dark" href="#" data-theme-pick="dark" aria-pressed="false">Escuro</a>
    </div>
    <a id="coach-link" href="coach">Coach</a>
    <a id="reload" href="#">Atualizar</a>
  </nav>
  <div class="listen-meta">
    <div id="mic">…</div>
    <div id="hist-count"></div>
  </div>
</header>
<div class="status-line">
  <div id="notice" class="notice"></div>
  <div id="pipe" class="pipe" aria-live="polite">
    <ol class="pipe-steps">
      <li data-step="mic"><svg class="pipe-mark" viewBox="0 0 16 16" aria-hidden="true"><path d="M8 2.05a1.85 1.85 0 0 1 1.85 1.85v3.15a1.85 1.85 0 0 1-3.7 0V3.9A1.85 1.85 0 0 1 8 2.05z"/><path d="M5.05 7.15v.35a2.95 2.95 0 0 0 5.9 0v-.35"/><path d="M8 10.45V13"/><path d="M6.15 13h3.7"/></svg>Ouvindo</li>
      <li data-step="stt"><svg class="pipe-mark" viewBox="0 0 16 16" aria-hidden="true"><path d="M3.15 2.25h6.15L13 6.05v7.7H3.15z"/><path d="M9.15 2.4V6h3.7"/><path d="M5.25 8.35h5.3"/><path d="M5.25 10.7h3.55"/></svg>Transcrevendo</li>
      <li data-step="translate"><svg class="pipe-mark" viewBox="0 0 16 16" aria-hidden="true"><path d="M2.2 5.15h9.35"/><path d="M9.15 2.7 12.15 5.15 9.15 7.6"/><path d="M13.8 10.85H4.45"/><path d="M6.85 8.4 3.85 10.85l3 2.45"/></svg>Traduzindo</li>
      <li data-step="tts"><svg class="pipe-mark" viewBox="0 0 16 16" aria-hidden="true"><circle class="pipe-dot" cx="3.15" cy="8" r="1.12"/><path d="M6.15 5.65c1.2 1.15 1.2 3.4 0 4.7"/><path d="M8.45 4.15c1.95 1.9 1.95 5.8 0 7.7"/><path d="M10.75 2.7c2.65 2.55 2.65 7.95 0 10.6"/><path class="pipe-slash" d="M2.35 13.65 13.65 2.35"/></svg><span class="pipe-name">Voz</span><span class="pipe-off">sem áudio</span></li>
      <li data-step="play"><svg class="pipe-mark" viewBox="0 0 16 16" aria-hidden="true"><path d="M2.15 6.05h2.35l2.75-2.25v8.4L4.5 9.95H2.15z"/><path d="M9.35 5.95c.95.8.95 2.3 0 3.1"/><path d="M11.25 4.4c1.75 1.55 1.75 5.65 0 7.2"/><path class="pipe-slash" d="M2.35 13.65 13.65 2.35"/></svg><span class="pipe-name">Saída</span><span class="pipe-off">sem áudio</span></li>
    </ol>
    <p id="pipe-time" class="pipe-time"></p>
  </div>
  <div class="type-size" role="group" aria-label="Tamanho da tradução">
    <a id="type-sm" href="#" data-type-pick="sm" aria-pressed="false" aria-label="Fonte menor" title="Fonte menor">a</a>
    <a id="type-md" href="#" data-type-pick="md" aria-pressed="false" aria-label="Fonte atual" title="Fonte atual">A</a>
    <a id="type-lg" href="#" data-type-pick="lg" aria-pressed="false" aria-label="Fonte maior" title="Fonte maior">A</a>
  </div>
</div>
<div id="export-bar" class="export-bar" hidden role="status">
  <span class="export-mark" aria-hidden="true"></span>
  <p id="export-text"></p>
  <a id="export-link" hidden></a>
  <button type="button" id="export-dismiss" aria-label="Fechar o aviso da exportação">Fechar</button>
</div>
<div class="stage-tabs" role="tablist">
  <button type="button" data-act="pane" data-pane="heard" id="tab-heard">Ouvido</button>
  <button type="button" data-act="pane" data-pane="en" id="tab-en" class="on">Inglês</button>
</div>
<div id="fav-search-row" class="fav-search" hidden>
  <input id="fav-search" type="search" autocomplete="off" spellcheck="false" placeholder="Buscar nos dois lados" aria-label="Buscar favorita na origem ou na tradução" />
</div>
<p id="fav-empty" class="fav-empty" hidden>Nenhuma favorita com esse texto.</p>
<main id="stage" class="pane-en">
  <section class="col" id="heard-col"><h2 id="heard-title">Ouvido</h2><div id="heard"><p class="empty">Ainda sem fala.</p></div></section>
  <section class="col en" id="en-col"><h2 id="en-title">Inglês</h2><div id="translated"><p class="empty">A tradução entra aqui.</p></div></section>
  <section class="col" id="stack-col" hidden><h2 id="stack-title">Frases</h2><div id="stack"><p class="empty">Ainda sem fala.</p></div></section>
</main>
<footer>
  <div class="dock">
    <button type="button" id="listen" data-cmd="go" aria-pressed="false" aria-keyshortcuts="Space"><span id="listen-label">Escuta</span><kbd>espaço</kbd></button>
    <div class="tools">
      <button type="button" id="layout-btn" data-act="layout" aria-pressed="false" aria-keyshortcuts="z" title="Alterna a lista"><span>Empilhar</span><kbd>z</kbd></button>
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
      <button type="button" id="cmd-help" data-act="commands">Comandos</button>
      <button type="button" data-cmd="q">Sair</button>
    </div>
    <div id="suggest-row" class="suggest-row" hidden>
      <div id="suggest" class="suggest" role="listbox" aria-label="Palavras previstas"></div>
      <p class="suggest-hint">← → escolhe · Tab completa · Enter traduz</p>
    </div>
    <form id="cmd-form">
      <input id="cmd" autocomplete="off" spellcheck="false" aria-autocomplete="list" aria-controls="suggest" placeholder="comando · ↑ histórico · Ctrl+U apaga" />
    </form>
  </div>
</footer>
<div id="cue" class="cue" hidden>
  <div class="sheet" role="dialog" aria-modal="true" aria-labelledby="cue-title">
    <div class="cue-head">
      <div>
        <div id="cue-title" class="cue-kicker">Comandos</div>
        <p class="cue-lead">Clique numa linha para colocar o comando no campo. Enter executa. ↑ ↓ histórico · Ctrl+U apaga.</p>
      </div>
      <button type="button" id="cue-close">Fechar</button>
    </div>
    <div class="cue-tabs" id="cue-tabs" role="tablist" aria-label="Grupos"></div>
    <div class="cue-list" id="cue-list"></div>
  </div>
</div>
<div id="dict" class="cue" hidden>
  <div class="sheet" role="dialog" aria-modal="true" aria-labelledby="dict-title">
    <div class="cue-head">
      <div>
        <div class="cue-kicker">Dicionário</div>
        <p class="cue-lead" id="dict-title"></p>
      </div>
      <button type="button" id="dict-close">Fechar</button>
    </div>
    <div class="cue-list" id="dict-body"></div>
  </div>
</div>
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
    <div class="theme" role="group" aria-label="Tema">
      <a id="theme-light" href="#" data-theme-pick="light" aria-pressed="false">Claro</a>
      <a id="theme-dark" href="#" data-theme-pick="dark" aria-pressed="false">Escuro</a>
    </div>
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

