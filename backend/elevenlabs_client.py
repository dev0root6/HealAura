"""ElevenLabs speech, used only when Sarvam fails or is too slow (see voice.py)."""

import os
from typing import Optional

import httpx
from dotenv import load_dotenv

load_dotenv()

API_KEY = os.getenv("ELEVENLABS_API_KEY", "")
BASE_URL = os.getenv("ELEVENLABS_BASE_URL", "https://api.elevenlabs.io/v1")
# scribe_v2 keeps English words inside Tamil speech in English, like Sarvam's codemix mode.
STT_MODEL = os.getenv("ELEVENLABS_STT_MODEL", "scribe_v2")
TTS_MODEL = os.getenv("ELEVENLABS_TTS_MODEL", "eleven_v4_turbo")
VOICE_FOR_GENDER = {
    "f": os.getenv("ELEVENLABS_VOICE_F", "EXAVITQu4vr4xnSDxMaL"),  # Sarah
    "m": os.getenv("ELEVENLABS_VOICE_M", "cjVigY5qzO86Huf0OWal"),  # Eric
}
TIMEOUT_SECONDS = 20.0

# ElevenLabs answers with ISO 639-3 codes; the rest of the app uses Sarvam's.
_LANGUAGE = {
    "tam": "ta-IN", "hin": "hi-IN", "eng": "en-IN", "tel": "te-IN", "kan": "kn-IN", "mal": "ml-IN",
    "ben": "bn-IN", "mar": "mr-IN", "guj": "gu-IN", "pan": "pa-IN", "ori": "od-IN",
}

_client: Optional[httpx.AsyncClient] = None


def available() -> bool:
    return bool(API_KEY)


def _get_client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(
            base_url=BASE_URL, timeout=TIMEOUT_SECONDS, headers={"xi-api-key": API_KEY}
        )
    return _client


async def close_client() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


async def _post(path: str, what: str, **kwargs) -> httpx.Response:
    try:
        resp = await _get_client().post(path, **kwargs)
        resp.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise RuntimeError(
            f"ElevenLabs {what} error {exc.response.status_code}: {exc.response.text[:300]}"
        ) from exc
    except httpx.HTTPError as exc:
        raise RuntimeError(f"ElevenLabs {what} request failed: {exc!r}") from exc
    return resp


async def transcribe(audio: bytes, *, filename: str, content_type: str) -> tuple[str, Optional[str]]:
    """Returns (transcript, language code in Sarvam's format)."""
    resp = await _post(
        "/speech-to-text",
        "speech-to-text",
        data={"model_id": STT_MODEL, "tag_audio_events": "false"},
        files={"file": (filename, audio, content_type.split(";", 1)[0].strip() or "audio/webm")},
    )
    payload = resp.json()
    text = payload.get("text")
    if not isinstance(text, str):
        raise RuntimeError("Unexpected ElevenLabs speech-to-text response")
    return text.strip(), _LANGUAGE.get(payload.get("language_code") or "")


async def synthesize(text: str, *, gender: str = "f") -> bytes:
    """Render text as MP3."""
    resp = await _post(
        f"/text-to-speech/{VOICE_FOR_GENDER.get(gender, VOICE_FOR_GENDER['f'])}",
        "text-to-speech",
        params={"output_format": "mp3_44100_64"},
        json={"text": text[:2500], "model_id": TTS_MODEL},
    )
    return resp.content
