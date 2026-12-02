"""
Word suggestions for the typed ``enew`` command.

The text of that command is always Portuguese. Suggestions complete the
word being typed, and after a space they offer the next word seen in the
open session. Words already heard in any saved session come next. A short
fixed list fills whatever never appeared in the database. Nothing here
calls the translator.
"""

from __future__ import annotations

import re

_WORD = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]+")
_LIMIT = 5
# One page load carries the frequent heard words, not every token in SQLite.
_ARCHIVE_CAP = 2000

# Two-letter targets plus the aliases ``enew`` already treats as a language.
_CODES = frozenset({"en", "pt", "es", "fr", "de", "it", "zh", "ja"})
LANG_CODES = _CODES
_ALIASES = {
    "english": "en",
    "ingles": "en",
    "inglês": "en",
    "portuguese": "pt",
    "portugues": "pt",
    "português": "pt",
    "spanish": "es",
    "espanol": "es",
    "español": "es",
    "french": "fr",
    "frances": "fr",
    "français": "fr",
    "german": "de",
    "alemao": "de",
    "alemão": "de",
    "deutsch": "de",
    "italian": "it",
    "italiano": "it",
    "chinese": "zh",
    "chines": "zh",
    "chinês": "zh",
    "mandarin": "zh",
    "japanese": "ja",
    "japones": "ja",
    "japonês": "ja",
    "jp": "ja",
    "cn": "zh",
    "ger": "de",
    "deu": "de",
    "ita": "it",
}
LANG_ALIASES = _ALIASES

# Everyday Portuguese, most useful first. Session words outrank this list.
PT_WORDS = (
    "eu",
    "você",
    "bom",
    "dia",
    "obrigado",
    "obrigada",
    "por",
    "favor",
    "não",
    "sim",
    "agora",
    "aqui",
    "hoje",
    "reunião",
    "preciso",
    "podemos",
    "quero",
    "vamos",
    "falar",
    "sobre",
    "o",
    "a",
    "de",
    "que",
    "um",
    "uma",
    "para",
    "com",
    "em",
    "os",
    "as",
    "do",
    "da",
    "dos",
    "das",
    "no",
    "na",
    "nos",
    "nas",
    "e",
    "ou",
    "mas",
    "se",
    "já",
    "também",
    "muito",
    "mais",
    "como",
    "quando",
    "porque",
    "então",
    "está",
    "estou",
    "estamos",
    "ele",
    "ela",
    "eles",
    "elas",
    "meu",
    "minha",
    "seu",
    "sua",
    "nosso",
    "nossa",
    "isso",
    "este",
    "esta",
    "esse",
    "essa",
    "aquele",
    "aquela",
    "tarde",
    "noite",
    "amanhã",
    "ontem",
    "antes",
    "depois",
    "ainda",
    "sempre",
    "nunca",
    "tudo",
    "nada",
    "bem",
    "onde",
    "quanto",
    "quem",
    "sem",
    "até",
    "entre",
    "pelo",
    "pela",
    "pelos",
    "pelas",
    "ao",
    "aos",
    "à",
    "às",
    "num",
    "numa",
    "me",
    "te",
    "lhe",
    "tinha",
    "tenho",
    "foi",
    "foram",
    "será",
    "seja",
    "precisa",
    "trabalho",
    "projeto",
    "equipe",
    "time",
    "cliente",
    "problema",
    "solução",
    "horário",
    "semana",
    "minuto",
    "disse",
    "dizer",
    "entendi",
    "claro",
    "certo",
    "olá",
    "oi",
)

# Same rules as suggest() / apply_enew(). The page inserts this script as-is.
PREDICT_JS = r"""
function isLangToken(token) {
  const raw = (token || "").trim().toLowerCase();
  if (!raw) return false;
  if (Object.prototype.hasOwnProperty.call(LANG_ALIASES, raw)) return true;
  let code = "";
  if (raw.indexOf("-") >= 0 || raw.indexOf("_") >= 0) {
    let primary = raw.replace("_", "-").split("-")[0].replace(/[^a-z]/g, "");
    code = primary.length >= 2 ? primary.slice(0, 2) : primary;
  } else if (/^[a-z]{2}$/.test(raw)) {
    code = raw;
  } else {
    return false;
  }
  return LANG_CODES.indexOf(code) >= 0;
}
function enewCursor(line) {
  const raw = line == null ? "" : String(line);
  const stripped = raw.replace(/^\s+/, "");
  if (stripped.length < 4 || stripped.slice(0, 4).toLowerCase() !== "enew") return null;
  if (stripped.length > 4 && !/\s/.test(stripped.charAt(4))) return null;
  let body = stripped.slice(4);
  let i = 0;
  while (i < body.length && /\s/.test(body.charAt(i))) i += 1;
  let j = i;
  while (j < body.length && !/\s/.test(body.charAt(j))) j += 1;
  const token = body.slice(i, j);
  if (token && isLangToken(token)) {
    if (j >= body.length) return null;
    body = body.slice(j);
  }
  const trailing = body.length > 0 && /\s/.test(body.charAt(body.length - 1));
  const words = body.match(/[A-Za-zÀ-ÖØ-öø-ÿ]+/g) || [];
  if (trailing || words.length === 0) {
    return { previous: words.length ? words[words.length - 1] : "", prefix: "" };
  }
  return {
    previous: words.length > 1 ? words[words.length - 2] : "",
    prefix: words[words.length - 1]
  };
}
function enewIndex(phrases) {
  const freq = new Map();
  const surfaces = new Map();
  const nexts = new Map();
  (phrases || []).forEach((phrase) => {
    const toks = String(phrase || "").match(/[A-Za-zÀ-ÖØ-öø-ÿ]+/g) || [];
    toks.forEach((surface, idx) => {
      const key = surface.toLowerCase();
      freq.set(key, (freq.get(key) || 0) + 1);
      if (!surfaces.has(key)) surfaces.set(key, new Map());
      const bag = surfaces.get(key);
      bag.set(surface, (bag.get(surface) || 0) + 1);
      if (idx > 0) {
        const prev = toks[idx - 1].toLowerCase();
        if (!nexts.has(prev)) nexts.set(prev, new Map());
        const nb = nexts.get(prev);
        nb.set(key, (nb.get(key) || 0) + 1);
      }
    });
  });
  return { freq, surfaces, nexts };
}
function bestSurface(surfaces, key) {
  const bag = surfaces.get(key);
  if (!bag) return key;
  let best = key;
  let n = -1;
  bag.forEach((count, surface) => {
    if (count > n || (count === n && surface > best)) {
      n = count;
      best = surface;
    }
  });
  return best;
}
function archiveEntries(archive) {
  const extra = [];
  const seen = new Set();
  (archive || []).forEach((word) => {
    const surface = String(word || "").trim();
    if (!/^[A-Za-zÀ-ÖØ-öø-ÿ]+$/.test(surface)) return;
    const key = surface.toLowerCase();
    if (key.length < 2 || seen.has(key)) return;
    seen.add(key);
    extra.push([key, surface]);
  });
  return extra;
}
function enewSuggestions(line, phrases, archive) {
  const cur = enewCursor(line);
  if (!cur) return [];
  const index = enewIndex(phrases || []);
  const extra = archiveEntries(archive);
  const limit = 5;
  const out = [];
  const seen = new Set();
  function pushKey(key, fallback) {
    if (!key || seen.has(key) || out.length >= limit) return;
    seen.add(key);
    out.push(index.surfaces.has(key) ? bestSurface(index.surfaces, key) : fallback);
  }
  if (cur.prefix) {
    const pre = cur.prefix.toLowerCase();
    const session = [];
    index.freq.forEach((count, key) => {
      if (key.indexOf(pre) === 0) session.push([count, key]);
    });
    session.sort((a, b) => b[0] - a[0] || (a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0));
    session.forEach((row) => pushKey(row[1], row[1]));
    extra.forEach((row) => {
      if (row[0].indexOf(pre) === 0) pushKey(row[0], row[1]);
    });
    PT_WORDS.forEach((word) => {
      const key = word.toLowerCase();
      if (key.indexOf(pre) === 0) pushKey(key, word);
    });
    return out;
  }
  const prev = (cur.previous || "").toLowerCase();
  if (prev && index.nexts.has(prev)) {
    const items = [];
    index.nexts.get(prev).forEach((count, key) => items.push([count, key]));
    items.sort((a, b) => b[0] - a[0] || (a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0));
    items.forEach((row) => pushKey(row[1], row[1]));
  }
  const freqItems = [];
  index.freq.forEach((count, key) => freqItems.push([count, key]));
  freqItems.sort((a, b) => b[0] - a[0] || (a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0));
  freqItems.forEach((row) => { if (row[1] !== prev) pushKey(row[1], row[1]); });
  extra.forEach((row) => { if (row[0] !== prev) pushKey(row[0], row[1]); });
  PT_WORDS.forEach((word) => { if (word.toLowerCase() !== prev) pushKey(word.toLowerCase(), word); });
  return out;
}
function enewApply(line, word) {
  const cur = enewCursor(line);
  if (!cur || !word) return line == null ? "" : String(line);
  const text = line == null ? "" : String(line);
  if (cur.prefix) {
    const stripped = text.replace(/\s+$/, "");
    const matched = stripped.match(/[A-Za-zÀ-ÖØ-öø-ÿ]+$/);
    if (matched) return stripped.slice(0, stripped.length - matched[0].length) + word + " ";
  }
  if (/\s$/.test(text)) return text + word + " ";
  return text + " " + word + " ";
}
"""


def is_lang_token(token: str) -> bool:
    """True when ``enew`` would read this token as the target language."""
    raw = (token or "").strip().lower()
    if not raw:
        return False
    if raw in _ALIASES:
        code = _ALIASES[raw]
    elif "-" in raw or "_" in raw:
        primary = raw.replace("_", "-").split("-", 1)[0]
        primary = "".join(ch for ch in primary if ch.isalpha())
        code = primary[:2] if len(primary) >= 2 else primary
    elif len(raw) == 2 and raw.isalpha():
        code = raw
    else:
        return False
    return code in _CODES


def enew_cursor(line: str) -> tuple[str, str] | None:
    """
    ``(previous, prefix)`` while the field is an ``enew`` line.

    ``None`` for any other command, and while the only extra token is the
    target language (``enew ES``). An empty prefix means a word was just
    finished and the next word can be offered.
    """
    raw = "" if line is None else str(line)
    stripped = raw.lstrip()
    if len(stripped) < 4 or stripped[:4].lower() != "enew":
        return None
    if len(stripped) > 4 and not stripped[4].isspace():
        return None
    body = stripped[4:]
    i = 0
    while i < len(body) and body[i].isspace():
        i += 1
    j = i
    while j < len(body) and not body[j].isspace():
        j += 1
    token = body[i:j]
    if token and is_lang_token(token):
        if j >= len(body):
            return None
        body = body[j:]
    trailing = bool(body) and body[-1].isspace()
    words = _WORD.findall(body)
    if trailing or not words:
        previous = words[-1] if words else ""
        return previous, ""
    previous = words[-2] if len(words) > 1 else ""
    return previous, words[-1]


def _index(phrases: list[str]) -> tuple[dict[str, int], dict[str, dict[str, int]], dict[str, dict[str, int]]]:
    freq: dict[str, int] = {}
    surfaces: dict[str, dict[str, int]] = {}
    nexts: dict[str, dict[str, int]] = {}
    for phrase in phrases or []:
        toks = _WORD.findall(phrase or "")
        for idx, surface in enumerate(toks):
            key = surface.casefold()
            freq[key] = freq.get(key, 0) + 1
            bag = surfaces.setdefault(key, {})
            bag[surface] = bag.get(surface, 0) + 1
            if idx:
                prev = toks[idx - 1].casefold()
                nb = nexts.setdefault(prev, {})
                nb[key] = nb.get(key, 0) + 1
    return freq, surfaces, nexts


def _best(surfaces: dict[str, dict[str, int]], key: str) -> str:
    bag = surfaces.get(key) or {}
    if not bag:
        return key
    return max(bag.items(), key=lambda kv: (kv[1], kv[0]))[0]


def lexicon_from_heard(texts, limit: int = _ARCHIVE_CAP) -> list[str]:
    """Most frequent heard words, most common first.

    Single letters are left out so they do not fill the five slots.
    ``limit`` is the cap shipped to the page.
    """
    freq, surfaces, _nexts = _index([str(text or "") for text in (texts or [])])
    ranked = [key for key in freq if len(key) >= 2]
    ranked.sort(key=lambda key: (-freq[key], key))
    cap = max(0, int(limit))
    return [_best(surfaces, key) for key in ranked[:cap]]


def _archive_entries(archive: list[str] | None) -> list[tuple[str, str]]:
    """``(casefold, surface)`` in the given order. The first spelling wins."""
    extra: list[tuple[str, str]] = []
    seen: set[str] = set()
    for word in archive or []:
        surface = str(word or "").strip()
        if not surface or _WORD.fullmatch(surface) is None:
            continue
        key = surface.casefold()
        if len(key) < 2 or key in seen:
            continue
        seen.add(key)
        extra.append((key, surface))
    return extra


def suggest(
    line: str,
    phrases: list[str] | None = None,
    limit: int = _LIMIT,
    archive: list[str] | None = None,
) -> list[str]:
    """Up to ``limit`` Portuguese completions for an ``enew`` line.

    The open session comes first, then ``archive`` (every saved session),
    then the short fixed list.
    """
    cur = enew_cursor(line)
    if cur is None or limit <= 0:
        return []
    previous, prefix = cur
    freq, surfaces, nexts = _index(list(phrases or []))
    extra = _archive_entries(archive)
    out: list[str] = []
    seen: set[str] = set()

    def push(key: str, fallback: str) -> None:
        if not key or key in seen or len(out) >= limit:
            return
        seen.add(key)
        out.append(_best(surfaces, key) if key in surfaces else fallback)

    if prefix:
        pre = prefix.casefold()
        session = [key for key in freq if key.startswith(pre)]
        session.sort(key=lambda key: (-freq[key], key))
        for key in session:
            push(key, key)
        for key, surface in extra:
            if key.startswith(pre):
                push(key, surface)
        for word in PT_WORDS:
            key = word.casefold()
            if key.startswith(pre):
                push(key, word)
        return out

    prev = previous.casefold()
    if prev and prev in nexts:
        items = sorted(nexts[prev].items(), key=lambda kv: (-kv[1], kv[0]))
        for key, _count in items:
            push(key, key)
    for key, _count in sorted(freq.items(), key=lambda kv: (-kv[1], kv[0])):
        if key == prev:
            continue
        push(key, key)
    for key, surface in extra:
        if key == prev:
            continue
        push(key, surface)
    for word in PT_WORDS:
        if word.casefold() == prev:
            continue
        push(word.casefold(), word)
    return out


def apply_enew(line: str, word: str) -> str:
    """Replace the word being typed and leave a trailing space."""
    cur = enew_cursor(line)
    text = "" if line is None else str(line)
    if cur is None or not word:
        return text
    _previous, prefix = cur
    if prefix:
        stripped = text.rstrip()
        tail = _WORD.findall(stripped)
        if tail:
            last = tail[-1]
            start = stripped.rfind(last)
            if start >= 0:
                return stripped[:start] + word + " "
    if text.endswith((" ", "\t")):
        return text + word + " "
    return text + " " + word + " "
