"""
Zora VAD Listener — Always-On Voice with Wake Word
====================================================
Flow:
  1. Continuously capture audio in 30ms frames
  2. webrtcvad decides if each frame contains speech
  3. When speech detected → accumulate until 600ms silence (was 1500ms)
  4. Send chunk to Groq Whisper
  5. If transcript starts with "zora" → it's a command
  6. Strip wake word → return clean command text
  7. Loop back to step 1
"""

import asyncio
import io
import logging
import os
import queue
import tempfile
import threading
from typing import Callable, Optional

import numpy as np

# webrtcvad-wheels is a drop-in replacement with pre-built binaries for newer Python
try:
    import webrtcvad as _webrtcvad_mod
except ImportError:
    try:
        import webrtcvad_wheels as _webrtcvad_mod  # type: ignore[no-redef]
    except ImportError:
        _webrtcvad_mod = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

_SAMPLE_RATE    = 16000   # Whisper requires 16kHz
_FRAME_MS       = 30      # webrtcvad frame size (10, 20, or 30ms)
_FRAME_SAMPLES  = int(_SAMPLE_RATE * _FRAME_MS / 1000)  # 480 samples
_CHANNELS       = 1

# VAD aggressiveness 0–3 (3 = strictest, fewest false triggers)
_VAD_MODE       = 3

# Silence threshold: stop recording after N consecutive silent frames
# 20 × 30ms = 600ms  (was 1500ms — 2.5× faster response)
_SILENCE_FRAMES = 20

# Minimum speech frames before sending to Whisper (skip tiny noise bursts)
# 15 × 30ms = 450ms minimum utterance
_MIN_SPEECH_FRAMES = 15

_WHISPER_MODEL = "whisper-large-v3-turbo"

_WAKE_WORDS = {
    "zora", "hey zora", "ok zora", "hi zora",
    "zora,", "hey, zora", "okay zora",
}


def _strip_wake_word(text: str) -> str:
    """Remove the wake word prefix and return the clean command."""
    lower = text.lower().strip().rstrip(".,!?")
    for ww in sorted(_WAKE_WORDS, key=len, reverse=True):
        if lower.startswith(ww):
            remainder = text[len(ww):].strip().lstrip(".,!? ")
            return remainder
    return text


def _is_wake_word_only(text: str) -> bool:
    """True if the transcript IS only the wake word with nothing after it."""
    lower = text.lower().strip().rstrip(".,!?")
    return lower in _WAKE_WORDS


class VADListener:
    """
    Always-on microphone listener with VAD + Groq Whisper wake word detection.
    """

    def __init__(self, groq_api_key: str, on_wake: Optional[Callable] = None) -> None:
        if not groq_api_key:
            raise ValueError("GROQ_API_KEY required.")
        self._api_key = groq_api_key
        self._on_wake = on_wake
        self._audio_q: queue.Queue = queue.Queue()
        self._stream = None
        # Reuse client across calls — avoids per-call connection overhead
        self._client = None

    def _get_client(self):
        if self._client is None:
            from openai import OpenAI
            self._client = OpenAI(
                api_key=self._api_key,
                base_url="https://api.groq.com/openai/v1",
            )
        return self._client

    # ── Audio capture ─────────────────────────────────────────────────

    def _start_stream(self):
        import sounddevice as sd

        def callback(indata, frames, time_info, status):
            if status:
                logger.debug("sounddevice: %s", status)
            pcm = (indata[:, 0] * 32767).astype(np.int16)
            self._audio_q.put(pcm.tobytes())

        self._stream = sd.InputStream(
            samplerate=_SAMPLE_RATE,
            channels=_CHANNELS,
            dtype="float32",
            blocksize=_FRAME_SAMPLES,
            callback=callback,
        )
        self._stream.start()

    def _stop_stream(self):
        if self._stream:
            self._stream.stop()
            self._stream.close()
            self._stream = None

    # ── Whisper transcription ─────────────────────────────────────────

    def _transcribe(self, pcm_frames: list) -> str:
        try:
            import soundfile as sf

            audio_int16 = np.frombuffer(b"".join(pcm_frames), dtype=np.int16)
            audio_float = audio_int16.astype(np.float32) / 32768.0

            buf = io.BytesIO()
            sf.write(buf, audio_float, _SAMPLE_RATE, format="WAV", subtype="PCM_16")
            buf.seek(0)
            wav_bytes = buf.read()

            # Skip very short clips (pure noise)
            if len(wav_bytes) < 3000:
                return ""

            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                tmp.write(wav_bytes)
                tmp_path = tmp.name

            try:
                client = self._get_client()
                with open(tmp_path, "rb") as f:
                    result = client.audio.transcriptions.create(
                        model=_WHISPER_MODEL,
                        file=f,
                        response_format="text",
                        language="en",
                        # Prompt biases Whisper toward correctly hearing the wake word
                        prompt="Zora, hey Zora,",
                    )
                text = result.strip() if isinstance(result, str) else str(result).strip()
                logger.debug("Whisper: %r", text[:80])
                return text
            finally:
                os.unlink(tmp_path)

        except Exception as exc:
            logger.error("Transcription error: %s", exc)
            return ""

    # ── Main listener ─────────────────────────────────────────────────

    def listen_for_command(self) -> Optional[str]:
        """
        Block until a wake-word-triggered command is heard.
        Returns the command text (wake word stripped), or None on error.
        """
        if _webrtcvad_mod is None:
            raise RuntimeError(
                "webrtcvad is not installed.\n"
                "Run: uv pip install webrtcvad-wheels"
            )

        vad = _webrtcvad_mod.Vad(_VAD_MODE)

        self._start_stream()
        try:
            speech_frames: list = []
            silent_count = 0
            in_speech = False

            while True:
                try:
                    frame = self._audio_q.get(timeout=0.5)
                except queue.Empty:
                    continue

                if len(frame) != _FRAME_SAMPLES * 2:
                    continue

                is_speech = vad.is_speech(frame, _SAMPLE_RATE)

                if is_speech:
                    speech_frames.append(frame)
                    silent_count = 0
                    in_speech = True
                elif in_speech:
                    speech_frames.append(frame)
                    silent_count += 1
                    if silent_count >= _SILENCE_FRAMES:
                        # End of utterance detected
                        if len(speech_frames) >= _MIN_SPEECH_FRAMES:
                            text = self._transcribe(speech_frames)
                        else:
                            text = ""

                        speech_frames = []
                        silent_count  = 0
                        in_speech     = False

                        if not text:
                            continue

                        lower = text.lower().strip()

                        # Wake word check
                        has_wake = any(
                            lower.startswith(ww) for ww in _WAKE_WORDS
                        )
                        if not has_wake:
                            continue

                        if _is_wake_word_only(text):
                            if self._on_wake:
                                self._on_wake()
                            return ""  # caller re-prompts for command

                        command = _strip_wake_word(text)
                        if not command.strip():
                            # Wake word heard but nothing after it
                            if self._on_wake:
                                self._on_wake()
                            return ""

                        if self._on_wake:
                            self._on_wake()
                        return command

        finally:
            self._stop_stream()

    async def listen_for_command_async(self) -> Optional[str]:
        """Async wrapper — runs the blocking call in a thread."""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.listen_for_command)
