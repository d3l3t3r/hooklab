"""Identificarea automată a piesei prin amprentă audio (Shazam / shazamio).

identify_song(mp3_path, duration=None, timeout=8) întoarce
{"artist", "title", "shazam_id"} sau None. Nu ridică niciodată excepții:
fără pachet, fără internet, timeout sau piesă nelansată, pipeline-ul continuă
cu fallback-urile existente (LRCLIB după formular/filename → Whisper).
"""
import asyncio
import os
from pathlib import Path
import subprocess
from tempfile import NamedTemporaryFile

SNIPPET_SECONDS = 12
DEFAULT_TIMEOUT = 8


def _extract_snippet(mp3_path, duration):
    """Extrage un fragment scurt (12 s) din zona centrală a piesei pentru recunoaștere rapidă."""
    start = 0.0
    if duration and duration > SNIPPET_SECONDS + 4:
        start = min(max(0.0, float(duration) * 0.35), float(duration) - SNIPPET_SECONDS)
    tmp = NamedTemporaryFile(suffix=".mp3", delete=False)
    tmp.close()
    snippet = Path(tmp.name)
    try:
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
             "-ss", f"{start:.2f}", "-t", str(SNIPPET_SECONDS),
             "-i", str(mp3_path), "-vn", "-ac", "1", "-ar", "44100",
             "-c:a", "libmp3lame", "-b:a", "128k", str(snippet)],
            capture_output=True, check=True, timeout=15,
        )
        if snippet.is_file() and snippet.stat().st_size > 1024:
            return snippet
    except (OSError, subprocess.SubprocessError):
        pass
    snippet.unlink(missing_ok=True)
    return None


async def _recognize_async(target_path, timeout):
    from shazamio import HTTPClient, Shazam

    async with HTTPClient() as client:
        shazam = Shazam(http_client=client)
        return await asyncio.wait_for(shazam.recognize(str(target_path)), timeout=timeout)


def _run_coro(coro):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


def identify_song(mp3_path, duration=None, timeout=DEFAULT_TIMEOUT):
    """Identifică piesa folosind shazamio. Întoarce None la orice eroare sau piesă necunoscută."""
    if os.getenv("HOOKLAB_SHAZAM", "1").strip().lower() in {"0", "false", "no", "off"}:
        return None
    if not mp3_path or not os.path.isfile(mp3_path):
        return None
    try:
        import shazamio  # noqa: F401
    except ImportError:
        return None

    snippet = _extract_snippet(mp3_path, duration)
    target = snippet or Path(mp3_path)
    try:
        result = _run_coro(_recognize_async(target, timeout))
    except BaseException:
        return None
    finally:
        if snippet is not None:
            snippet.unlink(missing_ok=True)

    if not isinstance(result, dict):
        return None
    track = result.get("track")
    if not isinstance(track, dict):
        return None
    title = str(track.get("title") or "").strip()
    artist = str(track.get("subtitle") or "").strip()
    if not title or not artist:
        return None
    return {
        "artist": artist,
        "title": title,
        "shazam_id": str(track.get("key") or ""),
    }


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("Folosire: python -m app.shazam_id <mp3>")
        sys.exit(1)
    found = identify_song(sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else None)
    print(found or "Piesa nu a fost recunoscută (sau shazamio indisponibil).")
