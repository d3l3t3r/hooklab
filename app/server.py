"""HookLab – aplicația FastAPI.

Pornire (din folderul proiectului):
    uvicorn app.server:app --port 8000
Mod de probă:
    HOOKLAB_FAKE=1 uvicorn app.server:app --port 8000 --reload
"""
import json
import mimetypes
import os
import re
import shutil
import tempfile
import threading
import traceback
import unicodedata
import zipfile
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask

from app import pipeline

ROOT = pipeline.ROOT
os.chdir(ROOT)                      # modulele și ffmpeg lucrează cu căi relative la proiect
load_dotenv(ROOT / ".env")

MAX_BYTES = 50 * 1024 * 1024
LANGUAGES = ("ro", "en", "auto")
VIBES = ("auto", "party", "summer", "sad", "night", "love")
FONTS = ("montserrat", "anton")
JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")

mimetypes.add_type("video/mp4", ".mp4")
mimetypes.add_type("audio/mpeg", ".mp3")

# un singur job odată
_RUN_LOCK = threading.Lock()

# outputs/ și backup/ se creează ÎNAINTE de montare (StaticFiles cere folderul)
(ROOT / "outputs").mkdir(exist_ok=True)
(ROOT / "backup").mkdir(exist_ok=True)


@asynccontextmanager
async def lifespan(app):
    if os.environ.get("HOOKLAB_PRELOAD") == "1":
        try:
            from app import lyrics
            lyrics.load_model()
        except (ImportError, AttributeError) as e:
            print("ATENȚIE HOOKLAB_PRELOAD: app/lyrics.py sau load_model() lipsește (%r); continui fără." % (e,))
        except Exception:
            print("ATENȚIE HOOKLAB_PRELOAD: modelul Whisper nu s-a putut încărca; continui fără:")
            traceback.print_exc()
    yield


app = FastAPI(title="HookLab", lifespan=lifespan)


def _worker(job_id):
    try:
        pipeline.run_job(job_id)
    except BaseException:
        # run_job prinde deja orice Exception; aici e plasa de siguranță
        try:
            pipeline._log(job_id, traceback.format_exc())
            pipeline.fail(job_id, "A apărut o eroare neașteptată. Vezi error.log.")
        except Exception:
            pass
    finally:
        _RUN_LOCK.release()      # oricum s-ar termina pipeline-ul


def _save(upload, dest):
    """Salvează fișierul urcat, cu limită de 50 MB. Întoarce numărul de octeți."""
    size = 0
    with open(dest, "wb") as out:
        while True:
            chunk = upload.file.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_BYTES:
                return size
            out.write(chunk)
    return size


def _has_file(upload):
    return upload is not None and bool(upload.filename)


@app.post("/jobs")
def create_job(
    mp3: Optional[UploadFile] = File(None),
    lyrics_txt: Optional[UploadFile] = File(None),
    artist: str = Form(""),
    title: str = Form(""),
    language: str = Form("auto"),
    vibe: str = Form("auto"),
    font: str = Form("montserrat"),
):
    if not _RUN_LOCK.acquire(blocking=False):
        raise HTTPException(409, "Se lucrează deja la o piesă. Așteaptă să se termine.")
    started = False
    out_dir = None
    try:
        if not _has_file(mp3):
            raise HTTPException(400, "Alege un fișier mp3.")
        if not mp3.filename.lower().endswith(".mp3"):
            raise HTTPException(400, "Fișierul piesei trebuie să fie .mp3.")
        has_lyrics = _has_file(lyrics_txt)
        if has_lyrics and not lyrics_txt.filename.lower().endswith(".txt"):
            raise HTTPException(400, "Fișierul cu versuri trebuie să fie .txt.")
        language, vibe, font = language.strip().lower(), vibe.strip().lower(), font.strip().lower()
        if language not in LANGUAGES:
            raise HTTPException(400, "Limba trebuie să fie ro, en sau auto.")
        if vibe not in VIBES:
            raise HTTPException(400, "Vibe-ul ales nu există.")
        if font not in FONTS:
            font = "montserrat"

        job_id = datetime.now().strftime("%Y%m%d_%H%M%S")
        n = 1
        while (ROOT / "outputs" / job_id).exists():
            n += 1
            job_id = "%s_%d" % (datetime.now().strftime("%Y%m%d_%H%M%S"), n)
        out_dir = ROOT / "outputs" / job_id
        out_dir.mkdir(parents=True)

        size = _save(mp3, out_dir / "song.mp3")
        if size > MAX_BYTES:
            raise HTTPException(400, "Fișierul mp3 e prea mare (maximum 50 MB).")
        if size == 0:
            raise HTTPException(400, "Fișierul mp3 e gol.")
        if has_lyrics:
            size = _save(lyrics_txt, out_dir / "lyrics.txt")
            if size > MAX_BYTES:
                raise HTTPException(400, "Fișierul cu versuri e prea mare (maximum 50 MB).")

        data = pipeline.new_job(
            job_id,
            song="outputs/%s/song.mp3" % job_id,
            lyrics_txt=("outputs/%s/lyrics.txt" % job_id) if has_lyrics else None,
            artist=artist.strip(), title=title.strip(),
            language=language, vibe=vibe, font=font,
        )
        pipeline.write_job(job_id, data)

        threading.Thread(target=_worker, args=(job_id,), daemon=True).start()
        started = True
        return {"job_id": job_id}
    except BaseException:
        if out_dir is not None and not started:
            shutil.rmtree(out_dir, ignore_errors=True)
        raise
    finally:
        if not started:
            _RUN_LOCK.release()


@app.get("/jobs/{job_id}")
def get_job(job_id: str):
    if not JOB_ID_RE.match(job_id):
        raise HTTPException(404, "Jobul nu există.")
    try:
        data = pipeline.read_job(job_id)
    except FileNotFoundError:
        raise HTTPException(404, "Jobul nu există.")
    except (PermissionError, ValueError):
        raise HTTPException(503, "Jobul se actualizează, încearcă din nou.")
    return JSONResponse(data, headers={"Cache-Control": "no-store"})


def _ascii(text, camel=False):
    """Fără diacritice, spații sau alte caractere speciale."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    if camel:
        text = " ".join(w[:1].upper() + w[1:] for w in text.split())
    return re.sub(r"[^A-Za-z0-9]+", "", text)


def _safe_file(rel):
    """Fișierul din job.json (cale relativă la proiect), doar dacă există în proiect."""
    if not rel:
        return None
    path = (ROOT / rel).resolve()
    if ROOT.resolve() in path.parents and path.is_file():
        return path
    return None


def _zip_response(data, fallback_dir, zip_name):
    """ZIP cu clipurile ok (cu fișier), creditele lor și texte.txt."""
    artist = _ascii(data.get("artist")) or "HookLab"
    hooks = data.get("hooks", [])
    entries = []                      # (cale pe disc, nume în ZIP)
    used = set()
    for c in data.get("clips", []):
        video = _safe_file(c.get("file")) if c.get("status") == "ok" else None
        if video is None:
            continue
        idx = c.get("hook_index", 0)
        label = _ascii(hooks[idx].get("label"), camel=True) if idx < len(hooks) else ""
        base = "%s_%s_%s" % (artist, label or "Hook%d" % (idx + 1), c.get("template", "clip"))
        name, n = base, 1
        while name.lower() in used:
            n += 1
            name = "%s_%d" % (base, n)
        used.add(name.lower())
        entries.append((video, name + ".mp4"))
        credit = _safe_file(c.get("credits"))
        if credit is not None:
            entries.append((credit, name + "_credits.txt"))
    texts = _safe_file(data.get("texts_file")) or _safe_file(
        (fallback_dir / "texte.txt").relative_to(ROOT).as_posix())
    if texts is not None:
        entries.append((texts, "texte.txt"))

    tmp = tempfile.NamedTemporaryFile(suffix=".zip", delete=False)
    tmp.close()
    with zipfile.ZipFile(tmp.name, "w") as z:
        for path, name in entries:
            kind = zipfile.ZIP_STORED if name.endswith(".mp4") else zipfile.ZIP_DEFLATED
            z.write(path, name, compress_type=kind)
    return FileResponse(tmp.name, media_type="application/zip", filename=zip_name,
                        background=BackgroundTask(os.unlink, tmp.name))


@app.get("/jobs/{job_id}/zip")
def job_zip(job_id: str):
    if not JOB_ID_RE.match(job_id):
        raise HTTPException(404, "Jobul nu există.")
    try:
        data = pipeline.read_job(job_id)
    except FileNotFoundError:
        raise HTTPException(404, "Jobul nu există.")
    except (PermissionError, ValueError):
        raise HTTPException(503, "Jobul se actualizează, încearcă din nou.")
    return _zip_response(data, pipeline.job_dir(job_id), "HookLab_%s.zip" % job_id)


DEMO_DIR = ROOT / "backup" / "demo1"
_OUTPUTS_PATH = re.compile(r"^outputs/[^/]+/")


def _demo_job():
    try:
        with open(DEMO_DIR / "job.json", "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        raise HTTPException(404, "Nu există încă un rezultat salvat.")

    def fix(value):
        if isinstance(value, str):
            return _OUTPUTS_PATH.sub("backup/demo1/", value)
        return value

    for key in ("song", "lyrics_txt", "texts_file"):
        data[key] = fix(data.get(key))
    for c in data.get("clips", []):
        for key in ("file", "credits"):
            c[key] = fix(c.get(key))
    return data


@app.get("/demo")
def demo():
    return JSONResponse(_demo_job(), headers={"Cache-Control": "no-store"})


@app.get("/demo/zip")
def demo_zip():
    return _zip_response(_demo_job(), DEMO_DIR, "HookLab_demo.zip")


@app.get("/fake_job.json")
def fake_job():
    return FileResponse(ROOT / "fake_job.json", media_type="application/json")


@app.get("/")
def index():
    page = ROOT / "web" / "index.html"
    if not page.is_file():
        raise HTTPException(404, "Pagina web/index.html nu există încă.")
    return FileResponse(page, media_type="text/html")


# fișiere statice (StaticFiles/FileResponse răspund cu 206 la cereri Range)
app.mount("/outputs", StaticFiles(directory=ROOT / "outputs"), name="outputs")
app.mount("/backup", StaticFiles(directory=ROOT / "backup"), name="backup")
# fonturile și logo-ul: se montează doar dacă folderul există (altfel StaticFiles
# dă eroare 500 la fiecare cerere); fără folder, 404. Dacă le copiezi după pornire,
# repornește serverul.
def _missing(url, message):
    def handler(path: str):
        raise HTTPException(404, message)
    app.add_api_route(url + "/{path:path}", handler, methods=["GET"], include_in_schema=False)


for _url, _folder, _msg in (("/fonts", ROOT / "assets" / "fonts", "Fontul nu există (lipsește assets/fonts)."),
                            ("/brand", ROOT / "assets" / "brand", "Fișierul nu există (lipsește assets/brand).")):
    if _folder.is_dir():
        app.mount(_url, StaticFiles(directory=_folder), name=_url.strip("/"))
    else:
        _missing(_url, _msg)
