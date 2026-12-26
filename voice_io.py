"""Voice I/O pipeline (STT + multi-voice TTS) for Sam.

Responsibilities:
- Replies are voice-only (spoken audio output; no verbose text UI required).
- Speech-to-Text (STT): `faster-whisper` (`base.en` model by default) running
  on CPU with `int8` quantization for low-latency transcription on Ubuntu Linux.
- Text-to-Speech (TTS): `Kokoro-82M` (offline primary) with automatic fallback
  to `edge-tts` (lightweight cloud fallback) if Kokoro is unavailable or fails.

Distinct Agent Voice Assignments:
- Sam   (Supervisor):        Kokoro `af_heart`   | edge-tts `en-US-AriaNeural`
- Maila (Gmail & Calendar):  Kokoro `af_bella`   | edge-tts `en-US-JennyNeural`
- Mode  (Dev & Relax Modes): Kokoro `am_adam`    | edge-tts `en-US-GuyNeural`
- Memo  (Notes & Reminders): Kokoro `af_nicole`  | edge-tts `en-US-MichelleNeural`
- Vault (Sandboxed Files):   Kokoro `am_michael` | edge-tts `en-US-EricNeural`
"""

from __future__ import annotations

import argparse
import asyncio
import io
import logging
import os
import shutil
import subprocess
import tempfile
import wave
from typing import Any

import numpy as np
import sounddevice as sd
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

# Canonical audio settings
STT_SAMPLE_RATE = 16000
KOKORO_SAMPLE_RATE = 24000

# Agent voice registry (case-insensitive lookup via `_resolve_voice`)
AGENT_VOICES: dict[str, dict[str, str]] = {
    "Sam": {
        "kokoro": "af_heart",
        "edge-tts": "en-US-AriaNeural",
    },
    "Maila": {
        "kokoro": "af_bella",
        "edge-tts": "en-US-JennyNeural",
    },
    "Mode": {
        "kokoro": "am_adam",
        "edge-tts": "en-US-GuyNeural",
    },
    "Memo": {
        "kokoro": "af_nicole",
        "edge-tts": "en-US-MichelleNeural",
    },
    "Vault": {
        "kokoro": "am_michael",
        "edge-tts": "en-US-EricNeural",
    },
}

_AGENT_VOICE_INDEX: dict[str, tuple[str, dict[str, str]]] = {
    name.lower(): (name, voices) for name, voices in AGENT_VOICES.items()
}

# Lazy-loaded singletons so repeated calls stay fast on CPU
_whisper_model: Any = None
_kokoro_pipeline: Any = None


def _resolve_voice(agent_name: str) -> tuple[str, dict[str, str]]:
    """Return canonical agent name and voice mapping (case-insensitive)."""
    entry = _AGENT_VOICE_INDEX.get(agent_name.strip().lower())
    if entry is None:
        logger.warning(
            "[Sam] Unknown agent '%s'; defaulting to Sam voice.",
            agent_name,
        )
        return "Sam", AGENT_VOICES["Sam"]
    return entry


def _get_whisper_model() -> Any:
    """Lazy-load the faster-whisper model configured via STT_MODEL."""
    global _whisper_model
    if _whisper_model is None:
        from faster_whisper import WhisperModel

        model_name = os.getenv("STT_MODEL", "base.en").strip() or "base.en"
        logger.debug("[Sam] Loading faster-whisper model '%s' on CPU (int8)...", model_name)
        _whisper_model = WhisperModel(model_name, device="cpu", compute_type="int8")
    return _whisper_model


def _get_kokoro_pipeline() -> Any:
    """Lazy-load the Kokoro-82M pipeline (American English)."""
    global _kokoro_pipeline
    if _kokoro_pipeline is None:
        from kokoro import KPipeline

        logger.debug("[Sam] Loading Kokoro-82M pipeline...")
        _kokoro_pipeline = KPipeline(lang_code="a")
    return _kokoro_pipeline


def _record_wav_buffer(seconds: int, sample_rate: int = STT_SAMPLE_RATE) -> io.BytesIO:
    """Record mono audio from the default microphone into an in-memory WAV buffer."""
    frame_count = int(seconds * sample_rate)
    recording = sd.rec(
        frame_count,
        samplerate=sample_rate,
        channels=1,
        dtype="int16",
    )
    sd.wait()

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)  # 16-bit PCM
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(recording.tobytes())
    buffer.seek(0)
    return buffer


def listen(seconds: int = 6) -> str:
    """Record microphone audio and transcribe it locally with faster-whisper.

    Args:
        seconds: Maximum recording duration in seconds (default: 6).

    Returns:
        Cleaned transcribed text string, or an empty string if nothing was heard.
    """
    if seconds <= 0:
        raise ValueError("seconds must be a positive integer.")

    model = _get_whisper_model()
    wav_buffer = _record_wav_buffer(seconds=seconds, sample_rate=STT_SAMPLE_RATE)
    with wave.open(wav_buffer, "rb") as wav_file:
        pcm_int16 = np.frombuffer(wav_file.readframes(wav_file.getnframes()), dtype=np.int16)
    audio = pcm_int16.astype(np.float32) / 32768.0

    # Pass a 1D float32 numpy array directly to bypass faster-whisper's PyAV
    # decode_audio() call, which passes removed `metadata_errors` kwarg on newer av.
    segments, _info = model.transcribe(
        audio,
        language="en",
        beam_size=1,
        vad_filter=True,
    )
    text = " ".join(segment.text.strip() for segment in segments).strip()
    logger.debug("[Sam] Heard: %s", text)
    return text


def _speak_kokoro(text: str, voice_id: str) -> None:
    """Synthesize speech locally with Kokoro-82M and play via sounddevice."""
    pipeline = _get_kokoro_pipeline()
    chunks: list[np.ndarray] = []

    for _graphemes, _phonemes, audio in pipeline(text, voice=voice_id):
        if audio is None:
            continue
        if hasattr(audio, "detach"):
            audio = audio.detach().cpu().numpy()
        arr = np.asarray(audio, dtype=np.float32).reshape(-1)
        if arr.size > 0:
            chunks.append(arr)

    if not chunks:
        raise RuntimeError(f"Kokoro returned empty audio for voice '{voice_id}'.")

    waveform = np.concatenate(chunks)
    sd.play(waveform, samplerate=KOKORO_SAMPLE_RATE)
    sd.wait()


async def _synthesize_edge_tts_bytes(text: str, voice_id: str) -> bytes:
    """Fetch MP3 audio bytes from edge-tts without writing to disk."""
    import edge_tts

    communicator = edge_tts.Communicate(text=text, voice=voice_id)
    audio_chunks: list[bytes] = []
    async for chunk in communicator.stream():
        if chunk.get("type") == "audio":
            audio_chunks.append(chunk["data"])
    return b"".join(audio_chunks)


def _play_mp3_bytes(audio_bytes: bytes) -> None:
    """Play MP3 audio bytes cleanly on Ubuntu PipeWire/PulseAudio without leaving temp files."""
    mpv_path = shutil.which("mpv")
    if mpv_path:
        subprocess.run(
            [mpv_path, "--no-terminal", "--really-quiet", "--no-video", "-"],
            input=audio_bytes,
            check=True,
        )
        return

    ffplay_path = shutil.which("ffplay")
    if ffplay_path:
        subprocess.run(
            [ffplay_path, "-nodisp", "-autoexit", "-loglevel", "quiet", "-i", "pipe:0"],
            input=audio_bytes,
            check=True,
        )
        return

    # Fallback: decode in memory via soundfile if installed, else use a self-cleaning temp file
    try:
        import soundfile as sf

        data, sample_rate = sf.read(io.BytesIO(audio_bytes), dtype="float32")
        sd.play(data, samplerate=sample_rate)
        sd.wait()
        return
    except ImportError:
        pass

    paplay_path = shutil.which("paplay")
    if paplay_path:
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=True) as tmp:
            tmp.write(audio_bytes)
            tmp.flush()
            subprocess.run([paplay_path, tmp.name], check=True)
        return

    raise RuntimeError(
        "No audio player available for edge-tts MP3 playback. "
        "Install 'mpv' (recommended), 'ffmpeg' (ffplay), or 'soundfile'."
    )


def _run_coro(coro: Any) -> Any:
    """Run an async coroutine safely whether or not an event loop is active."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    # Active event loop detected: run in a dedicated thread
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(asyncio.run, coro).result()


def _speak_edge_tts(text: str, voice_id: str) -> None:
    """Synthesize speech with edge-tts and play it immediately."""
    audio_bytes = _run_coro(_synthesize_edge_tts_bytes(text=text, voice_id=voice_id))
    if not audio_bytes:
        raise RuntimeError(f"edge-tts returned empty audio for voice '{voice_id}'.")
    _play_mp3_bytes(audio_bytes)


def speak(text: str, agent_name: str = "Sam") -> None:
    """Speak text aloud using the assigned voice for the given agent.

    Reads `TTS_ENGINE` from the environment (`kokoro` by default, or
    `edge-tts`). If Kokoro fails to import or raises an error, automatically
    falls back to `edge-tts` so spoken replies never fail silently.

    Args:
        text: Concise spoken sentence(s) to synthesize.
        agent_name: Agent identity (`Sam`, `Maila`, `Mode`, `Memo`, or `Vault`).
    """
    cleaned = text.strip()
    if not cleaned:
        return

    canonical_name, voice_map = _resolve_voice(agent_name)
    engine = os.getenv("TTS_ENGINE", "kokoro").strip().lower() or "kokoro"

    if engine == "kokoro":
        try:
            _speak_kokoro(cleaned, voice_map["kokoro"])
            return
        except Exception as exc:
            logger.warning(
                "[%s] Kokoro TTS unavailable (%s); falling back to edge-tts.",
                canonical_name,
                exc,
            )

    try:
        _speak_edge_tts(cleaned, voice_map["edge-tts"])
    except Exception as exc:
        logger.error(
            "[%s] edge-tts playback failed: %s",
            canonical_name,
            exc,
        )
        raise


def _test_voices() -> None:
    """Play a 1-sentence introduction for each agent in its assigned voice."""
    intros = [
        ("Sam", "Hello, I am Sam, your supervisor assistant."),
        ("Maila", "Hi, I am Maila, handling your Gmail and calendar."),
        ("Mode", "Hey, I am Mode, ready to switch your workspace or set the vibe."),
        ("Memo", "Hello, I am Memo, keeping track of your notes and reminders."),
        ("Vault", "I am Vault, protecting your files inside your sandboxed workspace."),
    ]
    for agent_name, line in intros:
        print(f"[{agent_name}] Speaking...")
        speak(line, agent_name=agent_name)


def _test_listen(seconds: int = 5) -> None:
    """Record from the microphone, transcribe with faster-whisper, and repeat via Sam."""
    print(f"[Sam] Listening for {seconds} seconds... Speak now.")
    transcript = listen(seconds=seconds)
    print(f"[Sam] Heard: {transcript}")
    if transcript:
        speak(f"You said: {transcript}", agent_name="Sam")
    else:
        speak("I did not catch anything. Please try again.", agent_name="Sam")


def _main() -> None:
    parser = argparse.ArgumentParser(description="Phase 1 smoke test for Sam voice_io.")
    parser.add_argument(
        "--test-voices",
        action="store_true",
        help="Speak a 1-sentence intro for Sam, Maila, Mode, Memo, and Vault.",
    )
    parser.add_argument(
        "--test-listen",
        action="store_true",
        help="Record 5 seconds from the mic, transcribe, and repeat via Sam.",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable debug logging (shows [Sam] Heard: ...).",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(levelname)s %(message)s",
    )

    if not args.test_voices and not args.test_listen:
        parser.print_help()
        return

    if args.test_voices:
        _test_voices()
    if args.test_listen:
        _test_listen(seconds=5)


if __name__ == "__main__":
    _main()
