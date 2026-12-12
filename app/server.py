"""HookLab – aplicația FastAPI.

Pornire (din folderul proiectului):
    uvicorn app.server:app --port 8000
Mod de probă:
    HOOKLAB_FAKE=1 uvicorn app.server:app --port 8000 --reload
"""
import mimetypes
import os
import re
import shutil
import threading
import traceback
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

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
        except Exception:
            print("HOOKLAB_PRELOAD: modelul Whisper nu s-a putut încărca:")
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
# fonturile și logo-ul: check_dir=False, ca serverul să pornească și fără ele
app.mount("/fonts", StaticFiles(directory=ROOT / "assets" / "fonts", check_dir=False), name="fonts")
app.mount("/brand", StaticFiles(directory=ROOT / "assets" / "brand", check_dir=False), name="brand")
