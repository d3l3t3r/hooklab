"""HookLab – pipeline-ul unui job: hooks -> lyrics -> captions + render.

Importurile modulelor grele (hooks, lyrics, captions, render) se fac doar în
interiorul funcțiilor, ca `from app import hooks`-ul să nu blocheze pornirea
serverului și ca modul de probă (HOOKLAB_FAKE=1) să nu importe nimic greu.
"""
import copy
import csv
import importlib
import json
import os
import random
import re
import threading
import time
import traceback
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from app import stock
from app import history

ROOT = Path(__file__).resolve().parent.parent
OUTPUTS = ROOT / "outputs"
FAKE_JOB = ROOT / "fake_job.json"

# Un singur lock pentru orice modificare + scriere a lui job.json
# (clipurile se randează în paralel).
_JOB_LOCK = threading.Lock()
_LOG_LOCK = threading.Lock()

MIN_DURATION = 30
DEFAULT_TEMPLATES = ("karaoke", "pov", "beatcut")
SOURCE_MODES = {
    "library": ("library",), "stock": ("stock",), "mixed": ("library", "stock"),
    "original": ("original",), "both": ("original", "library"),
    "original_stock": ("original", "stock"), "all": ("original", "library", "stock"),
}
RELATED_VIBES = {
    "party": ["summer"],
    "summer": ["party"],
    "sad": ["night"],
    "love": ["night"],
    "night": ["sad", "love"],
}
VALID_VIBES = ("party", "summer", "sad", "night", "love")

STEP_ERRORS = {
    "hooks": "Nu am putut analiza piesa.",
    "lyrics": "Nu am putut transcrie versurile.",
    "captions": "Nu am putut scrie textele.",
    "render": "Eroare la generarea clipurilor.",
}


# --------------------------------------------------------------------------
# job.json: scriere atomică și citire cu reîncercări (Windows)
# --------------------------------------------------------------------------

def job_dir(job_id):
    return OUTPUTS / job_id


def job_file(job_id):
    return job_dir(job_id) / "job.json"


def _write_atomic(path, data):
    """job.json.tmp, apoi os.replace. Se apelează doar cu _JOB_LOCK luat."""
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    for attempt in range(10):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 9:
                raise
            time.sleep(0.05)


def write_job(job_id, data):
    with _JOB_LOCK:
        _write_atomic(job_file(job_id), data)


def read_job(job_id):
    """Citește job.json; FileNotFoundError dacă jobul nu există."""
    path = job_file(job_id)
    last = None
    for _ in range(10):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (PermissionError, json.JSONDecodeError) as e:
            last = e
            time.sleep(0.05)
    raise last


def new_job(job_id, song, lyrics_txt, artist, title, language, vibe, font="montserrat"):
    """job.json inițial (formatul din fake_job.json)."""
    return {
        "job_id": job_id,
        "song": song,
        "lyrics_txt": lyrics_txt,
        "artist": artist,
        "title": title,
        "language": language,
        "detected_language": None,
        "vibe": vibe,
        "requested_vibe": vibe,
        "font": font,
        "duration": None,
        "status": {
            "step": "queued",
            "percent": 0,
            "text": "Piesa a fost primită",
            "simulated": [],
        },
        "beats": [],
        "downbeats": [],
        "waveform": [],
        "hooks": [],
        "captions": [],
        "hashtags": [],
        "pov_texts": [],
        "captions_source": None,
        "clips": [],
        "texts_file": None,
    }


def fail(job_id, text):
    """Pune jobul pe 'error' (folosit și de server la o excepție neprinsă)."""
    with _JOB_LOCK:
        try:
            data = read_job(job_id)
        except (OSError, ValueError):
            return
        data["status"].update(step="error", text=text)
        data["status"].pop("eta_seconds", None)
        data["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        for clip in data.get("clips", []):
            if clip.get("status") == "pending":
                clip.update(status="error", error=text)
                clip.pop("loading_text", None)
        _write_atomic(job_file(job_id), data)
    history.record(job_id, "error", text)


def _log(job_id, message):
    try:
        with _LOG_LOCK:
            with open(job_dir(job_id) / "error.log", "a", encoding="utf-8") as f:
                f.write(message.rstrip() + "\n\n")
    except OSError:
        pass


# --------------------------------------------------------------------------
# Starea unui job în memorie; orice modificare trece prin lock
# --------------------------------------------------------------------------

class _Job:
    def __init__(self, job_id):
        self.id = job_id
        self.data = read_job(job_id)
        self.data["status"].setdefault("simulated", [])

    def update(self, fn=None, step=None, percent=None, text=None):
        with _JOB_LOCK:
            st = self.data["status"]
            previous = st["step"]
            if step is not None:
                st["step"] = step
                if step != previous and step in ("error", "done"):
                    self.data["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            if percent is not None:
                st["percent"] = percent
            if text is not None:
                st["text"] = text
            if fn is not None:
                fn(self.data)
            _write_atomic(job_file(self.id), self.data)
        if step is not None and step != previous:
            history.record(self.id, "error" if step == "error" else "step",
                           text or step, step=step, percent=percent)

    def simulate(self, name):
        def f(d):
            if name not in d["status"]["simulated"]:
                d["status"]["simulated"].append(name)
        self.update(f)
        history.record(self.id, "warning", f"Pasul {name} a folosit date de probă.")

    def snapshot(self):
        with _JOB_LOCK:
            return copy.deepcopy(self.data)


def _module(job, name):
    """Modulul app.<name> sau None dacă lipsește (mod mixt)."""
    try:
        return importlib.import_module("app." + name)
    except ImportError as e:
        _log(job.id, "[mod mixt] app.%s nu poate fi importat: %r" % (name, e))
        return None


def _function(job, name, func):
    """Funcția cerută din modul sau None (fișier lipsă/gol, ImportError, AttributeError)."""
    mod = _module(job, name)
    if mod is None:
        return None
    try:
        return getattr(mod, func)
    except AttributeError:
        _log(job.id, "[mod mixt] app.%s nu are funcția %s." % (name, func))
        return None


def _load_fake():
    with open(FAKE_JOB, "r", encoding="utf-8") as f:
        return json.load(f)


# --------------------------------------------------------------------------
# Funcții ajutătoare
# --------------------------------------------------------------------------

def _rel(path):
    return Path(path).relative_to(ROOT).as_posix()


def _words_in(words, start, end):
    return [w for w in words if start <= w["start"] < end]


def _all_text(hooks):
    return " ".join(w["word"] for h in hooks for w in h.get("words", []))


def _write_texts(job, d):
    """texte.txt: caption-uri, hashtag-uri pe un rând, texte POV, rândul despre TikTok."""
    lines = ["CAPTION-URI"]
    lines += ["%d. %s" % (i + 1, c) for i, c in enumerate(d["captions"])]
    lines += ["", "HASHTAG-URI", " ".join(d["hashtags"]), "", "TEXTE POV"]
    lines += ["%d. %s" % (i + 1, t) for i, t in enumerate(d["pov_texts"])]
    lines += ["", "Pe TikTok: la postare alege sunetul oficial al piesei, dacă există."]
    path = job_dir(job.id) / "texte.txt"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return _rel(path)


def _load_credits():
    """assets/credits.csv (fisier, vibe, autor, link) -> {(fisier, vibe): rând, fisier: rând}."""
    rows = {}
    try:
        with open(ROOT / "assets" / "credits.csv", "r", encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                name = (r.get("fisier") or "").strip()
                if name:
                    rows[(name, (r.get("vibe") or "").strip())] = r
                    rows.setdefault(name, r)
    except (OSError, csv.Error):
        pass
    return rows


def _credits_text(d, clip, rows):
    lines = []
    song = " – ".join(x for x in (d.get("artist"), d.get("title")) if x)
    lines.append("Piesa: %s" % (song or "-"))
    lines.append("")
    lines.append("Fundaluri video:")
    if clip.get("source") == "original":
        lines.append("- Video original încărcat.")
    material = clip.get("stock_material")
    if material:
        for item in [material, *material.get("additional", [])]:
            lines.append("- %s | Pexels | %s" % (item["author"] or "Autor Pexels", item["url"]))
        if material.get("topic"):
            origin = "versuri" if material.get("matched_by") == "lyrics" else "vibe"
            lines.append(f"- Căutare vizuală după {origin}: {material['topic']}")
    for bg in clip.get("backgrounds", []) if clip.get("source") == "library" or not clip.get("source") else []:
        parts = bg.replace("\\", "/").split("/")
        name = parts[-1]
        vibe = parts[-2] if len(parts) > 1 else ""
        r = rows.get((name, vibe)) or rows.get(name)
        if r:
            lines.append("- %s | autor: %s | %s" % (
                name, (r.get("autor") or "").strip(), (r.get("link") or "").strip()))
        else:
            lines.append("- %s" % name)
    if d.get("captions_source") == "api":
        lines += ["", "Text propus de AI (Claude)"]
    return "\n".join(lines) + "\n"


def _finalize_outputs(job):
    """După render: texte.txt și clip_XX_credits.txt pentru clipurile ok."""
    d = job.snapshot()
    rows = _load_credits()
    credits = {}
    texts = None
    try:
        texts = _write_texts(job, d)
    except OSError:
        _log(job.id, "texte.txt nu s-a putut scrie\n" + traceback.format_exc())
    for c in d["clips"]:
        if c["status"] != "ok":
            continue
        try:
            path = job_dir(job.id) / (c["id"] + "_credits.txt")
            path.write_text(_credits_text(d, c, rows), encoding="utf-8")
            credits[c["id"]] = _rel(path)
        except OSError:
            _log(job.id, "[%s] creditele nu s-au putut scrie\n%s" % (c["id"], traceback.format_exc()))

    def f(x):
        x["texts_file"] = texts
        for c in x["clips"]:
            c["credits"] = credits.get(c["id"])
    job.update(f)


def _library_files(folder, recursive=False):
    paths = folder.rglob("*") if recursive else folder.glob("*")
    return sorted(p for p in paths if p.suffix.lower() == ".mp4" and p.is_file())


def _pool(vibe):
    """Fundalurile vibe-ului ales + ale celui înrudit, amestecate."""
    base = ROOT / "assets" / "backgrounds"
    files = []
    for v in [vibe] + RELATED_VIBES.get(vibe, []):
        folder = base / v
        if folder.is_dir():
            files += _library_files(folder)
    if not files and base.is_dir():
        files = _library_files(base, recursive=True)
    files = [_rel(f) for f in files]
    random.shuffle(files)
    return files


def _keywords(text):
    normalized = unicodedata.normalize("NFKD", text.casefold())
    return set(re.findall(r"[^\W\d_]{3,}", "".join(c for c in normalized if not unicodedata.combining(c))))


def _match_backgrounds(hook, pool, catalog, credits):
    words = _keywords(" ".join(w["word"] for w in hook.get("words", [])))
    if not words or hook.get("lyrics_status") in ("error", "simulated"):
        return pool
    ranked = []
    for path in catalog:
        filename = Path(path).name
        meta = credits.get((filename, Path(path).parent.name)) or credits.get(filename) or {}
        keywords = _keywords(Path(path).stem + " " + (meta.get("tags") or ""))
        score = len(words & keywords)
        if score:
            ranked.append((score, path))
    ranked.sort(key=lambda result: -result[0])
    return [path for _, path in ranked] or pool


def _plan_clips(job_id, hooks, templates, captions, pov_texts, vibe,
                source_video=None, source_mode="library"):
    sources = SOURCE_MODES[source_mode]
    include_library = "library" in sources
    pool = _pool(vibe) if include_library else []
    catalog = list(dict.fromkeys(pool + [
        _rel(path) for path in _library_files(ROOT / "assets/backgrounds", recursive=True)
    ])) if include_library else []
    credits = _load_credits() if catalog else {}
    clips = []
    pos = 0       # fiecare clip simplu primește alt fundal
    pov_n = 0
    caption_n = 0
    for hook in hooks:
        matches = _match_backgrounds(hook, pool, catalog, credits)
        for requested in DEFAULT_TEMPLATES:
            tpl = "pov" if requested == "karaoke" and not hook.get("has_vocals") else requested
            if tpl not in templates:
                continue
            pov_text = None
            if tpl == "pov":
                pov_text = pov_texts[pov_n % len(pov_texts)] if pov_texts else ""
                pov_n += 1
            variants = []
            if source_video and "original" in sources and tpl != "beatcut":
                variants.append(("original", [source_video]))
            if include_library:
                if tpl == "beatcut":
                    bgs = [matches[(pos + i) % len(matches)] for i in range(5)] if matches else []
                else:
                    bgs = [matches[pos % len(matches)]] if matches else []
                pos += 1
                variants.append(("library", bgs))
            if "stock" in sources:
                variants.append(("stock", []))
            caption = captions[caption_n % len(captions)] if captions else ""
            caption_n += bool(variants)
            for source, backgrounds in variants:
                cid = f"clip_{len(clips) + 1:02d}"
                clips.append({
                    "id": cid, "hook_index": hook["index"], "template": tpl, "source": source,
                    "requested_template": requested,
                    "file": f"outputs/{job_id}/{cid}.mp4",
                    "credits": f"outputs/{job_id}/{cid}_credits.txt",
                    "caption": caption, "pov_text": pov_text, "score": hook.get("score"),
                    "status": "pending", "error": None, "backgrounds": backgrounds,
                })
    return clips


def _attach_stock(data, clip, cache):
    if clip.get("source") != "stock" or clip["backgrounds"]:
        return
    hook = data["hooks"][clip["hook_index"]]
    words = _keywords(" ".join(w["word"] for w in hook.get("words", [])))
    if hook.get("lyrics_status") in ("error", "simulated"):
        words = set()
    topic, match = stock.topic_for(words, data["vibe"])
    count = 3 if clip["template"] == "beatcut" else 1
    key = (topic, count)
    if key not in cache:
        try:
            cache[key] = stock.find_videos(topic, job_dir(data["job_id"]) / "stock", count,
                                           search_cache=cache.setdefault("search", {}))
        except stock.StockUnavailable as error:
            cache[key] = error
    materials = cache[key]
    if isinstance(materials, stock.StockUnavailable):
        raise stock.StockUnavailable(str(materials))
    clip["backgrounds"] = [_rel(path) for path, _ in materials]
    first = materials[0][1]
    clip["stock_material"] = {**first, "matched_by": match, "additional": [item[1] for item in materials[1:]]}



# --------------------------------------------------------------------------
# Pașii
# --------------------------------------------------------------------------

class _TooShort(Exception):
    pass


def _step_hooks(job, fake):
    job.update(step="hooks", percent=0, text="Se caută momentele din piesă")
    d = job.snapshot()
    find_hooks = _function(job, "hooks", "find_hooks")
    if find_hooks:
        res = find_hooks(d["song"])
        hooks = res["hooks"]
        for h in hooks:
            h.setdefault("words", [])
        beats, downbeats = res.get("beats", []), res.get("downbeats", [])
        waveform = res.get("waveform", [])
        duration = res.get("duration")
    else:
        job.simulate("hooks")
        hooks = copy.deepcopy(fake["hooks"])
        beats, downbeats, duration = fake["beats"], fake["downbeats"], fake["duration"]
        waveform = fake.get("waveform", [])

    def f(x):
        x["hooks"], x["beats"], x["downbeats"], x["duration"] = hooks, beats, downbeats, duration
        x["waveform"] = waveform
    job.update(f, percent=15, text="Momentele sunt gata")
    if duration is not None and duration < MIN_DURATION:
        raise _TooShort()


def _web_lyrics(job, d, out_dir):
    """Fără .txt urcat: 1) identifică piesa cu Shazam → LRCLIB, 2) fallback LRCLIB formular/filename, 3) Whisper."""
    try:
        from app import lyrics_web, shazam_id

        found = None
        identified = None
        song_path = ROOT / d["song"]
        if song_path.is_file():
            job.update(text="Se identifică piesa (Shazam)…")
            identified = shazam_id.identify_song(str(song_path), d.get("duration"))
        if identified:
            shazam_artist, shazam_title = identified["artist"], identified["title"]

            def save_id(x):
                x["identified_by"] = "shazam"
                x["identified_artist"] = shazam_artist
                x["identified_title"] = shazam_title
                if not x.get("artist"):
                    x["artist"] = shazam_artist
                if not x.get("title"):
                    x["title"] = shazam_title

            job.update(save_id, text="Piesă identificată: %s – %s. Se caută versurile…" % (shazam_artist, shazam_title))
            history.record(job.id, "step", "Piesă identificată prin Shazam: %s – %s" % (shazam_artist, shazam_title))
            found = lyrics_web.find_lyrics(shazam_artist, shazam_title, "", d.get("duration"))

        if not found:
            job.update(text="Se caută versurile pe internet…")
            found = lyrics_web.find_lyrics(d.get("artist"), d.get("title"),
                                           d.get("input_filename") or "", d.get("duration"))
        if not found:
            history.record(job.id, "step",
                           "Nu am găsit versurile online (piesă nelansată sau negăsită); transcriem automat cu AI.")
            return None
        path = out_dir + "/lyrics.txt"
        (ROOT / path).write_text(found["text"].strip() + "\n", encoding="utf-8")
        if found.get("synced"):
            (ROOT / (out_dir + "/synced.lrc")).write_text(found["synced"].strip() + "\n", encoding="utf-8")

        origin = "Shazam + LRCLIB" if identified else "LRCLIB"

        def f(x):
            x["lyrics_txt"] = path
            x["lyrics_source"] = "%s: %s – %s" % (origin, found["artist"], found["title"])
        job.update(f, text="Versuri găsite (%s): %s – %s" % (origin, found["artist"], found["title"]))
        history.record(job.id, "step", "Versuri luate din %s: %s – %s" % (origin, found["artist"], found["title"]))
        return path
    except Exception:
        _log(job.id, "[lyrics_web]\n" + traceback.format_exc())
        return None


def _step_lyrics(job, fake):
    job.update(step="lyrics", percent=15, text="Se transcrie piesa completă…")
    d = job.snapshot()
    hooks = d["hooks"]
    out_dir = "outputs/%s" % job.id
    lyrics_txt = (out_dir + "/lyrics.txt") if d.get("lyrics_txt") else None
    requested = d["language"]

    # HOOKLAB_WHISPER_ONLY=1: doar ce aude Whisper (fără .txt urcat, fără LRCLIB), ca test
    whisper_only = os.environ.get("HOOKLAB_WHISPER_ONLY") == "1"
    if whisper_only:
        lyrics_txt = None
        job.update(lambda x: x.update(lyrics_txt=None, lyrics_source="doar Whisper"))
        history.record(job.id, "step", "Mod doar Whisper: fără versuri din fișier sau de pe internet.")

    get_words = _function(job, "lyrics", "get_words")
    if get_words and not lyrics_txt and not whisper_only:
        lyrics_txt = _web_lyrics(job, d, out_dir)
    review_by_hook = []
    sections = []
    reference_lines = []
    transcription_error = False
    if get_words:
        try:
            res = get_words(d["song"], out_dir, hooks, requested, lyrics_txt)
            language = res.get("language")
            words_by_hook = res["words_by_hook"]
            review_by_hook = res.get("review_by_hook", [])
            sections = res.get("sections", [])
            reference_lines = res.get("reference_lines", [])
        except Exception:
            _log(job.id, traceback.format_exc())
            transcription_error = True
            history.record(job.id, "warning", "Transcrierea a eșuat. Continuăm cu șabloanele fără versuri.")
            language = None
            words_by_hook = [[] for _ in hooks]
    else:
        job.simulate("lyrics")
        language = None
        # cuvintele din fake_job.json, mutate la startul fiecărui hook real
        # (la hook-uri simulate mutarea e 0)
        words_by_hook = []
        for i, h in enumerate(hooks):
            if i < len(fake["hooks"]):
                fh = fake["hooks"][i]
                shift = h["start"] - fh["start"]
                words_by_hook.append([
                    {"word": w["word"],
                     "start": round(w["start"] + shift, 3),
                     "end": round(w["end"] + shift, 3)}
                    for w in fh["words"]])
            else:
                words_by_hook.append([])
    if lyrics_txt and not reference_lines:
        try:
            from app.lyrics import _is_heading, _read_lyrics
            reference_lines = [
                {"text": line, "status": "heading" if _is_heading(line) else "needs_review"}
                for line in _read_lyrics(lyrics_txt)
            ]
        except (OSError, UnicodeError):
            history.record(job.id, "warning", "Fișierul cu versuri nu a putut fi citit ca text UTF-8.")
    if not language:
        language = requested if requested in ("ro", "en", "es") else "ro"

    job.update(lambda x: x.__setitem__("detected_language", language), percent=30)

    refine = _function(job, "hooks", "refine_hooks")
    if refine:
        new_hooks = refine(hooks, words_by_hook, d["downbeats"])
        for h in new_hooks:
            h.setdefault("words", [])
            h.setdefault("has_vocals", len(h["words"]) >= 4)
    else:
        new_hooks = copy.deepcopy(hooks)
        for i, h in enumerate(new_hooks):
            ws = words_by_hook[i] if i < len(words_by_hook) else []
            h["words"] = _words_in(ws, h["start"], h["end"])
            h["has_vocals"] = len(h["words"]) >= 4

    for i, hook in enumerate(new_hooks):
        ranges = review_by_hook[i] if i < len(review_by_hook) else []
        hook["lyrics_review"] = [
            {"start": round(max(r["start"], hook["start"]), 2),
             "end": round(min(r["end"], hook["end"]), 2)}
            for r in ranges if r["start"] < hook["end"] and r["end"] > hook["start"]
        ]
        if transcription_error:
            hook["lyrics_status"] = "error"
        elif not get_words:
            hook["lyrics_status"] = "simulated"
        elif hook["lyrics_review"]:
            hook["lyrics_status"] = "needs_review"
        else:
            hook["lyrics_status"] = "ready" if hook["has_vocals"] else "no_vocals"

    def f(x):
        x["hooks"] = new_hooks
        x["lyrics_sections"] = sections
        x["lyrics_reference"] = reference_lines
    job.update(f, percent=40, text="Versurile sunt gata")


def _step_captions(job, fake, d):
    started_at = time.monotonic()
    history.record(job.id, "step", "Se scriu caption-urile.", step="captions")
    chosen = d["vibe"] if d["vibe"] in VALID_VIBES else None
    make = _function(job, "captions", "make_captions")
    if make:
        res = make(_all_text(d["hooks"]), d["detected_language"], chosen,
                   d["artist"], d["title"])
    else:
        job.simulate("captions")
        res = {"vibe": fake["vibe"], "captions": fake["captions"],
               "hashtags": fake["hashtags"], "pov_texts": fake["pov_texts"],
               "source": fake["captions_source"]}
    vibe = chosen or res.get("vibe")
    if vibe not in VALID_VIBES:
        vibe = "party"

    def f(x):
        x["vibe"] = vibe
        x["captions"] = list(res.get("captions", []))
        x["hashtags"] = list(res.get("hashtags", []))
        x["pov_texts"] = list(res.get("pov_texts", []))
        x["captions_source"] = res.get("source")
    job.update(f)
    history.record(job.id, "step", "Caption-urile sunt gata.", step="captions",
                   elapsed_seconds=round(time.monotonic() - started_at, 2), source=res.get("source"))
    if res.get("warning"):
        history.record(job.id, "warning", res["warning"])


def propose_clip_repair(job_id, clip, error):
    local = _library_files(ROOT / "assets/backgrounds", recursive=True) if clip.get("source") == "stock" else []
    action = "use_library" if local else "retry_clip"
    history.propose(job_id, action, clip["id"], error, automatic=True)


def _step_render(job, fake):
    d = job.snapshot()
    render = _module(job, "render")
    templates = getattr(render, "TEMPLATES", None) or DEFAULT_TEMPLATES
    render_clip = getattr(render, "render_clip", None) if render else None
    if render_clip is None:
        job.simulate("render")

    def plan(data):
        vibe = data["vibe"] if data["vibe"] in VALID_VIBES else "party"
        return _plan_clips(job.id, data["hooks"], templates, data["captions"],
                           data["pov_texts"], vibe, data.get("source_video"),
                           data.get("source_mode", "library"))

    clips = plan(d)
    total = len(clips)

    def put(x):
        x["clips"] = copy.deepcopy(clips)
        for clip in x["clips"]:
            if clip["source"] == "stock":
                clip["loading_text"] = "Se caută fundal pe Pexels…"
        x["status"]["clips_total"] = total
        x["status"]["clips_finished"] = 0
    job.update(put, step="render", percent=50,
               text="Se generează clipul 1 din %d" % total)

    state = {"done": 0, "rendered": 0}
    def finish(i, ok, error):
        def f(x):
            c = x["clips"][i]
            c["status"] = "ok" if ok else "error"
            c.pop("loading_text", None)
            c["error"] = error
            if render_clip is None:        # mod mixt: ok, dar fără fișier
                c["file"] = None
            if not ok:
                c["credits"] = None
            state["done"] += 1
            state["rendered"] += int(ok and render_clip is not None)
        # procentul și textul se calculează după ce clipul e numărat
        with _JOB_LOCK:
            f(job.data)
            n = state["done"]
            st = job.data["status"]
            st["percent"] = min(99, 50 + int(n * 50 / total)) if total else 99
            st["text"] = "Se generează clipul %d din %d" % (min(n + 1, total), total)
            st["clips_finished"] = n
            if state["rendered"]:
                st["eta_seconds"] = round((time.monotonic() - render_started) * (total - n) / n)
            _write_atomic(job_file(job.id), job.data)
        clip = clips[i]
        history.record(job.id, "clip_ok" if ok else "clip_error",
                       error or ("Clip randat" if render_clip else "Clip simulat"),
                       clip=clip["id"], template=clip["template"], source=clip.get("source"))
        if not ok:
            propose_clip_repair(job.id, clip, error)

    def work(i):
        c = clips[i]
        try:
            job.update(lambda x: x["clips"][i].update(loading_text="Se randează clipul…"))
            snap = job.snapshot()
            text = c["pov_text"] if c["template"] == "pov" else None
            render_clip(snap, c["hook_index"], c["template"], c["file"],
                        c["backgrounds"], text)
            if not (ROOT / c["file"]).exists():
                raise RuntimeError("Clipul nu a fost creat.")
            finish(i, True, None)
        except Exception as e:
            _log(job.id, "[%s] %s\n%s" % (c["id"], e, traceback.format_exc()))
            message = str(e) if isinstance(e, ValueError) else "Clipul nu a putut fi randat. Vezi error.log."
            finish(i, False, message)

    render_started = time.monotonic()
    workers = max(1, int(os.environ.get("HOOKLAB_WORKERS", "2") or 2))
    with ThreadPoolExecutor(max_workers=1) as text_pool, ThreadPoolExecutor(max_workers=workers) as pool:
        texts = text_pool.submit(_step_captions, job, fake, d)
        # Karaoke and beatcut from local sources can render before the post text.
        early = {i for i, clip in enumerate(clips)
                 if render_clip and clip["template"] != "pov" and clip["backgrounds"]
                 and (d["vibe"] in VALID_VIBES or clip["source"] == "original")}
        futures = [pool.submit(work, i) for i in sorted(early)]
        texts.result()
        final = job.snapshot()
        planned = plan(final)
        for i, clip in enumerate(planned):
            if i not in early:
                clips[i] = clip

        def apply_texts(x):
            for i, clip in enumerate(planned):
                target = x["clips"][i]
                target["caption"] = clip["caption"]
                if i not in early:
                    target.update(clip)
        job.update(apply_texts)

        if render_clip is None:
            for i in range(total):
                finish(i, True, None)
        else:
            futures.extend(pool.submit(work, i) for i in range(total)
                           if i not in early and clips[i]["source"] != "stock")
            cache = {}
            for i, clip in enumerate(clips):
                if clip["source"] != "stock":
                    continue
                try:
                    _attach_stock(final, clip, cache)
                except stock.StockUnavailable as error:
                    finish(i, False, str(error))
                    continue
                job.update(lambda x: x["clips"][i].update(clip, loading_text="Fundal găsit. Așteaptă randarea…"))
                futures.append(pool.submit(work, i))
            for future in as_completed(futures):
                future.result()

    _finalize_outputs(job)
    ok = sum(1 for c in job.snapshot()["clips"] if c["status"] == "ok")
    if not total:
        message = "Niciun șablon disponibil pentru momentele găsite. Verifică versurile sau adaugă-le manual."
    elif ok < total:
        message = f"Gata: {ok} din {total} clipuri generate. Verifică erorile de pe carduri."
    else:
        message = f"Gata: {ok} clipuri generate"
    job.update(lambda x: x["status"].pop("eta_seconds", None), step="done", percent=100, text=message)


# --------------------------------------------------------------------------
# Modul de probă (HOOKLAB_FAKE=1)
# --------------------------------------------------------------------------

def _run_fake(job):
    fake = _load_fake()
    pause = 1.0

    job.update(step="hooks", percent=0, text="Se caută momentele din piesă")
    time.sleep(pause)

    def f(x):
        x["duration"] = fake["duration"]
        x["beats"] = fake["beats"]
        x["downbeats"] = fake["downbeats"]
        hooks = copy.deepcopy(fake["hooks"])
        for h in hooks:
            h["words"] = []
            h.pop("has_vocals", None)
        x["hooks"] = hooks
    job.update(f, percent=15, text="Momentele sunt gata")

    job.update(step="lyrics", percent=15, text="Se transcriu versurile hook-urilor")
    time.sleep(pause)

    def f(x):
        x["detected_language"] = fake["detected_language"]
        x["hooks"] = copy.deepcopy(fake["hooks"])
    job.update(f, percent=40, text="Versurile sunt gata")

    job.update(step="captions", percent=40, text="Se scriu caption-urile")
    time.sleep(pause)

    def f(x):
        if x["vibe"] not in VALID_VIBES:
            x["vibe"] = fake["vibe"]
        x["captions"] = list(fake["captions"])
        x["hashtags"] = list(fake["hashtags"])
        x["pov_texts"] = list(fake["pov_texts"])
        x["captions_source"] = fake["captions_source"]
    job.update(f, percent=50, text="Caption-urile sunt gata")

    clips = copy.deepcopy(fake["clips"])
    total = len(clips)
    for c in clips:
        c["status"] = "pending"
        c["error"] = None
        c["file"] = None          # fără fișier: pagina arată dreptunghiul gri
        c["credits"] = None

    def f(x):
        x["clips"] = clips
    job.update(f, step="render", percent=50,
               text="Se generează clipul 1 din %d" % total)
    time.sleep(pause)
    for i in range(total):
        def f(x, i=i):
            x["clips"][i]["status"] = "ok"
        job.update(f, percent=50 + int((i + 1) * 50 / total),
                   text="Se generează clipul %d din %d" % (min(i + 2, total), total))
        time.sleep(0.2)
    _finalize_outputs(job)
    job.update(step="done", percent=100, text="Gata: %d clipuri generate" % total)


# --------------------------------------------------------------------------
# Punctul de intrare
# --------------------------------------------------------------------------

def run_job(job_id):
    job = _Job(job_id)
    step = "hooks"
    try:
        if os.environ.get("HOOKLAB_FAKE") == "1":
            step = "hooks"
            _run_fake(job)
            return
        fake = None
        try:
            fake = _load_fake()
        except (OSError, ValueError):
            pass
        step = "hooks"
        _step_hooks(job, fake)
        step = "lyrics"
        _step_lyrics(job, fake)
        step = "render"
        _step_render(job, fake)
    except _TooShort:
        job.update(step="error", text="Piesa e prea scurtă (minimum 30 de secunde).")
    except Exception:
        _log(job_id, "[%s] eroare neprinsă\n%s" % (step, traceback.format_exc()))
        job.update(step="error", text=STEP_ERRORS.get(step, "A apărut o eroare. Vezi error.log."))
