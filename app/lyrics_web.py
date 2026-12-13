"""Versurile de pe internet (LRCLIB, gratuit, fără cheie), când nu s-a urcat un .txt.

find_lyrics(artist, title, filename, duration) întoarce
{"text", "synced", "artist", "title", "id"} sau None. Nu ridică niciodată excepții:
fără internet sau fără rezultat, aplicația merge mai departe ca înainte.

Numele fișierului se înțelege și când e de forma
„The Motans x Deliric - Bucuresti_Vertical.mp4” sau
„The Motans _ 1000 RPM_Vertical.mp4” → artist „The Motans”, titlu „1000 RPM”.
"""
import json
import re
import unicodedata
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

API = "https://lrclib.net/api/search"
USER_AGENT = "HookLab/1.0 (HACKSTAGE 2026, echipa neXtPlease!)"
TIMEOUT = 6
MAX_DURATION_DIFF = 15   # secunde: versiunea din baza de date trebuie să aibă aproape aceeași durată

_NOISE = re.compile(
    r"(?i)\b(official|oficial|video|videoclip|clip|audio|lyrics?|lyric|versuri|visualizer|"
    r"music|hd|4k|1080p|720p|9x16|remastered|vertical|reels?|tiktok|shorts?|live|"
    r"radio edit|edit|master|final|mix|export)\b"
)
_FEAT = re.compile(r"(?i)\s+(?:x|feat\.?|ft\.?|featuring|&|și|si|and|vs\.?)\s+|\s*,\s*")
_SEP = re.compile(r"\s+[-–—_]\s+")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _plain(text):
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if not unicodedata.combining(c)).casefold()


def _clean(name):
    name = re.sub(r"[\(\[\{].*?[\)\]\}]", " ", (name or "").replace("_", " "))   # (Official Video), [Lyrics]
    name = _NOISE.sub(" ", name)
    return " ".join(name.split()).strip(" -–—")


def _main_artist(artist):
    artist = _clean(artist)
    return _FEAT.split(artist)[0].strip() if artist else ""


def _guess(artist, title, filename):
    """(artist principal, titlu) din formular sau, dacă lipsesc, din numele fișierului."""
    artist, title = _main_artist(artist), _clean(title)
    stem = Path(filename or "").stem
    parts = _SEP.split(stem, maxsplit=1)
    if len(parts) == 2:
        left, right = parts
        artist = artist or _main_artist(left)
        title = title or _clean(right)
    return artist, title


def _queries(artist, title):
    queries = []
    if artist and title:
        queries.append({"track_name": title, "artist_name": artist})
        queries.append({"q": f"{artist} {title}"})
    if title:
        queries.append({"q": title})
    return queries


def find_lyrics(artist, title, filename, duration):
    artist, title = _guess(artist, title, filename)
    if not title:
        return None
    wanted_artist = _plain(artist)
    opener = build_opener(_NoRedirect())
    for params in _queries(artist, title):
        try:
            request = Request(API + "?" + urlencode(params), headers={"User-Agent": USER_AGENT})
            with opener.open(request, timeout=TIMEOUT) as response:
                results = json.loads(response.read(4 * 1024 * 1024))
        except (OSError, ValueError):
            return None                      # fără internet sau răspuns stricat: nu mai încercăm
        best = None
        for item in results if isinstance(results, list) else []:
            if not isinstance(item, dict):
                continue
            text = item.get("plainLyrics")
            if not text or item.get("instrumental"):
                continue
            if wanted_artist and wanted_artist not in _plain(item.get("artistName")):
                continue                     # alt artist cu un titlu la fel: nu
            diff = abs(float(item.get("duration") or 0) - float(duration)) if duration else 0.0
            if duration and diff > MAX_DURATION_DIFF:
                continue
            has_synced = 0 if item.get("syncedLyrics") else 1
            rank = (diff, has_synced)
            if best is None or rank < best[0]:
                best = (rank, item)
        if best:
            item = best[1]
            return {
                "text": item["plainLyrics"],
                "synced": item.get("syncedLyrics") or "",
                "artist": item.get("artistName", ""),
                "title": item.get("trackName", ""),
                "id": item.get("id"),
            }
    return None


if __name__ == "__main__":
    import sys
    # test: python -m app.lyrics_web "The Motans" "Bucuresti" 167
    #   sau: python -m app.lyrics_web "" "" 199 "The Motans _ 1000 RPM_Vertical.mp4"
    found = find_lyrics(sys.argv[1], sys.argv[2], sys.argv[4] if len(sys.argv) > 4 else "",
                        float(sys.argv[3]) if len(sys.argv) > 3 else None)
    if found:
        print("Găsit:", found["artist"], "–", found["title"], "| id", found["id"],
              "|", len(found["text"].splitlines()), "rânduri",
              "| synced:", bool(found.get("synced")))
    else:
        print("Nu am găsit versuri (sau nu e internet).")
