"""
Zora Voice Listener
====================
Records audio from the microphone and transcribes it using
Groq's Whisper API (whisper-large-v3-turbo).

Push-to-talk: caller controls start/stop.
No wake-word needed — simple, reliable, low latency.

Dependencies:
  pip install sounddevice soundfile numpy
"""

import io
import logging
import os
import tempfile
import threading
from typing import Optional

import numpy as np

logger = logging.getLogger(__name__)

_SAMPLE_RATE = 16000   # Whisper expects 16kHz
_CHANNELS = 1
_DTYPE = "float32"
_WHISPER_MODEL = "whisper-large-v3-turbo"   # distil-whisper-large-v3-en was decommissioned Nov 2026


class MicRecorder:
    """
    Records audio from the default microphone into a buffer.
    Usage:
        recorder = MicRecorder()
        recorder.start()
        ... user speaks ...
        recorder.stop()
        wav_bytes = recorder.get_wav()
    """

    def __init__(self, sample_rate: int = _SAMPLE_RATE) -> None:
        self._rate = sample_rate
        self._frames: list[np.ndarray] = []
        self._recording = False
        self._stream = None

    def start(self) -> None:
        try:
            import sounddevice as sd
        except ImportError:
            raise RuntimeError(
                "sounddevice is not installed. Run: pip install sounddevice soundfile"
            )
        self._frames = []
        self._recording = True

        def callback(indata, frames, time, status):
            if status:
                logger.debug("sounddevice status: %s", status)
            if self._recording:
                self._frames.append(indata.copy())

        self._stream = sd.InputStream(
            samplerate=self._rate,
            channels=_CHANNELS,
            dtype=_DTYPE,
            callback=callback,
        )
        self._stream.start()

    def stop(self) -> None:
        self._recording = False
        if self._stream:
            self._stream.stop()
            self._stream.close()
            self._stream = None

    def get_wav(self) -> Optional[bytes]:
        """Return recorded audio as a WAV bytes object."""
        if not self._frames:
            return None
        try:
            import soundfile as sf
        except ImportError:
            raise RuntimeError(
                "soundfile is not installed. Run: pip install soundfile"
            )
        audio = np.concatenate(self._frames, axis=0)
        buf = io.BytesIO()
        sf.write(buf, audio, self._rate, format="WAV", subtype="PCM_16")
        buf.seek(0)
        return buf.read()


class VoiceListener:
    """
    Transcribes microphone audio using Groq Whisper API.
    Uses whisper-large-v3-turbo — fastest Whisper model on Groq.
    """

    def __init__(self, groq_api_key: str) -> None:
        if not groq_api_key:
            raise ValueError("GROQ_API_KEY required for Whisper transcription.")
        self._api_key = groq_api_key
        self._recorder = MicRecorder()

    def start_recording(self) -> None:
        """Begin capturing microphone input."""
        self._recorder.start()

    def stop_and_transcribe(self) -> str:
        """
        Stop recording and return transcribed text.
        Returns empty string on silence or error.
        """
        self._recorder.stop()
        wav_bytes = self._recorder.get_wav()
        if not wav_bytes or len(wav_bytes) < 1000:
            return ""
        return self._transcribe(wav_bytes)

    def _transcribe(self, wav_bytes: bytes) -> str:
        try:
            from openai import OpenAI
            client = OpenAI(
                api_key=self._api_key,
                base_url="https://api.groq.com/openai/v1",
            )
            # Write to temp file (Groq Whisper API accepts file objects)
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                tmp.write(wav_bytes)
                tmp_path = tmp.name

            try:
                with open(tmp_path, "rb") as audio_file:
                    response = client.audio.transcriptions.create(
                        model=_WHISPER_MODEL,
                        file=audio_file,
                        response_format="text",
                        language="en",
                    )
                text = response.strip() if isinstance(response, str) else str(response).strip()
                logger.debug("Whisper transcription: %s", text[:80])
                return text
            finally:
                os.unlink(tmp_path)

        except Exception as exc:
            logger.error("Whisper transcription failed: %s", exc)
            return ""
