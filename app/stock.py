"""Find a licensed stock background using topic keywords."""

import json
import os
import re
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
    "ocean waves": {"ocean", "val", "valuri", "waves", "wave", "sea", "beach", "plaja", "playa", "olas"},
    "rain": {"ploaie", "ploua", "rain", "rainy", "storm", "furtuna", "lluvia", "llueve"},
    "city streets": {"oras", "city", "street", "streets", "strada", "strazi", "ciudad", "calle", "calles"},
    "night lights": {"lights", "lumini", "neon", "night", "noapte", "noche", "luces"},
    "mountain landscape": {"munte", "munti", "mountain", "mountains", "montana", "montanas"},
    "forest": {"forest", "padure", "paduri", "bosque"},
    "sunset silhouettes": {"sunset", "apus", "sun", "soare", "atardecer"},
    "dance party": {"dance", "dans", "dansez", "party", "petrecere", "baile", "fiesta"},
    "driving on a road": {"drum", "drumuri", "road", "driving", "masina", "carretera", "coche"},
    "snow winter": {"zapada", "ninge", "snow", "winter", "nieve", "invierno"},
}
_SCENES = (
    ("rainy city streets", "rain", "city streets"),
    ("night city lights", "night lights", "city streets"),
    ("sunset ocean waves", "sunset silhouettes", "ocean waves"),
)
_VIBES = {
    "party": "dance party", "summer": "summer beach", "sad": "rain city",
    "night": "night city lights", "love": "sunset silhouettes",
}


def topic_for(words, vibe):
    """Return a visual search and how it was inferred from this hook."""
    scores = {topic: len(terms & words) for topic, terms in _TOPICS.items()}
    for query, first, second in _SCENES:
        if scores[first] and scores[second]:
            scores[query] = scores[first] + scores[second]
    best = max(scores, key=lambda query: (scores[query], len(query.split())))
    if scores[best]:
        return best, "lyrics"
    return _VIBES.get(vibe, "cinematic landscape"), "vibe"


def rank_videos(videos, query):
    """Prefer an explicit match in the Pexels page slug; preserve API order for ties."""
    terms = set(query.split())

    def overlap(video):
        url = video.get("url")
        if not isinstance(url, str) or not url.startswith(PEXELS_HOME):
            return 0
        return len(terms & set(re.findall(r"[a-z]+", url[len(PEXELS_HOME):].lower())))

    return sorted((video for video in videos if isinstance(video, dict)), key=overlap, reverse=True)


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
    return find_videos(query, directory, 1)[0]


def find_videos(query, directory, count, search_cache=None):
    key = os.getenv("PEXELS_API_KEY", "").strip()
    if not key:
        raise StockUnavailable("Stock online indisponibil. Configurează PEXELS_API_KEY pe server.")
    search = build_opener(_NoRedirect())
    media = build_opener(_MediaRedirect())
    attempted = set()
    selected, selected_ids = [], set()
    download_error = None
    search_cache = {} if search_cache is None else search_cache
    for portrait in (True, False):
        if selected and count > 1:
            break  # Keep the clips already obtained from the same API response.
        cache_key = (query, portrait)
        if cache_key not in search_cache:
            search_cache[cache_key] = rank_videos(_search(search, key, query, portrait), query)
        for video in search_cache[cache_key]:
            if not isinstance(video.get("id"), int) or video["id"] in selected_ids:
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
                selected.append((path, {"provider": "Pexels", "author": user.get("name", "") if isinstance(user, dict) else "",
                                        "url": link, "topic": query}))
                selected_ids.add(video["id"])
                break
            if len(selected) >= count:
                return selected
    if selected:
        return selected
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
