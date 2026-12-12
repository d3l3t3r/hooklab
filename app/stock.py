"""Find a licensed stock background using topic keywords."""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic
from urllib.error import HTTPError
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
    if not isinstance(url, str):
        return False
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        return (parsed.scheme == "https" and not parsed.username and not parsed.password
                and parsed.port in (None, 443)
                and (host in {"videos.pexels.com", "www.pexels.com", "images.pexels.com",
                              "static-videos.pexels.com", "player.vimeo.com", "vod-progressive.akamaized.net"}
                     or host.endswith(".vimeocdn.com")))
    except ValueError:
        return False


class _MediaRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _is_pexels_media(newurl):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _search(opener, key, query, portrait):
    params = {"query": query, "per_page": 12}
    if portrait:
        params["orientation"] = "portrait"
    request = Request(f"{_SEARCH}?{urlencode(params)}", headers={
        "Authorization": key, "Accept": "application/json", "User-Agent": "HookLab/1.0",
    })
    try:
        with opener.open(request, timeout=8) as response:
            data = json.loads(response.read(2 * 1024 * 1024))
    except HTTPError as error:
        messages = {
            401: "Pexels nu a acceptat cheia API (401). Verifică PEXELS_API_KEY.",
            403: "Cererea către Pexels a fost refuzată (403). Verifică accesul cheii și al rețelei.",
            429: "Pexels a atins limita de solicitări. Reîncearcă mai târziu.",
        }
        raise StockUnavailable(messages.get(error.code, f"Căutarea Pexels a eșuat (HTTP {error.code}).")) from error
    except (OSError, ValueError) as error:
        raise StockUnavailable("Pexels nu a răspuns sau a trimis un răspuns invalid.") from error
    if not isinstance(data, dict) or not isinstance(data.get("videos"), list):
        raise StockUnavailable("Pexels a returnat un răspuns invalid. Reîncearcă mai târziu.")
    return data["videos"]


def _video_files(video):
    files = video.get("video_files")
    if not isinstance(files, list):
        return []
    return sorted(
        (item for item in files if isinstance(item, dict)
         and item.get("file_type") == "video/mp4" and item.get("quality") != "hls"
         and isinstance(item.get("width"), int) and item["width"] > 0
         and isinstance(item.get("height"), int) and item["height"] > 0
         and _is_pexels_media(item.get("link"))),
        key=lambda item: (item["width"] >= item["height"], abs(item["width"] - 720)),
    )


def find_video(query, directory):
    key = os.getenv("PEXELS_API_KEY", "").strip()
    if not key:
        raise StockUnavailable("Stock online indisponibil. Configurează PEXELS_API_KEY pe server.")
    search = build_opener(_NoRedirect())
    media = build_opener(_MediaRedirect())
    attempted = set()
    download_error = None
    for portrait in (True, False):
        for video in _search(search, key, query, portrait):
            if not isinstance(video, dict) or not isinstance(video.get("id"), int):
                continue
            files = _video_files(video)
            for item in files[:2]:
                path = directory / f'pexels_{video["id"]}.mp4'
                if not path.is_file():
                    url = item["link"]
                    if url in attempted or len(attempted) >= 4:
                        continue
                    attempted.add(url)
                    try:
                        directory.mkdir(parents=True, exist_ok=True)
                        _download(media, url, path)
                    except (OSError, StockUnavailable) as error:
                        download_error = error
                        continue
                user = video.get("user")
                link = video.get("url")
                if not isinstance(link, str) or not link.startswith(PEXELS_HOME):
                    link = PEXELS_HOME
                return path, {"provider": "Pexels", "author": user.get("name", "") if isinstance(user, dict) else "",
                              "url": link, "topic": query}
    if download_error:
        raise StockUnavailable("Pexels a găsit clipuri, dar fișierele video nu au putut fi descărcate.") from download_error
    raise StockUnavailable("Pexels nu a găsit un fundal video pentru acest moment.")


def _download(opener, url, path):
    temporary = None
    deadline = monotonic() + 60
    try:
        request = Request(url, headers={"User-Agent": "HookLab/1.0", "Accept": "video/mp4, application/octet-stream"})
        with opener.open(request, timeout=12) as response:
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
