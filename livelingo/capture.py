"""
capture.py
==========
Microphone capture. Reads 16 kHz mono float32 audio from the selected input
device and emits "chunks" (numpy arrays) onto a queue for the processing stage.

Two modes (config.VAD_ENABLED):
  * VAD mode (default): an energy-based voice-activity detector groups audio
    into natural utterances — a chunk is emitted once you pause talking, or
    when MAX_CHUNK_DURATION is reached.
  * Fixed mode: a chunk is emitted every CHUNK_DURATION seconds.

The recorder runs in its own thread and stops cleanly when `stop_event` is set.
"""

import queue
import threading
from collections import deque
from datetime import datetime

import numpy as np

# Lazy: PortAudio may be missing in CI/WSL headless — only needed in run().
sd = None


def _sounddevice():
    """Import sounddevice on first use (keeps unit tests importable without PortAudio)."""
    global sd
    if sd is None:
        import sounddevice as _sd

        sd = _sd
    return sd


def _rms(block):
    """Root-mean-square energy of a float32 block (proxy for loudness)."""
    if block.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(block, dtype=np.float64))))


class Recorder:
    def __init__(
        self,
        config,
        device_index,
        chunk_queue,
        stop_event,
        on_listening=None,
        paragraph_split_enabled=None,
        shorter_end_enabled=None,
        capture_should_run=None,
    ):
        self.cfg = config
        self.device = device_index
        self.chunk_queue = chunk_queue
        self.stop_event = stop_event
        self.on_listening = on_listening  # optional callback(bool is_speaking)
        self.paragraph_split_enabled = paragraph_split_enabled
        self.shorter_end_enabled = shorter_end_enabled
        # Pipeline policy: True = escuta must stay open (self-heal if gate stuck).
        # Only [n] app-mute / bypass / TTS-hold should return False.
        self.capture_should_run = capture_should_run
        # App-level mic gate ([n]). When cleared, blocks are still read (avoid
        # PortAudio overflow) but never emitted as speech chunks.
        self._capture_enabled = threading.Event()
        # Push-to-talk (LISTEN_PUSH_TO_TALK): start closed until F6 arms listen.
        if bool(getattr(config, "LISTEN_PUSH_TO_TALK", True)):
            self._capture_enabled.clear()
        else:
            self._capture_enabled.set()
        # [N] force soft-listen: accept low-energy speech (not only loud voice).
        self._force_soft_listen = threading.Event()
        # Drop in-progress VAD utterance immediately (language swap [g], etc.).
        self._abort_utterance = threading.Event()
        # [go]/F6: end current utterance NOW (emit → STT), skip silence wait.
        self._force_end_utterance = threading.Event()
        # PTT: ignore VAD silence end until manual flush (2nd F6).
        self._hold_until_manual_flush = threading.Event()
        # Optional callback() after a manual flush emit (pipeline disarms PTT).
        self.on_manual_flush_emitted = None
        # True while VAD has an open speech buffer (onset..end).
        self._in_speech = threading.Event()
        # [b]/F2 bypass: release InputStream so passthrough can open the mic
        # (dual exclusive open freezes PortAudio on Windows).
        self._stream_suspend = threading.Event()
        self._stream_held = threading.Event()  # set while InputStream context live
        # After exclusive open fails once, stay on shared for this recorder life.
        self._force_shared_capture = False

        self.sample_rate = config.SAMPLE_RATE
        self.block_frames = max(1, int(config.SAMPLE_RATE * config.BLOCK_DURATION))
        # Longer preroll = less first-syllable clipping when VAD fires late.
        self.preroll_blocks = max(
            1, int(getattr(config, "PREROLL_DURATION", 0.5) / config.BLOCK_DURATION)
        )
        self.silence_blocks_needed = max(
            1, int(config.SILENCE_DURATION / config.BLOCK_DURATION)
        )
        # Require sustained energy before "speech started" (laptop noise filter).
        self.onset_blocks = max(1, int(getattr(config, "VAD_ONSET_BLOCKS", 2) or 2))
        # Allow brief dips during onset without resetting the counter (soft PT
        # unstressed starts: "está", "vocês", "e", …).
        self.onset_gap_blocks = max(
            0, int(getattr(config, "VAD_ONSET_GAP_BLOCKS", 2) or 0)
        )
        self.min_speech_frames = int(config.MIN_SPEECH_DURATION * config.SAMPLE_RATE)
        self.max_chunk_frames = int(config.MAX_CHUNK_DURATION * config.SAMPLE_RATE)
        self.fixed_chunk_frames = int(config.CHUNK_DURATION * config.SAMPLE_RATE)
        self.rolling_chunk_frames = int(
            getattr(config, "ROLLING_CHUNK_DURATION", 2.5) * config.SAMPLE_RATE
        )
        self.rolling_overlap_blocks = max(1, int(0.15 / config.BLOCK_DURATION))
        self.split_overlap_blocks = max(
            1, int(getattr(config, "VAD_SPLIT_OVERLAP", 1.5) / config.BLOCK_DURATION)
        )
        # Early split thresholds: sentence-scale (fast per-phrase) or legacy paragraph.
        if getattr(config, "SENTENCE_SPLIT", False):
            early_silence = float(getattr(config, "SENTENCE_SILENCE", 0.55) or 0.55)
            early_min = float(getattr(config, "SENTENCE_MIN_SPEECH", 1.0) or 1.0)
            early_overlap = float(
                getattr(config, "SENTENCE_SPLIT_OVERLAP", 0.25) or 0.25
            )
        else:
            early_silence = float(getattr(config, "PARAGRAPH_SILENCE", 1.0) or 1.0)
            early_min = float(getattr(config, "PARAGRAPH_MIN_SPEECH", 5.0) or 5.0)
            early_overlap = float(
                getattr(config, "PARAGRAPH_SPLIT_OVERLAP", 0.3) or 0.3
            )
        self.paragraph_silence_blocks = max(
            1, int(early_silence / config.BLOCK_DURATION)
        )
        self.paragraph_min_frames = int(early_min * config.SAMPLE_RATE)
        self.paragraph_overlap_blocks = max(
            1, int(early_overlap / config.BLOCK_DURATION)
        )
        self._silero = None
        if getattr(config, "VAD_MODE", "energy") == "silero":
            try:
                from .vad_silero import SileroVAD

                self._silero = SileroVAD(
                    sample_rate=config.SAMPLE_RATE,
                    threshold=getattr(config, "SILERO_VAD_THRESHOLD", 0.45),
                )
            except Exception as exc:
                import warnings

                warnings.warn(
                    f"Silero VAD unavailable ({exc}); falling back to energy VAD."
                )

    def _block_is_speech(self, block, in_speech=False):
        if self._silero is not None and not self._force_soft_listen.is_set():
            return self._silero.is_speech(block)
        threshold = float(self.cfg.SILENCE_THRESHOLD)
        # [N] force soft-listen: ignore loud-voice requirement (very low bar)
        if self._force_soft_listen.is_set():
            fl_scale = float(
                getattr(self.cfg, "FORCE_LISTEN_THRESHOLD_SCALE", 0.12) or 0.12
            )
            fl_scale = min(0.5, max(0.02, fl_scale))
            threshold *= fl_scale
            if in_speech:
                hangover = getattr(self.cfg, "VAD_SPEECH_HANGOVER", 0.65)
                threshold *= min(1.0, float(hangover) * 0.85)
            return _rms(block) > threshold
        if in_speech:
            # Hysteresis: stay in "speech" through brief dips between words/sentences.
            hangover = getattr(self.cfg, "VAD_SPEECH_HANGOVER", 0.65)
            threshold *= float(hangover)
        else:
            # More sensitive while waiting for onset so soft / unstressed PT
            # openers ("eu acho", "está", "vocês") still count — not only
            # punchy lines like "E aí vai encarar".
            onset_scale = float(
                getattr(self.cfg, "VAD_ONSET_THRESHOLD_SCALE", 0.55) or 0.55
            )
            onset_scale = min(1.0, max(0.30, onset_scale))
            threshold *= onset_scale
        return _rms(block) > threshold

    def _silence_blocks_to_end(self, total_frames):
        """
        Blocks of silence required to *end* an utterance (final flush).

        When sound is OFF, SOUND_OFF_SILENCE_DURATION is used as the **base**
        (not a hard ceiling). Adaptive scaling still grows the required pause
        during long monologues so thinking breaths do not cut the speaker off.
        (Previously `min(adaptive, sound_off)` capped long speech at ~0.7–2s
        and felt like random mid-phrase interrupts.)
        """
        if self.shorter_end_enabled is not None and self.shorter_end_enabled():
            base = max(
                1,
                int(
                    float(getattr(self.cfg, "SOUND_OFF_SILENCE_DURATION", 2.0) or 2.0)
                    / self.cfg.BLOCK_DURATION
                ),
            )
        else:
            base = self.silence_blocks_needed

        blocks = base
        if getattr(self.cfg, "VAD_ADAPTIVE_SILENCE", True):
            speech_sec = total_frames / float(self.sample_rate)
            # From ~1.2s speech, grow end-silence so commas/breaths mid-phrase
            # do not flush early on long answers.
            if speech_sec >= 1.2:
                scale_max = float(
                    getattr(self.cfg, "VAD_SILENCE_SCALE_MAX", 3.5) or 3.5
                )
                scale_max = max(1.0, min(6.0, scale_max))
                # 2s → ~1.25x · 8s → 2.0x · 16s → 3.0x · 24s+ → scale_max
                factor = min(scale_max, 1.0 + speech_sec / 8.0)
                blocks = max(blocks, int(base * factor))
        return blocks

    def _early_split_silence_blocks(self, total_frames):
        """
        Pause needed for mid-utterance sentence/paragraph early-emit.

        Base = SENTENCE_SILENCE (or PARAGRAPH_SILENCE). Grows with monologue
        length so a breath / hesitation mid-phrase does not fire STT+translate
        while the speaker is still developing the sentence.
        """
        blocks = self.paragraph_silence_blocks
        if not getattr(self.cfg, "VAD_ADAPTIVE_SILENCE", True):
            return blocks
        speech_sec = total_frames / float(self.sample_rate)
        if speech_sec < 2.5:
            return blocks
        scale_max = float(getattr(self.cfg, "SENTENCE_SILENCE_SCALE_MAX", 2.5) or 2.5)
        scale_max = max(1.0, min(4.0, scale_max))
        # e.g. 8s speech → factor ≈ 1.5; 20s → ≈ 2.5 (capped)
        factor = min(scale_max, 1.0 + (speech_sec - 2.0) / 12.0)
        return max(blocks, int(self.paragraph_silence_blocks * factor))

    def _paragraph_split_active(self):
        """
        Early emit while still listening (sentence or paragraph scale).

        When the pipeline provides paragraph_split_enabled, that callback is
        authoritative (sound-off-only vs always). Otherwise fall back to config.
        """
        if self.paragraph_split_enabled is not None:
            return bool(self.paragraph_split_enabled())
        # No callback: resolve from config alone
        if getattr(self.cfg, "SENTENCE_SPLIT", False):
            if getattr(self.cfg, "SENTENCE_SPLIT_SOUND_OFF_ONLY", True):
                # Without pipeline callback we cannot know sound state — allow split
                return True
            return True
        if not getattr(self.cfg, "PARAGRAPH_SPLIT", True):
            return False
        return not getattr(self.cfg, "PARAGRAPH_SPLIT_SOUND_OFF_ONLY", True)

    def set_capture_enabled(self, enabled: bool):
        """Enable/disable emitting speech chunks (app-level mic mute)."""
        if enabled:
            self._capture_enabled.set()
        else:
            self._capture_enabled.clear()

    def is_capture_enabled(self) -> bool:
        return self._capture_enabled.is_set()

    def set_force_soft_listen(self, enabled: bool) -> None:
        """[N] mode: VAD very sensitive to soft / low-volume speech."""
        if enabled:
            self._force_soft_listen.set()
        else:
            self._force_soft_listen.clear()

    def is_force_soft_listen(self) -> bool:
        return self._force_soft_listen.is_set()

    def suspend_stream(self, wait_s: float = 0.5) -> bool:
        """Release the PortAudio InputStream (for [b]/F2 voice bypass).

        Returns True if the stream was released (or never held) within wait_s.
        """
        import time as _time

        self._stream_suspend.set()
        self.abort_utterance()
        self.set_capture_enabled(False)
        deadline = _time.monotonic() + max(0.05, float(wait_s or 0.5))
        while self._stream_held.is_set() and _time.monotonic() < deadline:
            _time.sleep(0.02)
        return not self._stream_held.is_set()

    def resume_stream(self):
        """Allow recorder to re-open InputStream after bypass ends."""
        self._stream_suspend.clear()

    def is_stream_suspended(self) -> bool:
        return self._stream_suspend.is_set()

    def abort_utterance(self):
        """
        Discard the current partial utterance (do not emit).
        Used so [g] language swap takes effect immediately mid-listen.
        """
        self._abort_utterance.set()
        self._force_end_utterance.clear()

    def is_in_speech(self) -> bool:
        """True while VAD holds an open utterance (after onset, before emit/end)."""
        return self._in_speech.is_set()

    def force_end_utterance(self) -> bool:
        """
        Request immediate flush of the current utterance (emit → STT).

        Unlike ``abort_utterance`` (discard), this keeps audio and ends the turn
        without waiting for ``SILENCE_DURATION``.

        Returns True if speech was in progress (flush will be honored on next
        VAD loop tick); False if nothing to flush.
        """
        if not self._in_speech.is_set():
            return False
        self._force_end_utterance.set()
        return True

    def set_hold_until_manual_flush(self, enabled: bool) -> None:
        """When True, VAD will not end the utterance on silence (PTT / F6)."""
        if enabled:
            self._hold_until_manual_flush.set()
        else:
            self._hold_until_manual_flush.clear()

    def is_hold_until_manual_flush(self) -> bool:
        return self._hold_until_manual_flush.is_set()

    # ------------------------------------------------------------------ #
    def run(self):
        """Blocking capture loop; intended to run in a dedicated thread.

        Auto-reopens the input stream after transient device glitches (LiveCaptions
        launch, exclusive-mode apps, USB hiccups) instead of killing the pipeline.
        """
        import time as _time

        failures = 0
        while not self.stop_event.is_set():
            # Bypass owns the mic — keep device free until resume_stream()
            if self._stream_suspend.is_set():
                _time.sleep(0.05)
                continue
            try:
                _sd = _sounddevice()
                channels = int(getattr(self.cfg, "CHANNELS", 1) or 1)
                from .devices import input_stream_extra_settings

                extra = input_stream_extra_settings(
                    self.cfg, force_shared=bool(self._force_shared_capture)
                )
                try:
                    stream_cm = _sd.InputStream(
                        samplerate=self.sample_rate,
                        channels=channels,
                        dtype="float32",
                        blocksize=self.block_frames,
                        device=self.device,
                        **extra,
                    )
                except Exception as open_exc:
                    # Exclusive open failed → optional shared fallback
                    want_ex = bool(
                        getattr(self.cfg, "CAPTURE_WASAPI_EXCLUSIVE", False)
                    )
                    allow_fb = bool(
                        getattr(self.cfg, "CAPTURE_EXCLUSIVE_FALLBACK", True)
                    )
                    if want_ex and allow_fb and extra and not self._force_shared_capture:
                        self._force_shared_capture = True
                        try:
                            from . import ui

                            ui.warn(
                                f"WASAPI exclusive falhou ({open_exc}) — "
                                "caindo para mic compartilhado. "
                                "Teams/Meet ainda podem ouvir o mic físico; "
                                "use CABLE Output no Meet.",
                                panel="app",
                            )
                        except Exception:
                            pass
                        stream_cm = _sd.InputStream(
                            samplerate=self.sample_rate,
                            channels=channels,
                            dtype="float32",
                            blocksize=self.block_frames,
                            device=self.device,
                        )
                    else:
                        raise
                with stream_cm as stream:
                    self._stream_held.set()
                    try:
                        failures = 0
                        if self.cfg.VAD_ENABLED:
                            self._run_vad(stream)
                        else:
                            self._run_fixed(stream)
                    finally:
                        self._stream_held.clear()
                # VAD returned: stop_event, suspend, or clean end
                if self.stop_event.is_set():
                    break
                # Suspend → loop waits above; other exit → try reopen
                continue
            except Exception as exc:
                self._stream_held.clear()
                if self.stop_event.is_set():
                    break
                if self._stream_suspend.is_set():
                    continue
                failures += 1
                try:
                    from . import ui

                    ui.warn(
                        f"Captura de áudio interrompida: {exc} — "
                        f"reabrindo mic ({failures})…",
                        panel="app",
                    )
                except Exception:
                    pass
                if failures >= 8:
                    self.chunk_queue.put(_CaptureError(exc))
                    break
                _time.sleep(min(2.0, 0.25 * failures))

    # ------------------------------------------------------------------ #
    def _read_block(self, stream):
        """Read one analysis block as a 1-D float32 array (mono)."""
        data, _overflowed = stream.read(self.block_frames)
        # data shape: (frames, channels) -> flatten to mono.
        if data.ndim > 1:
            data = data[:, 0]
        return np.ascontiguousarray(data, dtype=np.float32)

    def _emit(self, blocks):
        """Concatenate blocks and push the chunk if it is long enough.

        Returns True if a chunk was enqueued, False if dropped (too short / near-silent).
        Callers use this so the UI does not stay on "processando" when nothing is queued.
        """
        if not blocks:
            return False
        chunk = np.concatenate(blocks)
        if chunk.size < self.min_speech_frames:
            return False
        # Drop near-silent tails left after paragraph splits (Whisper hallucinates on these).
        if getattr(self.cfg, "STT_HALLUCINATION_FILTER", True):
            tail_max_sec = getattr(self.cfg, "CAPTURE_TAIL_MAX_SEC", 2.0)
            tail_max_frames = int(tail_max_sec * self.sample_rate)
            min_rms = getattr(self.cfg, "STT_MIN_RMS", 0.010)
            if chunk.size <= tail_max_frames and _rms(chunk) < min_rms:
                return False
        self.chunk_queue.put(chunk)
        return True

    # ------------------------------------------------------------------ #
    def _run_vad(self, stream):
        """VAD: group audio into utterances separated by silence."""
        preroll = deque(maxlen=self.preroll_blocks)
        speech = []
        in_speech = False
        trailing_silence = 0
        total_frames = 0
        onset_count = 0  # loud blocks counted toward speech start
        onset_quiet = 0  # quiet blocks allowed during onset without full reset
        rolling_enabled = getattr(self.cfg, "ROLLING_CHUNKS", False)
        zero_block = np.zeros(self.block_frames, dtype=np.float32)

        def _reset_utterance_state(*, clear_preroll: bool, pad_silence: bool = False):
            nonlocal speech, in_speech, trailing_silence, total_frames
            nonlocal onset_count, onset_quiet
            if in_speech and self.on_listening:
                try:
                    self.on_listening(False)
                except Exception:
                    pass
                try:
                    from . import ui

                    ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
                    ui.dim(f"  🔴 VAD END    {ts} — silêncio detectado", panel="app")
                except Exception:
                    pass
            in_speech = False
            self._in_speech.clear()
            speech = []
            trailing_silence = 0
            total_frames = 0
            onset_count = 0
            onset_quiet = 0
            if clear_preroll:
                preroll.clear()
            elif pad_silence:
                # Keep preroll length, but wipe live mic (avoid TTS echo in lead-in).
                preroll.append(zero_block.copy())
            if self._silero is not None:
                try:
                    self._silero.reset()
                except Exception:
                    pass

        while not self.stop_event.is_set():
            if self._stream_suspend.is_set():
                # Free mic for [b]/F2 bypass (exit so InputStream context closes)
                if in_speech and self.on_listening:
                    try:
                        self.on_listening(False)
                    except Exception:
                        pass
                self._in_speech.clear()
                return
            block = self._read_block(stream)
            if self._abort_utterance.is_set() or not self._capture_enabled.is_set():
                # Soft-mute or explicit abort: drain stream, drop partial utterance.
                aborted = self._abort_utterance.is_set()
                if aborted:
                    self._abort_utterance.clear()
                    self._force_end_utterance.clear()
                    # Hard drop: discard everything so swap/mute mid-phrase is clean.
                    _reset_utterance_state(clear_preroll=True)
                    continue
                if not self._capture_enabled.is_set():
                    # PTT flush: gate may close while force_end is pending — still
                    # process the end so we do not discard the utterance.
                    if self._force_end_utterance.is_set() and in_speech and speech:
                        pass  # fall through to flush handling below
                    else:
                        # Self-heal only when policy says ON (not [n]/bypass/hold/hangover).
                        # During post-TTS hangover capture_should_run() is False — must
                        # stay closed so VAD does not latch onto speaker ring-out.
                        should = None
                        if self.capture_should_run is not None:
                            try:
                                should = bool(self.capture_should_run())
                            except Exception:
                                should = None
                        if should is True:
                            self._capture_enabled.set()
                            # Fall through — process this block as normal listen
                        else:
                            # Hold / hangover / mute / PTT idle: drop speech
                            _reset_utterance_state(
                                clear_preroll=False, pad_silence=True
                            )
                            continue

            # PTT holds the mic until the second press. Open the utterance
            # on the first captured block so that press flushes the whole
            # window, including speech the energy detector had not marked yet.
            if self._hold_until_manual_flush.is_set() and not in_speech:
                in_speech = True
                self._in_speech.set()
                speech = list(preroll)
                preroll.clear()
                total_frames = sum(b.size for b in speech)
                trailing_silence = 0
                onset_count = 0
                onset_quiet = 0
                if self.on_listening:
                    try:
                        self.on_listening(True)
                    except Exception:
                        pass

            loud = self._block_is_speech(block, in_speech=in_speech)
            need_onset = self.onset_blocks
            if self._force_soft_listen.is_set():
                need_onset = max(
                    1,
                    int(getattr(self.cfg, "FORCE_LISTEN_ONSET_BLOCKS", 1) or 1),
                )

            if not in_speech:
                preroll.append(block)
                if loud:
                    # Sustained energy so fan/keyboard noise does not start speech.
                    # [N] force soft-listen: fewer blocks (soft / low voice).
                    onset_count += 1
                    onset_quiet = 0
                    if onset_count >= need_onset:
                        in_speech = True
                        self._in_speech.set()
                        onset_count = 0
                        onset_quiet = 0
                        # Full preroll = audio *before* + during onset (first words).
                        speech = list(preroll)
                        preroll.clear()
                        total_frames = sum(b.size for b in speech)
                        trailing_silence = 0
                        if self.on_listening:
                            self.on_listening(True)
                        try:
                            from . import ui

                            ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
                            ui.dim(
                                f"  🟢 VAD ONSET  {ts} — fala detectada",
                                panel="app",
                            )
                        except Exception:
                            pass
                else:
                    # Tolerate brief dips mid-onset (soft syllables / mic ramp).
                    if onset_count > 0:
                        onset_quiet += 1
                        if onset_quiet > self.onset_gap_blocks:
                            onset_count = 0
                            onset_quiet = 0
                    else:
                        onset_quiet = 0
                continue

            speech.append(block)
            total_frames += block.size
            trailing_silence = 0 if loud else trailing_silence + 1

            end_threshold = self._silence_blocks_to_end(total_frames)
            hold_manual = self._hold_until_manual_flush.is_set()
            ended = (not hold_manual) and (trailing_silence >= end_threshold)
            manual_flush = False
            if self._force_end_utterance.is_set():
                self._force_end_utterance.clear()
                # Honor even mid-word: user asked for STT now ([go]/F6).
                if speech:
                    ended = True
                    manual_flush = True
            too_long = total_frames >= self.max_chunk_frames
            # Soft noise / TTS echo can hover just above hangover forever —
            # never reaching end_threshold. Force-end ONLY when already
            # partially silent (not continuous loud monologue — that was
            # cutting "frases compridas" at 8s). Skip while PTT hold.
            stuck_max = float(
                getattr(self.cfg, "VAD_STUCK_SPEECH_MAX_SEC", 20.0) or 20.0
            )
            stuck_max = max(8.0, min(45.0, stuck_max))
            speech_sec_now = total_frames / float(self.sample_rate)
            quiet_enough = trailing_silence >= max(3, end_threshold // 3)
            force_stuck = (
                (not hold_manual)
                and (not ended)
                and (not loud)
                and quiet_enough
                and speech_sec_now >= stuck_max
            )
            if force_stuck:
                ended = True
                try:
                    from . import ui

                    ui.dim(
                        f"  🔴 VAD STUCK  force-end após {speech_sec_now:.1f}s "
                        f"(ruído residual — retoma escuta)",
                        panel="app",
                    )
                except Exception:
                    pass
            rolling = (
                (not hold_manual)
                and rolling_enabled
                and total_frames >= self.rolling_chunk_frames
            )
            early_silence_need = self._early_split_silence_blocks(total_frames)
            paragraph_split = (
                (not hold_manual)
                and self._paragraph_split_active()
                and not ended
                and not too_long
                and total_frames >= self.paragraph_min_frames
                and trailing_silence >= early_silence_need
            )

            if rolling or ended or too_long or paragraph_split:
                speech_sec = total_frames / float(self.sample_rate)
                emitted = bool(self._emit(speech))
                if ended:
                    speech = []
                    in_speech = False
                    self._in_speech.clear()
                    trailing_silence = 0
                    total_frames = 0
                    onset_count = 0
                    onset_quiet = 0
                    if self._silero is not None:
                        try:
                            self._silero.reset()
                        except Exception:
                            pass
                    if self.on_listening:
                        self.on_listening(False)
                    try:
                        from . import ui

                        ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
                        if emitted:
                            why = (
                                "flush manual [go]/F6"
                                if manual_flush
                                else "silêncio"
                            )
                            ui.dim(
                                f"  🔴 VAD END    {ts} — {why} "
                                f"({speech_sec:.1f}s de fala) → STT",
                                panel="app",
                            )
                        else:
                            # Dropped (too short / near-silent): do NOT leave UI
                            # stuck on "Fim da fala — processando…".
                            ui.dim(
                                f"  🔴 VAD END    {ts} — ignorado "
                                f"({speech_sec:.1f}s, curto/silêncio)",
                                panel="app",
                            )
                            ui.listen_ready("chunk curto/silêncio — sem STT")
                        if manual_flush and callable(
                            getattr(self, "on_manual_flush_emitted", None)
                        ):
                            try:
                                self.on_manual_flush_emitted()
                            except Exception:
                                pass
                    except Exception:
                        pass
                elif paragraph_split:
                    overlap_blocks = max(
                        self.preroll_blocks, self.paragraph_overlap_blocks
                    )
                    speech = speech[-overlap_blocks:]
                    total_frames = sum(b.size for b in speech)
                    trailing_silence = 0
                elif too_long:
                    # Max duration reached — split for STT but keep listening
                    # (do not require loudness; brief dips were ending monologues early).
                    overlap_blocks = max(self.preroll_blocks, self.split_overlap_blocks)
                    speech = speech[-overlap_blocks:]
                    total_frames = sum(b.size for b in speech)
                    trailing_silence = 0
                elif rolling:
                    overlap = speech[-self.rolling_overlap_blocks :]
                    speech = list(overlap)
                    total_frames = sum(b.size for b in speech)
                    trailing_silence = 0

        self._emit(speech)

    # ------------------------------------------------------------------ #
    def _run_fixed(self, stream):
        """Fixed-length chunking: emit every CHUNK_DURATION seconds."""
        buffer = []
        frames = 0
        while not self.stop_event.is_set():
            if self._stream_suspend.is_set():
                return
            block = self._read_block(stream)
            if self._abort_utterance.is_set():
                self._abort_utterance.clear()
                buffer = []
                frames = 0
                continue
            if not self._capture_enabled.is_set():
                should = None
                if self.capture_should_run is not None:
                    try:
                        should = bool(self.capture_should_run())
                    except Exception:
                        should = None
                if should is True:
                    self._capture_enabled.set()
                else:
                    buffer = []
                    frames = 0
                    continue
            buffer.append(block)
            frames += block.size
            if frames >= self.fixed_chunk_frames:
                self._emit(buffer)
                buffer = []
                frames = 0
        self._emit(buffer)


class _CaptureError:
    """Sentinel wrapper used to forward a capture-thread exception via the queue."""

    def __init__(self, exc):
        self.exc = exc


def is_capture_error(item):
    return isinstance(item, _CaptureError)
