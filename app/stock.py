"""Find a licensed stock background using topic keywords."""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


PEXELS_HOME = "https://www.pexels.com/"
_SEARCH = "https://api.pexels.com/v1/videos/search"
_MAX_BYTES = 50 * 1024 * 1024
_TOPICS = {
    "ocean waves": {"ocean", "mare", "val", "valuri", "waves", "wave", "sea", "beach", "plaja"},
    "rain city": {"ploaie", "rain", "rainy", "storm", "furtuna"},
    "night city lights": {"oras", "city", "lights", "lumini", "neon", "night", "noapte"},
    "mountain landscape": {"munte", "munti", "mountain", "mountains", "forest", "padure"},
    "sunset silhouettes": {"sunset", "apus", "sun", "soare", "love", "iubire", "dragoste"},
    "dance party": {"dance", "dans", "dansez", "party", "petrecere"},
}
_VIBES = {
    "party": "dance party", "summer": "summer beach", "sad": "rain city",
    "night": "night city lights", "love": "sunset silhouettes",
}


def topic_for(words, vibe):
    """Send only a fixed visual topic to the provider."""
    best = max(_TOPICS, key=lambda query: len(_TOPICS[query] & words))
    return best if _TOPICS[best] & words else _VIBES.get(vibe, "cinematic landscape")


class StockUnavailable(ValueError):
    pass


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _is_pexels_media(url):
    parsed = urlsplit(url)
    return (parsed.scheme == "https" and parsed.hostname in
            ("videos.pexels.com", "www.pexels.com", "images.pexels.com")
            and not parsed.username and not parsed.password and parsed.port in (None, 443))


def find_video(query, directory):
    key = os.getenv("PEXELS_API_KEY", "").strip()
    if not key:
        raise StockUnavailable("Stock online indisponibil. Configurează PEXELS_API_KEY pe server.")
    opener = build_opener(_NoRedirect())
    params = urlencode({"query": query, "orientation": "portrait", "size": "small", "per_page": 12})
    try:
        with opener.open(Request(f"{_SEARCH}?{params}", headers={"Authorization": key}), timeout=8) as response:
            data = json.loads(response.read(2 * 1024 * 1024))
        if not isinstance(data, dict) or not isinstance(data.get("videos"), list):
            raise StockUnavailable("Pexels a returnat un răspuns invalid. Reîncearcă mai târziu.")
        for video in data.get("videos", []):
            if video.get("duration", 0) < 6:
                continue
            files = [item for item in video.get("video_files", [])
                     if item.get("file_type") == "video/mp4"
                     and _is_pexels_media(item.get("link", ""))
                     and item.get("width") and item.get("height")]
            if not files:
                continue
            media = min(files, key=lambda item: (
                item["width"] >= item["height"], abs(item["width"] - 720)
            ))
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / f'pexels_{int(video["id"])}.mp4'
            if not path.is_file():
                _download(opener, media["link"], path)
            user = video.get("user") or {}
            link = video.get("url") or PEXELS_HOME
            if not link.startswith(PEXELS_HOME):
                link = PEXELS_HOME
            return path, {"provider": "Pexels", "author": user.get("name", ""),
                          "url": link, "topic": query}
    except HTTPError as error:
        if error.code == 429:
            raise StockUnavailable("Pexels a atins limita de solicitări. Reîncearcă mai târziu.") from error
        if error.code in (401, 403):
            raise StockUnavailable("Pexels a respins accesul. Verifică cheia de pe server.") from error
        raise StockUnavailable("Pexels nu a putut furniza clipul. Reîncearcă mai târziu.") from error
    except StockUnavailable:
        raise
    except (OSError, URLError, ValueError, TypeError, KeyError, AttributeError) as error:
        raise StockUnavailable("Stock-ul Pexels nu a răspuns sau a trimis un fișier invalid.") from error
    raise StockUnavailable("Pexels nu a găsit un fundal video pentru acest moment.")


def _download(opener, url, path):
    temporary = None
    deadline = monotonic() + 60
    try:
        with opener.open(url, timeout=12) as response:
            if response.headers.get_content_type() not in ("video/mp4", "application/octet-stream"):
                raise StockUnavailable("Pexels nu a returnat un fișier MP4.")
            with NamedTemporaryFile(dir=path.parent, suffix=".part", delete=False) as output:
                temporary = Path(output.name)
                total = 0
                while chunk := response.read(1024 * 1024):
                    total += len(chunk)
                    if total > _MAX_BYTES:
                        raise StockUnavailable("Fundalul Pexels depășește 50 MB.")
                    if monotonic() > deadline:
                        raise StockUnavailable("Descărcarea fundalului Pexels a durat prea mult.")
                    output.write(chunk)
        if total == 0:
            raise StockUnavailable("Fundalul primit de la Pexels este gol.")
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
