"""
Zora Voice Speaker
===================
Text-to-speech using edge-tts (Microsoft Edge read-aloud voices).
Free, no API key, excellent quality, low latency.

Default voice: en-US-AriaNeural (clear, natural, feminine)
Fallback voice: en-US-JennyNeural

Dependencies:
  pip install edge-tts

Plays audio inline in the terminal using sounddevice + soundfile.
Falls back to saving a .mp3 and printing the path if playback fails.
"""

import asyncio
import io
import logging
import os
import tempfile
from typing import Optional

logger = logging.getLogger(__name__)

# Zora's voice — calm, clear, natural
_DEFAULT_VOICE = "en-US-AriaNeural"
_RATE = "+0%"      # speaking speed (can be "+10%" for faster)
_VOLUME = "+0%"


async def _speak_async(text: str, voice: str, rate: str, volume: str) -> bool:
    """Generate speech bytes via edge-tts. Returns True on success."""
    try:
        import edge_tts
    except ImportError:
        raise RuntimeError(
            "edge-tts is not installed. Run: pip install edge-tts"
        )

    communicate = edge_tts.Communicate(text, voice, rate=rate, volume=volume)
    mp3_bytes = io.BytesIO()
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            mp3_bytes.write(chunk["data"])
    mp3_bytes.seek(0)
    return mp3_bytes.read()


def _play_mp3(mp3_bytes: bytes) -> bool:
    """Play MP3 bytes through the default audio output."""
    try:
        import soundfile as sf
        import sounddevice as sd
        import io

        # soundfile can read mp3 if libsndfile has mp3 support,
        # but that's not always available. Use a temp file + system player as fallback.
        try:
            audio_buf = io.BytesIO(mp3_bytes)
            data, rate = sf.read(audio_buf)
            sd.play(data, rate)
            sd.wait()
            return True
        except Exception:
            pass

        # Fallback: write to temp file and use system player
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tmp:
            tmp.write(mp3_bytes)
            tmp_path = tmp.name

        # Try common players
        for player in ["mpg123", "mpv", "ffplay", "afplay"]:
            ret = os.system(f"{player} -q '{tmp_path}' 2>/dev/null")
            if ret == 0:
                os.unlink(tmp_path)
                return True

        # Last resort: just leave the file and tell the user
        logger.warning("No audio player found. Audio saved to: %s", tmp_path)
        return False

    except Exception as exc:
        logger.error("Audio playback error: %s", exc)
        return False


class VoiceSpeaker:
    """
    Speaks text aloud using edge-tts.
    Call speak() — it handles everything synchronously for the caller.
    """

    def __init__(
        self,
        voice: str = _DEFAULT_VOICE,
        rate: str = _RATE,
        volume: str = _VOLUME,
    ) -> None:
        self._voice = voice
        self._rate = rate
        self._volume = volume

    def speak(self, text: str) -> bool:
        """
        Synthesize and play text. Blocks until playback finishes.
        Returns True if speech played, False on any error.
        """
        if not text.strip():
            return True
        # Strip markdown formatting that sounds bad when spoken
        clean = _clean_for_speech(text)
        if not clean.strip():
            return True

        try:
            mp3_bytes = asyncio.run(
                _speak_async(clean, self._voice, self._rate, self._volume)
            )
            if mp3_bytes:
                return _play_mp3(mp3_bytes)
            return False
        except Exception as exc:
            logger.error("VoiceSpeaker.speak failed: %s", exc)
            return False

    async def speak_async(self, text: str) -> bool:
        """Async version — use inside an existing event loop."""
        clean = _clean_for_speech(text)
        if not clean.strip():
            return True
        try:
            mp3_bytes = await _speak_async(clean, self._voice, self._rate, self._volume)
            if mp3_bytes:
                return _play_mp3(mp3_bytes)
            return False
        except Exception as exc:
            logger.error("VoiceSpeaker.speak_async failed: %s", exc)
            return False


def _clean_for_speech(text: str) -> str:
    """Remove markdown, URLs, and code blocks before TTS."""
    import re
    # Remove code blocks
    text = re.sub(r"```.*?```", "code block omitted", text, flags=re.DOTALL)
    text = re.sub(r"`[^`]+`", "", text)
    # Remove markdown bold/italic
    text = re.sub(r"\*{1,3}([^*]+)\*{1,3}", r"\1", text)
    text = re.sub(r"_{1,3}([^_]+)_{1,3}", r"\1", text)
    # Remove URLs
    text = re.sub(r"https?://\S+", "link", text)
    # Remove markdown headers
    text = re.sub(r"^#{1,6}\s+", "", text, flags=re.MULTILINE)
    # Remove bullet points
    text = re.sub(r"^\s*[-*•]\s+", "", text, flags=re.MULTILINE)
    # Collapse whitespace
    text = re.sub(r"\n{2,}", ". ", text)
    text = re.sub(r"\n", " ", text)
    return text.strip()


# Available voices for the user to pick
AVAILABLE_VOICES = {
    "aria":    "en-US-AriaNeural",       # Default — calm, clear
    "jenny":   "en-US-JennyNeural",      # Warm, conversational
    "guy":     "en-US-GuyNeural",        # Male, clear
    "tony":    "en-US-TonyNeural",       # Male, confident
    "sonia":   "en-GB-SoniaNeural",      # British female
    "ryan":    "en-GB-RyanNeural",       # British male
    "neerja":  "en-IN-NeerjaNeural",     # Indian English female
    "prabhat": "en-IN-PrabhatNeural",    # Indian English male
}
