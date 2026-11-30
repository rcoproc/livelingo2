# Changelog

All notable changes to LiveLingo are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/) where applicable.

**GitHub release title:** `Livelingo 3 vX.Y.Z` (ex.: `Livelingo 3 v3.0.0`) — tag continua `vX.Y.Z`.

## [Unreleased]

## [3.0.0] - 2026-11-30

Tag: [`v3.0.0`](https://github.com/rcoproc/livelingo2/releases/tag/v3.0.0).

**Highlights:** marca **Livelingo 3** no canto superior esquerdo. Página web local
(reunião + coach só leitura), favoritas por sessão, `cls`/`cls1`/`cls2` na tela.
TUI segue o padrão. Header da página e da TUI mostram **Livelingo 3**; a versão
é **`v3.0.0`**.

### Added

- **Interface web local** — `python main.py --web` ou `UI_MODE=web`. Um servidor
  só em `127.0.0.1` (porta `WEB_UI_PORT`, default 8770), token na URL, origem
  conferida. A página de reunião manda os comandos que já existiam. `/coach` é
  só visualização. Fechar a aba não encerra o pipeline; sair continua `q`.
  A TUI permanece o modo sem a flag.
- **Escuta na página** — botão **Escuta** faz o mesmo que `go` / F6 (o browser
  fica com a tecla). O botão pulsa enquanto a escuta está armada.
- **Corrigir na página** — `e` e `eN` abrem a frase no campo da página. A estrela
  marca ou tira a favorita da sessão. `l` / **Histórico** lista as frases da
  sessão; `fav` / **Favoritas** lista só as marcadas.
- **Troca de idiomas no header** — o botão ⇄ envia `g`. Os títulos das colunas
  acompanham o par. Se uma frase está no meio, a troca fica para o fim dela.
- **`Atualizar`** — relê o visual de `web_page.py` sem parar o microfone.
- **Webcam mouth-track** — clone da boca fechada acompanha o centro estável da
  boca (cantos + lábio superior) com EMA, hold em falha curta do MediaPipe e
  rotação opcional; `WEBCAM_MOUTH_TRACK=false` congela na pose do snap.
  Também: `WEBCAM_MOUTH_TRACK_SMOOTH`, `WEBCAM_MOUTH_TRACK_HOLD_S`,
  `WEBCAM_MOUTH_TRACK_ROTATE`.
- **Webcam auto boca calada (mouth-only)** — enquanto o mic ouve fala, a região
  da boca usa o template fechado (rosto ao vivo); libera a boca real
  `WEBCAM_MOUTH_RELEASE_LEAD_S` (1s) antes do TTS na vcam. Config:
  `WEBCAM_CLOSED_AUTO`, `WEBCAM_CLOSED_UNTIL_TTS`, `WEBCAM_CLOSED_REGION=mouth`.
- **`scripts/analyze_latency.py`** — p50/p90/p95 de STT/translate/TTS a partir do
  `timing_json` no SQLite; quebra por cache e por `translate_engine`
  (llm vs google).
- **`view coach` teleprompter** — painel Spoken (EN) com destaque palavra a palavra
  no ritmo de **`COACH_FOLLOW_WPM`** (default 130; você lê junto — sem mic/STT).
  **Space** inicia/pausa · **r** reinicia · **Esc** para. Palavra atual em faixa
  alta (~250% visual); já lidas em dim. Texto completo com **scroll vertical**.
  Após o Spoken, continua a leitura no título **Trade-offs** e no parágrafo
  seguinte (mesmo WPM). Com a leitura **done**, **↑/↓** navega o histórico de
  Spokens da sessão do viewer; **Space**/**r** relê do início.

### Changed

- **Marca** — o texto do canto superior esquerdo passa de LiveLingo para
  **Livelingo 3** (página de reunião, coach e título da TUI).
- **Mouth-only mask** — removido o stretch que inflava os lábios até o queixo/barba
  (parecia placa congelada no `boca.png`). Máscara = hull dos lábios com teto
  `~0.16×mouth_w` acima e `~0.28×mouth_w` abaixo. Tracking ancora em
  `mouth_cx/cy` do MediaPipe a cada frame.
- **timing_json** — grava `translate_engine` (`llm`|`google`|`cache`) no VOZ e no LC
  para A/B de latência de tradução.
- **Coach EN-first** — a resposta em inglês (Spoken / SE / Arch / Trade-offs) é
  emitida assim que a 1ª chamada LLM termina; a versão **pt-BR** chega depois em
  background (`INTERVIEW_COACH_PT_ASYNC=true`, default). Reduz a espera pós-LC
  antes de poder ler / usar o teleprompter. No SQLite: **INSERT** do EN na hora
  e **UPDATE** do mesmo `coach_results` quando o pt-BR chega.

### Fixed

- **`cls` / `cls1` / `cls2` na web** — `cls` limpa a tela, `cls1` limpa as frases
  do Live Captions, `cls2` limpa as da voz. O SQLite da sessão não é apagado;
  `l` ou Histórico trazem as frases de volta. Uma frase nova volta a aparecer.
- **Histórico na web** — `l` e o botão Histórico listam as frases já gravadas
  na sessão, não só as que estavam na tela.
- **Saída da web** — Ctrl+C ou Ctrl+Q encerra sem traceback do asyncio.
- **Live Captions** — a janela não fica mais abrindo e fechando, e uma linha
  parada não dispara rajada de pedidos ao Google.
- **Coach Grok timeout** — default `INTERVIEW_COACH_TIMEOUT_S` **60s** (era 25);
  retry 1× em timeout; mensagem clara no `view coach` quando a API falha (sem
  Spoken). Use `INTERVIEW_COACH_TIMEOUT_S=90` ou `coach provider groq` se precisar.
- **`view coach` follow** — não trava mais em palavras que o STT “não entende”:
  avanço é só por WPM (`.env`), não por reconhecimento de voz.

## [1.2.5] - 2026-09-01

Tag: [`v1.2.5`](https://github.com/rcoproc/livelingo2/releases/tag/v1.2.5).

**Highlights:** comando **`interview`/`iv`** (preset de entrevista + badge
**Interview Mode**), **Lista de comandos** navegável (grupos colapsáveis + Enter
preenche `#cmd`), tema Ctrl+P **persistente** e chrome TUI com tokens de tema.
Header mostra **`v1.2.5`**.

### Added

- **`interview`** (`iv`) — preset de entrevista: **som OFF**, **cam off**, **lc on**,
  **coach on**, painel Coach **minimizado** (barra fina); header com
  `- Interview Mode` até `interview off`; no log VOZ:
  `Use comando airespond de simulação para coach!` e
  `Use comando > python main.py view coach`.
- **Lista de comandos (aba / Novidades lê o CHANGELOG)** — browser TUI com lista
  em cima + descrição embaixo; grupos **Áudio · Frase · Idioma · Coach · Teclado ·
  Sessão** (Coach: `coach` / `airespond` / `interview` / `F7` / provider).

### Changed

- **Lista de comandos** — grupos **fechados** por padrão; **Enter** no cabeçalho
  expande/recolhe; **Enter** no comando preenche `#cmd` (Enter no app global não
  “rouba” mais a tecla do menu).
- **Tema (Ctrl+P)** — header do robô e faixa/quadro LC usam tokens de tema
  (`$warning` / `$surface` / `$primary`…) em vez de cores Tokyo Night fixas;
  a escolha fica em `.cache/tui_theme.txt` e é restaurada no próximo start.

### Security

- Bumped **`aiohttp` ≥ 3.14.3** (CVE-2026-69244 / 69243 / 59881; via `edge-tts`).
- Bumped **`nltk` ≥ 3.10.2** (CVE-2026-62383 symlink file read).
- Toolchain floor **`pip` ≥ 26.2** (CVE-2026-13346 doubly-encoded index URLs).
- `SECURITY_FLOORS` / README tables / CI (`pip>=26.2`) atualizados.

## [1.2.4] - 2026-09-01

Tag: [`v1.2.4`](https://github.com/rcoproc/livelingo2/releases/tag/v1.2.4).

**Highlights:** Coach persistido no SQLite (`coach_results`) + **`l`** no painel coach;
**`session-info`** / `si` com tabela de sessões (LC/VOZ/Coach + tamanho do DB);
**`enew [LANG]`** com destino tipado opcional. Header TUI mostra **`v1.2.4`**.

### Added

- **Coach no SQLite + comando `l`** — cada resposta bem-sucedida do Interview Coach
  (Spoken/SE/Arch/Trade-offs em **EN** e espelho **pt-BR**) é gravada em
  `coach_results` por sessão. O comando **`l`** lista o histórico no painel
  **coach** (além de LC e VOZ), com contagem `Coach: N` no cabeçalho.
- **`session-info`** (`sessioninfo` / `si`) — no painel **Sistema**, lista todas as
  sessões do SQLite em **tabela alinhada**
  (`CREATED_AT ID TITLE LC VOZ COACH TOTAL`), totais gerais e tamanho de
  `livelingo.db` (sem prefixo de data/hora repetido em cada linha).

### Changed

- **`enew [LANG] <texto>`** — destino opcional após o comando (fonte continua PT).
  Exemplos: `enew Olá` → PT→EN (default); `enew ES Bom dia` → PT→ES;
  `enew FR …` / `DE` / `IT` / `ZH` / `JA`. Código desconhecido de 2 letras
  (`XX …`) conta como texto. TTS troca a voz temporariamente para o destino.

## [1.2.3] - 2026-08-31

Tag: [`v1.2.3`](https://github.com/rcoproc/livelingo2/releases/tag/v1.2.3).

**Highlights:** **Interview Coach** (painel sob LC — respostas assertivas EN + espelho pt-BR),
multi-provider (**Grok / Groq / DeepSeek / Claude / Gemini**), contexto de cargo via
**`COACH.md`**, **`airespond`**, **`[go]`/F6** (flush / push-to-talk), playback Cable|fones
**paralelo**, **`SOUND_ON_PARALLEL`**, viewers destacados (`view lc|coach|voz`), mute **`[n]`**
sem modal, LC com fallback **MyMemory**, mic **WASAPI exclusive** opcional. Header TUI mostra
**`v1.2.3`** à direita na linha do robô.

### Added

- **Interview Coach** — painel `#log-coach` sob a coluna LC: em perguntas claras do
  LiveCaptions (ou manuais), sugere **Spoken EN** + bullets **SE** (Software Engineer) +
  **Arch** (Arquiteto) + parágrafo **Trade-offs**, depois **espelho pt-BR** (2 linhas em
  branco de separação). Comandos: `coach on|off|status|last|force|ask`, **F7**.
  Default OFF (`INTERVIEW_COACH_ENABLED`). Config: `INTERVIEW_*`, perfil opcional
  `INTERVIEW_CANDIDATE_PROFILE`.
- **Coach multi-provider (fase 2)** — `INTERVIEW_COACH_PROVIDER` /
  `coach provider <nome> [model]`:
  | Provider | Key |
  |----------|-----|
  | `grok` | `XAI_API_KEY` (alias `GROK_API_KEY`) |
  | `groq` | `GROQ_API_KEY` |
  | `deepseek` | `DEEPSEEK_API_KEY` |
  | `claude` | `ANTHROPIC_API_KEY` (alias `CLAUDE_API_KEY`) |
  | `gemini` | `GEMINI_API_KEY` (alias `GOOGLE_API_KEY`) |
- **`COACH.md` / `AGENT.md` context** — markdown na raiz do projeto (ou
  `INTERVIEW_COACH_CONTEXT_FILE`) com stack/cargo/constraints injetado no prompt;
  `coach context` / `coach context reload`. Exemplos: `COACH.md.example-java`,
  `-elixir`, `-ruby`, `-csharp`, `-golang`.
- **Coach Expandir/Restaurar** — maximiza o painel Coach na coluna LC (reflow wrap;
  oculta Expand do VOZ enquanto Coach está maximizado).
- **`airespond` / `air`** — digita pergunta PT ou EN; simula par LC + dispara Coach
  (Spoken sempre em inglês mesmo se a pergunta for em português).
- **`coach on` / `coach off`** — além de ligar/desligar a API, **mostra/oculta** o painel
  Coach (LC ocupa a coluna inteira quando OFF).
- **`[go]` / `.` / `flush` / F6** — force-flush do VAD: emite STT **agora** sem esperar
  `SILENCE_DURATION`. Com `LISTEN_PUSH_TO_TALK=true` (default), F6 arma escuta atenta
  → F6 de novo flush → mic OFF.
- **Viewers destacados** — `python main.py view lc|coach|voz`: painéis Textual
  read-only via `log_bus` (TCP localhost NDJSON). No viewer:
  - **Busca** estilo vim (`/texto`, `/n`, `/p`, aliases `find`/`s?`) + caixa inferior
  - **Ctrl+C** seleção · **Ctrl+Shift+C** / `a` / `copy` = copiar **tudo**
  - **Ctrl+S** / `e` / `export` = exportar `.md`
    (`YYYY-MM-DD_livelingo-view-<painel>.md` no CWD)
  - seleção amarela legível (não azul-marinho do Textual)
- **WASAPI exclusive capture** — `CAPTURE_WASAPI_EXCLUSIVE` trava o mic físico no
  Windows para Teams/Meet não compartilharem; `CAPTURE_EXCLUSIVE_FALLBACK` volta a
  shared se falhar. Guia: `docs/mic-exclusive.md`.
- **Lista de comandos (aba)** — entradas EN/pt-BR para `[go]`, F6, `[coach]`,
  `[airespond]`, F7, providers, mute sem modal, `COACH.md` e **`[view]`**
  (viewers avulsos + busca/cópia/export).
- **Badge de versão no header** — `v1.2.3` alinhado à direita na mesma linha do robô
  (bypass / reproduzindo / mudo / escuta forçada / idle).

### Changed

- **`MONITOR_PLAYBACK`** — Cable e fones recebem o TTS **em paralelo** (não 2× sequencial).
- **`SOUND_ON_PARALLEL`** — STT/Trad do próximo chunk enquanto o TTS anterior ainda toca
  (com `MUTE_CAPTURE_DURING_PLAYBACK=false` + fones + VB-Cable).
- **`TTS_MONITOR_CUE_LEAD_S`** — default **0.3s** (era 1.0) para first-audio mais rápido
  no Cable após o bip.
- **Mute `[n]`** — sem popup modal: header vermelho + bordas; logs e linha de comando
  continuam usáveis.
- **VOZ layout** — linha em branco entre SOURCE e TARGET; TARGET com ênfase
  (bold + fundo); labels Coach SE/Arch explicados na UI.
- **`enew`** — tradução tipada **sempre PT→EN** (ignora SOURCE/TARGET do par atual);
  prioridade na fila; TTS se som ON.
- **Coach system prompt** — exige 1–2 exemplos concretos faláveis no Spoken EN/pt-BR;
  usa o bloco de contexto do cargo como ground truth.

### Fixed

- **LC translate** — Google `TranslationNotFound` / 500 no deep-translator: fallback
  **MyMemory** + normalização de códigos (`br` / `pt-BR` → `pt`, etc.) para inverter
  EN→PT nas legendas.
- **Coach `auto` detector** — reconhece interrogativas com preâmbulo LC
  (“Specifically, what…”) e `?` em qualquer posição (não só no fim).
- **Paste multi-linha no `#cmd`** — wrap/cópia do LC colava só a 1ª linha; agora
  colapsa newlines em espaços numa única linha de comando.
- **`MUTE_CAPTURE_DURING_PLAYBACK=false`** — honrado de ponta a ponta (gate não fica
  fechado indevidamente quando o full-duplex está habilitado).
- **Viewer selection** — highlight azul-marinho do Textual escondia o texto; agora
  amarelo `#f0d78c` + texto escuro (igual à TUI principal).
- **Header `v1.2.3`** — badge em widget à direita (`#listen-header-ver`), não mais
  padding frágil no mesmo string do robô (sumia com emoji/width 0).

### Docs

- README (EN/pt-BR): release **v1.2.3**; Coach / `airespond` / F6–F7 / `COACH.md` /
  viewers / mic exclusive / knobs de latência e providers.
- `.env.example`: Interview Coach completo, `INTERVIEW_COACH_CONTEXT_FILE`,
  `CAPTURE_WASAPI_*`, `LISTEN_PUSH_TO_TALK`, `LOG_VIEW_*`, `SOUND_ON_PARALLEL`.
- `docs/mic-exclusive.md` — roteamento CABLE + WASAPI exclusive vs Meet/Teams.
- Exemplos de contexto: `COACH.md.example-{java,elixir,ruby,csharp,golang}`.

### Tests

- `tests/test_interview_coach.py` — detector, parse EN+pt-BR, `airespond`, contexto.
- `tests/test_interview_providers.py` — build/mock Grok/Groq/DeepSeek/Claude/Gemini.
- `tests/test_flush_listen.py` — force soft-end + dual-write paralelo.
- `tests/test_lc_translate.py` — MyMemory fallback + normalize lang.
- `tests/test_log_bus.py` — protocol / tee viewers.
- `tests/test_enew_typed.py` — `enew` PT→EN tipado.
- `tests/test_devices.py` — WASAPI exclusive helpers.
- `tests/test_command_help.py` — `[go]` / `[coach]` / `[sub]` / `[N]` no markdown.

## [1.2.2] - 2026-07-23

Tag: [`v1.2.2`](https://github.com/rcoproc/livelingo2/releases/tag/v1.2.2).

**Highlights:** **escuta estável** após TTS (hold/hangover/watchdog), **LiveCaptions off** no boot (`lc on`/`lc off`), **`[N]` escuta forçada** (voz baixa + bordas amarelas), **F11 freeze full-frame** da foto closed, **legendas burn-in** na vcam (`[sub]`), Sistema limpo por chunk + telemetria TTS (engine/first_chunk ms).

### Added

- **`[N]` force soft-listen** — capital **N** only (not mute `[n]`): VAD accepts low-volume speech
  (`FORCE_LISTEN_THRESHOLD_SCALE`, `FORCE_LISTEN_ONSET_BLOCKS`); TUI yellow borders on header,
  tabs, captions, command box; unmutes mic / leaves bypass as needed. **N** again restores normal energy VAD.
- **VCam TARGET subtitle burn-in** — `livelingo/webcam/subtitle.py` draws frosted footer bar with
  translated text on OBS Virtual Camera pixels (not Teams CC). Commands: **`[sub]`** / `sub on|off|status`,
  **`[cam sub]`**. Default OFF. Hold timer off by default (`WEBCAM_SUBTITLE_HOLD_S=0` → stays until
  next TARGET or `sub off`). Config: `WEBCAM_SUBTITLE*`, mirror for selfie, blur+veil footer.
- **F11 full-frame closed freeze** — freezes the entire virtual-cam frame with the closed-mouth photo
  (does **not** fullscreen the TUI). F10 remains face-plate only. `cam full` / help updated.
- **Sistema per-chunk reset** — each chunk clears the Sistema panel and reprints
  Languages|TTS|Sound|Mic + that chunk’s pipeline noise only (VOZ stays Heard/Translated clean).
- **TTS instrumentation** — synthesizers expose `engine_name` / `voice_label` (edge, piper, hybrid);
  timing line shows `engine=…` and `first_chunk Nms`; DB timing_json stores `tts_engine`, `tts_voice`,
  `tts_first_ms`.

### Fixed

- **Listen resume after TTS** — mic re-opens only after Cable audio finishes (or `[x]`), with
  hold count, hangover window, and self-heal watchdog so capture does not stay stuck muted.
- **F2 / bypass deadlock** — nested lock path uses re-entrant locking so bypass cut + passthrough
  no longer freezes the TUI mid-toggle.
- **LiveCaptions auto-start** — LC no longer starts on launch by default; use `lc on` / `lc off`.
- **Weak / long phrases** — VAD adaptive silence + STT filters tuned so soft or long monologues
  are less often clipped or hallucinated.
- **Closed-mouth auto-on-speech removed** — VAD no longer auto-applies the closed photo while you
  speak; only **F10** (face plate) / **F11** (full frame). `WEBCAM_CLOSED_AUTO` default `false`
  (legacy flag kept for status/help no-op).
- **Operational noise on VOZ** — abort/filter/STT/TTS errors and progress lines route to **Sistema**
  (`panel=app`); VOZ keeps phrase pairs only.
- **VOZ spacing** — blank row before Heard/Translated so pairs are not glued under LC logo/chrome.
- **Expandir VOZ** — expands width **and** collapses Live Captions strip + key-hint footer for
  more vertical room; Restaurar brings chrome back.

### Changed

- **`[g]` swap feedback** — yellow swap line and deferred-swap tips log on **Sistema** only.
- **Mute `[n]` docs** — case-sensitive: lowercase **n** = mute; capital **N** = force soft-listen.
- **Help catalog** — EN/pt-BR entries for `[N]`, `[sub]`, `[cam sub]`, F11 full-frame.

### Tests

- `tests/test_listen_resume.py` — hangover gate, suspend/resume, force soft-listen energy bar.
- `tests/test_lc_start_on_launch.py` — LC does not auto-start.
- `tests/test_closed_full_frame.py` — F11 full-frame plate.
- `tests/test_webcam_subtitle.py` — burn-in draw, footer flush, replace-not-stack, service toggle.
- `tests/test_ui_log_panels.py` — timing engine/first_chunk, `begin_chunk_sistema` clear.
- `tests/test_command_help.py` — `[N]` / `[sub]` in help markdown.
- `tests/test_vad_silence_adaptive.py`, `tests/test_stt_filter.py` — extended VAD/STT cases.

### Docs

- README (EN/pt-BR): release banner v1.2.2; `[N]`, F11, `[sub]` / vcam subtitles; closed photo
  is F10/F11 only (no VAD auto); listen-after-TTS notes.

## [1.2.1] - 2026-07-22

Tag: [`v1.2.1`](https://github.com/rcoproc/livelingo2/releases/tag/v1.2.1).

**Highlights:** webcam/TUI day-to-day polish after v1.1.0 — reliable **OBS Virtual Camera** open, **full-face F10 freeze**, **`[cam on]`/`[cam off]`** that truly free physical + virtual devices, cleaner TUI tab bar (F2/F5), bypass tips on **Sistema**, CI webcam unit tests with OpenCV headless, safer MediaPipe probe on Windows.

### Fixed

- **OBS Virtual Camera open** — exclusive producer lock (Stop Virtual Camera in OBS
  while LiveLingo streams); open vcam on the emit thread (no nested open zombies);
  retry while `[cam on]`; release vcam on disable; clearer Windows/OBS conflict hints.
- **`[cam off]` held the physical webcam** — capture loop only paused reads; LED/device
  stayed exclusive. Capture now mirrors emit: **release** `VideoCapture` on disable,
  re-open on `[cam on]`. Queues drained so re-enable does not flash a stale frame.
  Audio/STT/TTS paths untouched; worker threads stay idle for a fast re-enable.
- **Closed-mouth / F10 plate size** — freeze plate is **full face** (MediaPipe face
  oval or mouth-anchored ellipse forehead→chin), not a tiny mouth-only oval and not
  a full-frame rectangular paste. Snap preview (`cam snap closed`) draws the same
  region. Soft feather. Config: `WEBCAM_TEMPLATE_REGION_SCALE` (default `1.15`),
  `WEBCAM_TEMPLATE_FEATHER_PX` (24).
- **F10 / color cast** — luminance-only color match on template blend (no per-channel
  BGR scale → no “lipstick” red mouth).
- **Bypass `[b]` / F2 messages** — ON/OFF tips and errors route to the **Sistema**
  panel (`panel=app`), not VOZ/Tradução.
- **Webcam deps probe / FaceMouthROI** — lazy MediaPipe init; `check_webcam_deps`
  uses `importlib.util.find_spec` (avoids native crash on some Windows/Python builds
  when probing mediapipe at import time).
- **CI webcam unit tests** — GitHub Actions had no OpenCV → 8 failures
  (`No module named 'cv2'`, no-op blend/flip/marker). `requirements-dev.txt` now
  installs `opencv-python-headless`; graphics tests skip cleanly if OpenCV is absent.

### Changed

- **TUI F2 + F5 chips** — on the **same row as log tabs** (right side of `#tabs-list`).
  Removed dedicated `#bypass-row` that wasted a line above the logs.
- **Webcam open morph** — gentle lip warp only; **procedural virtual teeth paint
  removed** (poor position/quality). `WEBCAM_TEETH_*` config dropped.
- **`[cam on]` / `[cam off]` messaging** — clear device lifecycle (open/release
  physical + OBS Virtual Cam); idempotent on/off; help + `docs/webcam-lipsync.md`
  no longer claim “freeze last frame” on off.
- **Local STT first boot** — docs note that `WHISPER_MODEL=large-v3-turbo` on CPU
  blocks startup on Hugging Face download + load (prefer `small` for daily use).
- **`MouthTemplate.with_horizontal_flip`** — pure NumPy flip (no cv2 required for
  that helper).

### Docs

- README (EN/pt-BR): full-face freeze + `cam snap closed` steps; F2/F5 on tab bar;
  OBS exclusive-producer checklist; local Whisper `.env` notes.
- `docs/webcam-lipsync.md`: plate scale defaults, full-face behavior, OBS stop/start;
  `[cam off]` releases physical + virtual cam; `[cam on]` re-opens.

## [1.1.0] - 2026-07-22

Tag: [`v1.1.0`](https://github.com/rcoproc/livelingo2/releases/tag/v1.1.0).

**Highlights:** optional **webcam lip-sync → OBS Virtual Camera** so Teams sees your face with a closed mouth while you speak the source language and lip motion only while translated TTS plays on VB-Cable; **OBS Studio required** for the virtual camera driver; pre-TTS cue on headphones only; voice bypass `[b]` hard-cuts Cable TTS like `[x]`; F5 auto-scroll lock; runtime provider failover (HA).

### Added

- **Webcam lip-sync → virtual camera (optional)** — modular package `livelingo/webcam/`:
  capture (OpenCV) → MediaPipe mouth ROI + feathered mask → pluggable engine
  (`amplitude` CPU demo / `passthrough` / `onnx` CUDA|TRT|CPU) → `pyvirtualcam`
  (**OBS Virtual Camera** on Windows). TTS audio ring fed from the pipeline
  Cable-Out path (not loopback). 3-thread drop-old queues for low latency.
  Config `WEBCAM_*`; commands `[cam]` / `[cam on|off|status|snap closed|closed]`.
  Full guide: [`docs/webcam-lipsync.md`](docs/webcam-lipsync.md).
- **OBS Studio Virtual Camera (required for Teams video)** — install
  [OBS Studio](https://obsproject.com/), start **Virtual Camera** once (registers
  the Windows driver), then stop/quit OBS so LiveLingo can open the same device.
  Teams **Camera** = **OBS Virtual Camera**; Teams **Microphone** = **CABLE Output**.
  Video and audio stay separate: virtual cam = face only; VB-Cable = translated speech.
  Optional deps: `requirements-webcam.txt` (`opencv-python`, `mediapipe`, `pyvirtualcam`).
- **Closed-mouth photo template** — `cam snap closed` (or preview capture) stores a
  face plate under `.cache/webcam/`; soft warp/blend while you speak on the mic (VAD)
  so Teams does not see source-language lip motion. Hangover
  `WEBCAM_SPEECH_HANGOVER_S` (default 1.5s). **F10** / `cam closed` manual toggle;
  `cam closed auto` returns to VAD-driven mode.
- **Pre-TTS cue (headphones only)** — soft double-beep on `MONITOR_DEVICE` ~1s
  before translated TTS hits Cable/Teams (`TTS_MONITOR_CUE*`). Never written to
  CABLE Input. Cable stream is paused for the lead window so the bip cannot leak
  into the call.
- **F5 auto-scroll lock (TUI Tradução)** — toggles follow-to-bottom for **both** LC
  (left) and VOZ (right) panes. Default ON (green chip + footer `Auto↓ ON`). OFF
  freezes the viewport while lines still append. Click the chip or press **F5**.
  Documented in command-help (all langs).
- **Runtime provider failover / HA** — mid-session redundancy without killing the app:
  - **STT:** Groq primary → **local faster-whisper** on timeout/429/network.
  - **Translation:** Groq LLM primary → **Google Translate**.
  - Circuit breaker + config: `STT_FALLBACK`, `TRANSLATION_FALLBACK`,
    `FAILOVER_*`, `CIRCUIT_*`, `STT_WARMUP_LOCAL`, `FAILOVER_LOG` (see `.env.example`).
  - Module: `livelingo/failover.py`. System panel logs rate-limited `[ha] …` events.
- **Sistema log: chunk audio paths** — WAV path lines on the **Sistema** tab with
  `[Chunk N]` prefix for replay/debug.
- **Tests** — `tests/test_failover.py`, `tests/test_mouth_template.py`,
  `tests/test_webcam_audio_ring.py`; smoke imports for failover + webcam modules.

### Changed

- **Voice bypass `[b]` / F2** — first press behaves like `[x]` on Cable (suppress +
  force-interrupt + drain queue + close Player), then raw mic → CABLE without
  STT/translate. Second press leaves bypass and resumes listen/translate/TTS.
  In-flight chunk workers no longer re-arm TTS suppress while bypass owns Cable
  (fixes translation audio leaking into Teams during bypass).
- **Webcam → Teams reliability** — open virtual cam even if physical capture is
  slow/failed (placeholder); Windows `CAP_DSHOW`/`MSMF` fallbacks; try `obs`
  backend; richer `[cam status]` (`cap_ok`, `vcam`, `frames_sent`, `audio_rms`);
  loud missing-deps warn + Teams checklist (OBS cam + CABLE mic + `[s]`).
- **Player / monitor routing** — `MONITOR_PLAYBACK=false` (default) keeps full TTS
  on Cable only; monitor stream is not opened for cue-only setups. Pre-TTS cue
  uses a dedicated headphones OutputStream (`livelingo/monitor_cue.py`).
- **`post_log` / VAD speak / `GG`** respect F5 state for Tradução panes.
- **Help / F1 status lines** detect failover wrappers (LLM+Google / Groq+local HA badges).

### Docs

- README (EN) and README-ptbr: OBS Virtual Camera prerequisite, Teams camera+mic
  dual-device table, webcam install (`requirements-webcam.txt`), `[cam]` / F10
  commands, link to `docs/webcam-lipsync.md`.

## [1.0.0] - 2026-07-21

First stable release of **LiveLingo2** (fork of [roirude/LiveLingo](https://github.com/roirude/LiveLingo)).
Tag: [`v1.0.0`](https://github.com/rcoproc/livelingo2/releases/tag/v1.0.0).

**Highlights:** TUI with Tradução split **LC | VOZ**, Windows LiveCaptions, phrase translation cache (TM), dual-channel export, voice bypass, sentence-split, OWASP A06 dependency floors + GitHub Actions CI (pytest + pip-audit), README badges.

### Changed

- **Tradução split vertical (LC | VOZ)** — real dual log panes under the Tradução tab (replaces space-padded dual-rail **inside one widget** for TUI):
  - **Left:** stable LiveCaptions pairs only (`panel=lc` / `#log-lc`)
  - **Right:** VOZ chunks + all command output (`panel=main` / `#log`)
  - **Independent scroll** per pane (one channel no longer pushes the other out of view)
  - **Mouse-draggable sash** (║) to resize LC|VOZ width; double-click restores 50/50
  - **Captions bottom edge** (`═ ↕ captions ═`) — drag up/down between **Live Captions strip (top)** and **middle log tabs**; double-click restores default height
  - **Expandir / Restaurar** on the **right VOZ header** only (top-right of the VOZ log window)
  - Click a pane to focus it for `/` search, `gg`/`GG`, and **Ctrl+Shift+C** (copies the focused pane, not both)
  - `[cls]` clears LC + VOZ + Sistema; `[cls1]` / `[cls2]` clear left LC / right VOZ only
  - History list `[l]` reprints **into the matching pane** (LC → left, VOZ → right)
  - Classic terminal keeps the old space-padded dual-rail layout (`ui._rail_geometry` no-op pad when a TUI sink is set)
- **Log sink panels** — `ui` now routes `main` | `lc` | `app` (`_normalize_panel`; aliases: `captions`/`livecaptions` → `lc`, `sistema`/`system` → `app`).
- **LiveCaptions final pairs** — `live_caption_block` / LC commit fallback emit to `panel="lc"` (no longer pollute VOZ).
- **Audio path lines** — empty / missing WAV no longer prints “not generated yet — use r / rN” or a second missing line; omit the line when path is empty (sound OFF / TTS skipped); known path still prints full `audio:` even if file not on disk yet.
- **Bypass badge (TUI)** — compact **F2** chip (with **F5** auto-scroll) on the
  **log tabs row** (right side; not a separate strip above the tabs). Click /
  **F2** / `[b]` still toggle voice bypass. Full-log copy remains **Ctrl+Shift+C** only.
- **UI language codes** — `SOURCE_LANG` aliases `br` / `bra` map to `pt` for TUI chrome / audio i18n labels.

### Added

- **`cls1` / `cls2`** — clear one Tradução column: `cls1` = left LiveCaptions (LC), `cls2` = right VOZ; `cls` still clears LC + VOZ + Sistema. Documented in menu, command-help tab (EN/pt), and READMEs.
- **GitHub Actions CI** — [`.github/workflows/ci.yml`](.github/workflows/ci.yml): on push to `main`/`master` and on PRs, runs dependency security (`check_deps_security.py --project-only --fail-on vuln`) + `pytest` on Python **3.10** and **3.12**. README badges (EN/pt-BR): live CI status, Python, tests, security, MIT license.

### Security

- Bumped `python-dotenv` to **≥1.2.2** (CVE-2026-28684 symlink rewrite).
- Bumped `requests` to **≥2.33.0** (CVE-2026-25645 temp zip extract path).
- Pinned transitive `urllib3` floor **≥2.7.0** (decompress / DoS advisories).
- Added `scripts/check_deps_security.py` (OWASP A06 / pip-audit + outdated).
- Added unit tests under `tests/` (security floors, translate/LLM/STT mocks, import smoke).

### Added

#### Windows LiveCaptions (inbound)

- **LiveCaptions strip (TUI)** — scrapes Windows 11 LiveCaptions via UI Automation (`uiautomation`) into a fixed strip **above** the log tabs (original + translated). Independent of mic→Whisper→TTS. Module: `livelingo/livecaptions.py`.
- **LiveCaptions config** — `LIVE_CAPTIONS_ENABLED` (default on), `LIVE_CAPTIONS_HIDE_WINDOW`, `LIVE_CAPTIONS_KILL_ON_EXIT`, `LIVE_CAPTIONS_POLL_MS`, `LIVE_CAPTIONS_MAX_IDLE` / `MAX_SYNC`, `LIVE_CAPTIONS_PARTIAL_INTERVAL_S`, `LIVE_CAPTIONS_LOG` (final pairs → Tradução). Language: `LIVE_CAPTIONS_INVERT_LANGS` (default **true** so voice BR→EN ⇒ captions EN→BR) or explicit `LIVE_CAPTIONS_SOURCE_LANG` / `LIVE_CAPTIONS_TARGET_LANG`.
- **LiveCaptions commands (`lc …`)** — runtime control:
  - `lc` — toggle pause/resume of caption translation
  - `lc on` / `lc off` — resume / pause
  - `lc show` / `lc restore` — restore OS LiveCaptions window
  - `lc hide` — hide/minimize LiveCaptions window
  - `lc status` — service snapshot (status / paused / hidden / error)
- **LC → session history** — stable/final caption pairs stored as chunks with `timing.source=livecaptions` (partials stay strip-only when log is on).

#### Dual-rail log & list

- **Dual-rail Tradução layout** — **left rail** (magenta/cyan): LiveCaptions entrada `[LC N]`; **right rail** (yellow/blue): LiveLingo VOZ mic+TTS `[Chunk N]`. VOZ nudged ~15 cols left for readability. Shared geometry in `ui._rail_geometry` (list `l` matches live chunks).
- **History list (`l`) dual rail** — same LC ◄ / VOZ ► layout; counts `LC entrada` vs `VOZ mic`; meta (timing, audio, comments) stays inside each rail (no wrap to the left edge).
- **Lang labels** — short UI codes (`pt` → **BR**, else upper); LC uses caption pair, VOZ uses `SOURCE`/`TARGET`.

#### Phrase cache (TM) & import

- **Phrase translation cache (TM)** — optional exact **full-sentence** memory across **all sessions** (not session-scoped). SQLite `translation_pairs` + in-memory LRU. Lookup key: `(SOURCE_LANG, TARGET_LANG, normalized heard)`. **HIT** skips Google/LLM; **MISS** translates live then stores. Config: `PHRASE_CACHE`, `PHRASE_CACHE_SIZE`, `PHRASE_CACHE_WARMUP`, `PHRASE_CACHE_LOG` in `.env`. Timing field `translate_cache` for latency A/B.
- **LC dual-direction store** — when LiveCaptions commits a final pair (e.g. **EN→PT**), also stores the **inverted** pair (**PT→EN**, same texts swapped). Config: `PHRASE_CACHE_LC_ALSO_REVERSE` (default true). Warm-up loads both directions so voice in Portuguese can HIT phrases learned from English captions.
- **Phrase-cache commands (`pc …`)** — runtime control without restart:
  - `pc` / `pc status` — stats (hits/misses/hit rate/mem) + last event
  - `pc on` / `pc off` — enable/disable cache (A/B vs live LLM)
  - `pc force` — next chunk ignores HIT, live translate, overwrites pair (history kept for undo)
  - `pc last` — review last HIT/MISS/store (source + target)
  - `pc good` / `pc bad` — mark quality of last pair
  - `pc undo` — restore previous target from `translation_pairs_history`
  - `pc backup` — JSON snapshot under `.cache/phrase_cache_backups/` (+ `phrase_cache_latest.json`)
  - `pc restore` / `pc restore <path.json>` — restore pairs (auto backup before restore)
  - `pc import <file.csv> [reverse]` — import CSV into TM
- **CSV import into phrase cache** — `python -m livelingo.import_phrase_csv exported1.csv` (`--dry-run`, `--source-lang en`, `--also-reverse`). Columns `SourceText` / `TranslatedText` / `TargetLanguage`; **dedupe** via `UNIQUE(source_lang, target_lang, source_norm)`; skips empty and src≈tgt; pre-import JSON backup. Typical export direction **EN→PT**; use `reverse` for **PT→EN**.
- **CACHE / LIVE badges (Tradução tab)** — with cache enabled: `Translated [CACHE]:` (magenta) vs `Translated [LIVE]:` (cyan). With cache off: plain `Translated:`.
- **Cache inventory on TUI startup** — under the “Audio OFF…” tip on Tradução: pairs count, ~words src/tgt, per-direction breakdown (e.g. `EN→PT`), quality marks, mem size, ON/OFF.
- **Cache inventory on F1 help** — same summary appended at the end of F1 output on the **Sistema** tab.
- **Fast warm-up** — loads pairs into RAM only (no bulk SQLite upsert of every historical chunk on start).

#### Replay & audio commands

- **Replay Heard (`rs` / `rsN`)** — like `r`/`rN` but TTS from **Heard** (source) text with a default `SOURCE_LANG` voice; separate cache `chunk_N_heard.wav` (does not overwrite translated `r` WAV).
- **Replay auto sound ON** — `r` / `rN` / `rs` / `rsN` turn sound ON if it was OFF (log tip + UI badge).
- **Replay always prints WAV path** — after `r` / `rN` / `rs` / `rsN` (cache hit or on-demand TTS), shows full host path `audio: C:\…\chunk_N.wav` (or `chunk_N_heard.wav` for `rs`).
- **Blank lines after key status messages** — after bypass OFF (`[b]`), sound menu line (`[s]`), mic menu line (`[n]`), and after replay blocks (`r`/`rs`).

#### Export & AI summary

- **Export (`c`) dual-channel Markdown** — chronological body tags **`[LC N] LiveCaptions`** vs **`[Chunk N] LiveLingo VOZ`**; VOZ includes audio path when present; legend at top; totals split LC / VOZ.
- **Export annexes** — after the main body: **Anexo — só LiveCaptions** and **Anexo — só LiveLingo VOZ** (easy split for post-processing).
- **Chunked AI meeting summary** — `generate_meeting_summary` splits long transcripts to respect Groq TPM/size limits; config `SUMMARY_MAX_INPUT_TOKENS` (default 4000). Clearer errors on 413/429 “too large”.

#### TUI UX

- **Mic mute modal (`n`)** — when the mic is muted, a **centered red popup** (white text) overlays the TUI without closing it. Sole action: press **`n`** again (hint: `desmutar o microfone - Cmd n`). Header still shows MUTED. Classic CLI keeps log lines only.
- **Pipeline activity bar (command row)** — left of the command box: live stages **Mic → STT → Trad → TTS → Out** (Cable). Active step pulses (color + ●/◉); completed steps turn green; idle returns to soft Mic. **LC** chip appears when LiveCaptions is live/translating (magenta). Bypass mode shows `BYPASS→Out`. Driven by VAD + `chunk_progress` + playback loop.
- **Full WAV path on one line** — chunk `audio:` lines show the complete host path (no middle `…` truncation), **single line**, right-aligned in the log content width (list `l` + live VOZ).
- **TUI start compact (`TUI_MINIMAL`)** — open already compact (menu strip hidden; command line stays). Same as pressing F4 / `[u]` once at launch.
- **Vim-style log search** — `/text`, `/n`, `/p` (and aliases `find text`, `find:text`, `s?text`) on the active log tab; yellow/orange highlights; works on all four tabs.
- **Slash key fix (command bar)** — WT/WSL/ABNT2 `slash` without `character` now inserts `/`.
- **Word-delete on hold** — hold Backspace/Delete accelerates to whole-word erase; `Ctrl+Backspace` / `Ctrl+W` / `Ctrl+Delete` always word-level.
- **Bypass badge (left of command bar)** — white **(Translated audio)** / green **(Your voice)** (i18n); click = `[b]`. Rounded frame aligned with command chrome.
- **TTS badge style (right of command bar)** — black fill, blue `$accent` border (same as command box), white text.
- **Heard / Translated column align** — phrase text after `:` starts on the same column for both lines (pads `Heard:` to `Translated [CACHE]:` width).
- **Auto-select Tradução on mic speech** — VAD speech start focuses the Tradução tab if another tab was active.
- **Tradução auto-scroll** — new log lines re-enable follow-to-bottom (after `/` search or `gg`).
- **Novidades / What's New tab (TUI)** — third log tab loads the project root `CHANGELOG.md` (Markdown). Tab title follows `SOURCE_LANG`.
- **Lista de comandos / Command list tab (TUI)** — fourth log tab: all menu commands **grouped** with full descriptions in `SOURCE_LANG`, A–Z, Markdown (`livelingo/command_help.py`). Includes `lc …`, `pc …`, `rs`/`rsN`, `/` search, dual-rail `l`, export `c`, etc. Refreshes on `[g]`.
- **CLI `--list-sessions`** — list every saved session (same line format as menu option `[2] RESUME`) and exit. Example: `livelingo --list-sessions`.
- **CLI `--help` / `-h`** — English usage for all CLI flags with short explanations and sample outputs; then exit.
- **CLI `-v`** — alias for `--verbose` (detailed debug logs).
- **TUI log tabs** — **Tradução**, **Sistema**, **Novidades** (`CHANGELOG.md`), **Lista de comandos**. `F3` cycles all four.
- **Typed new translation (`enew`)** — `enew <text>` queues a chunk without mic/STT; TTS follows current sound mode (`[s]` ON → audio).
- **Voice bypass (`b` / `bypass` / `hot`)** — toggle: raw mic → `OUTPUT_DEVICE` (VB-Cable) without STT/translate; pauses listen-to-translate. Header shows `BYPASS [b]`. For speaking English (or any language) live into Teams.
- **Sentence-early emit (`SENTENCE_SPLIT`)** — short pause after min speech emits a phrase as its own chunk (STT+translate+UI) while still listening; does not wait for the full monologue. Config: `SENTENCE_SILENCE`, `SENTENCE_MIN_SPEECH`, `SENTENCE_SPLIT_OVERLAP`, `SENTENCE_SPLIT_SOUND_OFF_ONLY` (default: sound-OFF only).
- **Compact UI (`u` / `ui` / `compact` / `F4`)** — hides the command menu strip; command line stays. Safe host-window height resize (CSI + `MoveWindow` only; no console buffer thrash).
- **Edit prefill (TUI)** — `[e]` / `[eN]` pre-fills the command field with the current sentence text.
- **Utility list commands** — `ld` runs `python list_devices.py` into the log; `lav` runs `edge-tts --list-voices`; `lv` same with filter `en-US|en-GB|es-ES|es-MX|fr-FR` (Python filter, no shell pipe).
- **Change TTS voice (`ctts`)** — one-liner `ctts en-US-AndrewMultilingualNeural` or prompt; validates ShortName via edge-tts catalog; applies to upcoming synthesis only.
- **TUI polish (Textual)** — fixed header with robot + `g(swap) SRC→TGT t(target)` + audio status; full-width pack menu; command box with outer border (`#cmd-box`); labels/placeholder follow `SOURCE_LANG` (i18n). Classic CLI via `UI_MODE=classic`.
- **Log selection & copy** — click-drag character selection in the scrollable log; `Ctrl+C` copies selection; `Ctrl+Shift+C` copies the full log (Windows/WSL clipboard).
- **Bypass via F2** — white/green badge left of the command box toggles voice bypass; **F2** (Footer shortcut) same as click / `[b]`. Full-log copy is **Ctrl+Shift+C** only.
- **Command history** — `↑` / `↓` in the command field walks previous commands (persisted under `.cache/cmd_history.txt`).
- **F1 help** — reprints startup banner, devices, engines, and tips into the **Sistema** tab (opens that tab); Tradução stays for phrase logs only.
- **Screenshot (command palette)** — saves SVG under `.cache/screenshots/`, rasterizes to PNG (Chrome/Edge headless, ImageMagick, or optional cairosvg), and copies the **image** to the Windows clipboard (`SetDataObject` + STA PowerShell from WSL/host).
- **Chunk comments** — `co` / `coN` / `coN text` attach free-text notes to a chunk (SQLite `chunk_comments`, shown on `l` with `#id`); `codN` deletes by primary key.
- **Clear log (`cls`)** — clears both TUI log panels (classic: clears the terminal).
- **List source/target only** — `lo` lists heard (source) lines; `lt` lists translated (target) lines.
- **Log navigation** — `gg` / `gt` (go top) jumps to the start of the active log tab and turns auto-scroll off; `GG` / `gf` (go bottom) jumps to the end and re-enables auto-scroll. `GG` is case-sensitive (vim-style).
- **Resume by session id** — `python main.py <session_id>` / `livelingo <session_id>` skips the session picker; session id is shown on exit.
- **TUI mode (`UI_MODE=tui`, default)** — Textual full-screen UI: dual scrollable logs, command input, fixed listen bar. Requires `pip install textual`.
- **Live TTS default OFF** — translation audio starts muted (text-only); enable with `[s]`. Robot status highlights áudio OFF/ON. Replay `[r]` still re-enables sound when needed.
- **Audio file references** — each chunk log and command `l` show `audio:` (**full** absolute host path, one line); `a`/`aN` copy path; `p`/`pN` open Explorer on the WAV. WSL `/mnt/c` → `C:\` conversion. WAV is written **synchronously** before the path is shown (no false “missing” after playback).
- **Set TARGET language (`t`)** — prompt or one-liner `t EN` / `t en` for EN/PT/ES/FR/DE/IT/ZH/JA; **input forced to UPPERCASE** in this command only; updates `TARGET_LANG` + translator + TTS voice; SOURCE/STT unchanged.
- **Dev auto-reload** (`dev_reload.py`) — watch project `*.py` and restart `main.py` on save. Optional `--verbose` / `--debounce`.
- **Language swap (`g`)** — invert `SOURCE_LANG` ↔ `TARGET_LANG` at runtime (STT + translator + TTS). Yellow menu line shows the pair. Optional `TTS_VOICE_ALT`. Does not rewrite historical chunks.
- **Command priority over listen icons** — listening animation yields on keypress and stays paused for the full command.
- **Mute capture during TTS** (`MUTE_CAPTURE_DURING_PLAYBACK`, default on) — STT gate while TTS plays + `MUTE_CAPTURE_HANGOVER_MS`; breaks speaker→mic loops. Coexists with `[n]`.
- **Mic mute (`n`)** — Windows Core Audio mute (`pycaw` / `comtypes`) + app capture gate; graceful app-only gate when COM is unavailable. TUI: centered red unmute modal (see TUI UX).
- **Stop playback (`x`)** — interrupt current TTS and drop remaining queued audio.
- **Sound OFF mode (`s`)** — STT + translation without live TTS; optional full TTS skip (`TTS_SKIP_WHEN_MUTED`).
- **Parallel sound-OFF workers** — sentence/paragraph-split chunks in parallel with ordered display (`SOUND_OFF_PARALLEL` / `SOUND_OFF_WORKERS`).
- **On-demand TTS for replay** — `[r]` / `[rN]` synthesize and cache WAV when a chunk has text but no audio.
- **STT hallucination filter** (`livelingo/stt_filter.py`) — drop pure silence credits and strip trailing credit tails.
- **Session chunk performance metrics** — `created_at` + timing JSON in SQLite.
- **History list (`l`)** — timing/timestamp, optional comments with `#id`; header rules fit log panel width.
- **Export (`c`) word counter** — multi-syllable content words on source text (excludes common stopwords).
- **Streaming UI** — live LLM translation tokens with single-line stream updates; print lock for parallel workers.
- **Piper / hybrid TTS, Silero VAD, synonyms (`o`)** — engines/helpers; synonym output uses Rich/ANSI colors (markdown stripped for display).
- **Interactive menu** — full-width pack layout (TUI) / two-column classic layout.
- **Startup language/voice checks** — warn on `STT_INITIAL_PROMPT` vs `SOURCE_LANG`, or `TTS_VOICE` locale vs `TARGET_LANG`.
- **Docs** — README (EN/pt-BR) and changelog for TUI commands, dual logs, bypass, sentence split, Teams/Meet routing.

### Changed

- **Markdown export (`c`)** — channel-aware LC vs VOZ body + annexes; VOZ audio path; no timing/date in the file body; word counter still on source text.
- **History list (`l`)** — dual-rail layout (was single-column hang-indent); LC/VOZ counts in header.
- **Live VOZ chunks** — render on the **right rail** (aligned with list `l`); optional CACHE/LIVE badge on target line.
- **AI export summary** — multi-request chunking when transcript exceeds `SUMMARY_MAX_INPUT_TOKENS` (avoids Groq free-tier size/TPM failures).
- **Pipeline stage logs** — `chunk_progress` / listen VAD / timings / live audio paths go to the **Sistema** tab; Tradução keeps phrase lines + command output. Stage detail text is no longer hard-truncated at 45 chars in TUI.
- **Chunk spacing** — one blank line between consecutive Heard/Translated blocks (not two).
- **`ctts`** — modal/click popup removed (could freeze the TUI); command-line only (`ctts <ShortName>` or prompt).
- **TUI command chrome** — command field in `#cmd-box` with round border; `#bottom` not docked with Footer (avoids overlap clipping left/right borders).
- **Capture VAD** — longer preroll, onset gap tolerance, more sensitive onset threshold; soft-mute pads preroll with silence (no TTS echo in lead-in).
- **TUI screenshot path** — palette “Screenshot” no longer only prints a file path: also produces PNG and puts image data on the OS clipboard.
- **VERBOSE-gated logs** — STT/hallucination/processing chatter respects `--verbose` / `VERBOSE`.
- **Capture VAD** — adaptive silence, sentence/paragraph early emit, drop near-silent tail chunks.
- **Pipeline ordered release** — sync `_next_release` when toggling sound so muted chunks still publish Heard/Translated.
- **DB schema** — `chunks.created_at`, `chunks.timing_json`, `chunk_comments`, `translation_pairs` (+ history) with migration on `init_db()`.
- **Config / `.env.example`** — document `MUTE_CAPTURE_*`, `SENTENCE_*`, `PHRASE_CACHE_*` (incl. `PHRASE_CACHE_LC_ALSO_REVERSE`), `LIVE_CAPTIONS_*`, `TUI_MINIMAL`, STT prompt language rule, TTS locale must match `TARGET_LANG`.
- **edge-tts factory** — log active voice on startup; warn on locale mismatch.
- **Deps** — optional `uiautomation` on Windows for LiveCaptions scrape.
- **F2 shortcut** — **F2** is voice bypass (not full-log copy); full log remains **Ctrl+Shift+C**.

### Removed

- **Vendored `LiveCaptions-Translator/` + `.zip`** — reference C# project no longer needed; LC uses built-in `livelingo/livecaptions.py` + Windows Live Captions + `uiautomation` only.

### Fixed

- **Long phrases cut mid-thought** — VAD no longer treats short breaths as end-of-turn / end-of-sentence so eagerly:
  - `SOUND_OFF_SILENCE_DURATION` is a **base** for end-of-turn silence (still adaptive), not a hard cap that forced ~0.7s cuts.
  - Early sentence-split silence **scales up** with monologue length (`SENTENCE_SILENCE_SCALE_MAX`).
  - Safer defaults: `SENTENCE_SILENCE≈0.95`, `SENTENCE_MIN_SPEECH≈2.5`, `SOUND_OFF_SILENCE_DURATION≈1.8`.
- **Mic unmute in TUI (`n`)** — no longer calls missing `LiveLingoApp.start()` (classic indicator only).
- **Log wrap on inactive tab** — inactive TabPane no longer bakes lines at ~20 columns; safe render width for both logs.
- **List (`l`) header rules** — `===` lines fit the log panel (`panel_width` / `rule_line`).
- **Command box crushed / missing side borders** — Footer no longer overlaps `#bottom`; outer `#cmd-box` draws the full border.
- **Compact UI (`u`/`F4`)** — no console buffer resize thrash (ghost UI / dead tabs); safe window height via CSI + `MoveWindow` only.
- **False “audio missing”** — path was shown before the WAV hit disk; persist is now synchronous in the finalize path.
- **Screenshot clipboard empty on Windows/WSL** — use PowerShell full path + `-STA` + `Clipboard.SetDataObject(..., $true)`; fix Chrome headless `--default-background-color` hex so PNG rasterization succeeds.
- **F1 / log indent** — TUI log sink respects `indent` so help/banner lines align.
- **Session resume argv** — do not treat `main.py` as a session id when wrappers pass the script path.
- **Session picker “back”** — resume/delete accept `0` / `back` / `voltar`.
- **Mic mute freezes listen UI** — `[n]` pauses capture and listen icons; unmute resumes.
- **`[g]` mid-translation** — swap deferred until in-flight chunk finishes; press `g` again to cancel pending.
- **Whisper farewell hallucinations** — filter goodbye / boa noite / tchau / etc. after speech + room noise.
- **Portunhol / wrong Heard language** — startup warns when STT prompt language conflicts with `SOURCE_LANG`.
- **TTS accent mismatch** — warn when `TTS_VOICE` locale does not match `TARGET_LANG`.
- `[r]` / `[rN]` with sound OFF: auto re-enable sound and play.
- Translation UI missing after Sound ON → OFF (ordered publisher cursor).
- Parallel workers interleaving filter messages with Heard/Translated (print lock).
- Streaming overwrite corrupting long wrapped monologue lines.
- Menu columns misaligned after longer command labels.

## [0.1.0] — 2026-07-16

### Added

- Initial LiveLingo baseline (prior commits on this branch): SQLite sessions, interactive commands, Groq cloud STT, AI export summary.

[Unreleased]: https://github.com/rcoproc/livelingo2/compare/v3.0.0...HEAD
[3.0.0]: https://github.com/rcoproc/livelingo2/releases/tag/v3.0.0
[1.2.5]: https://github.com/rcoproc/livelingo2/releases/tag/v1.2.5
[1.2.4]: https://github.com/rcoproc/livelingo2/releases/tag/v1.2.4
[1.2.3]: https://github.com/rcoproc/livelingo2/releases/tag/v1.2.3
[1.2.2]: https://github.com/rcoproc/livelingo2/releases/tag/v1.2.2
[1.2.1]: https://github.com/rcoproc/livelingo2/releases/tag/v1.2.1
[1.1.0]: https://github.com/rcoproc/livelingo2/releases/tag/v1.1.0
[1.0.0]: https://github.com/rcoproc/livelingo2/releases/tag/v1.0.0
[0.1.0]: https://github.com/rcoproc/livelingo2/releases/tag/v0.1.0
