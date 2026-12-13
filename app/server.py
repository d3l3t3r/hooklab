"""HookLab – aplicația FastAPI.

Pornire (din folderul proiectului):
    uvicorn app.server:app --port 8000
Mod de probă:
    HOOKLAB_FAKE=1 uvicorn app.server:app --port 8000 --reload
"""
import json
from copy import deepcopy
import mimetypes
import os
import re
import shutil
import subprocess
import tempfile
import threading
import traceback
import unicodedata
import zipfile
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Optional
from uuid import uuid4

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, FiniteFloat
from starlette.background import BackgroundTask

from app import history, history_assist, pipeline
from app.subtitles import clip_review, unresolved_review

ROOT = pipeline.ROOT
os.chdir(ROOT)                      # modulele și ffmpeg lucrează cu căi relative la proiect
load_dotenv(ROOT / ".env")

MIB = 1024 * 1024
MAX_BYTES = 50 * MIB
MAX_VIDEO_BYTES = 500 * MIB
MAX_DURATION = 600
LANGUAGES = ("ro", "en", "es", "auto")
VIBES = ("auto", "party", "summer", "sad", "night", "love")
FONTS = ("montserrat", "anton")
JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")

mimetypes.add_type("video/mp4", ".mp4")
mimetypes.add_type("audio/mpeg", ".mp3")

# un singur job odată
_RUN_LOCK = threading.Lock()
_CHAT_LOCK = threading.Lock()

# outputs/ și backup/ se creează ÎNAINTE de montare (StaticFiles cere folderul)
(ROOT / "outputs").mkdir(exist_ok=True)
(ROOT / "backup").mkdir(exist_ok=True)


def _recover_interrupted():
    for path in pipeline.OUTPUTS.glob("*/job.json"):
        if path.is_symlink() or path.parent.is_symlink() or not JOB_ID_RE.fullmatch(path.parent.name):
            continue
        job_id = path.parent.name
        try:
            job = pipeline.read_job(job_id)
            if job["status"]["step"] not in ("done", "error"):
                pipeline.fail(job_id, "Generarea a fost întreruptă de oprirea serverului. Pornește o generare nouă.")
            elif (job.get("revision") or {}).get("status") == "pending":
                message = "Regenerarea a fost întreruptă. Rezultatul anterior este disponibil."
                job["revision"] = {"status": "error", "message": message}
                pipeline.write_job(job_id, job)
                history.record(job_id, "revision_error", message)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    for path in ROOT.glob("tmp_*.ass"):
        if re.fullmatch(r"tmp_\d+_(?:karaoke|pov|beatcut)_[a-zA-Z0-9_]+\.ass", path.name) and not path.is_symlink():
            try:
                path.unlink(missing_ok=True)
            except OSError:
                continue


@asynccontextmanager
async def lifespan(app):
    _recover_interrupted()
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


def _record_request_error(request, message, status):
    match = re.match(r"^/(?:jobs|history)/([^/]+)/(hooks|sections|clips|zip|suggestions)(?:/|$)",
                     request.url.path)
    if match and JOB_ID_RE.fullmatch(match[1]):
        history.record(match[1], "request_error", message, action=match[2], http_status=status)
    elif request.method == "POST" and request.url.path == "/jobs" and status == 422:
        history.record("attempt-" + uuid4().hex, "upload_error", message)


@app.exception_handler(HTTPException)
async def history_http_error(request: Request, error: HTTPException):
    _record_request_error(request, error.detail, error.status_code)
    return await http_exception_handler(request, error)


@app.exception_handler(RequestValidationError)
async def history_invalid_request(request: Request, error: RequestValidationError):
    _record_request_error(request, "Datele solicitării sunt invalide.", 422)
    return await request_validation_exception_handler(request, error)


def _worker(job_id):
    try:
        job = pipeline.read_job(job_id)
        if os.getenv("HOOKLAB_FAKE") != "1":
            try:
                _check_duration(job)
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                message = str(error) if isinstance(error, ValueError) else "Durata fișierului nu a putut fi verificată."
                pipeline._log(job_id, traceback.format_exc())
                pipeline.fail(job_id, message)
                return
        if job.get("source_video"):
            pipeline._Job(job_id).update(text="Se extrage sunetul din video…")
            history.record(job_id, "step", "Se extrage sunetul din video.", step="media")
            try:
                _extract_video_audio(job)
            except (OSError, ValueError, subprocess.SubprocessError):
                pipeline._log(job_id, traceback.format_exc())
                pipeline.fail(job_id, "Video-ul nu a putut fi citit. Încarcă un MP4 cu imagine și pistă audio.")
                return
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


def _check_duration(job):
    source = ROOT / (job.get("source_video") or job["song"])
    kind = "mov" if job.get("source_video") else "mp3"
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-f", kind, "-protocol_whitelist", "file",
         "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(source)],
        capture_output=True, check=True, timeout=30, text=True,
    )
    try:
        duration = float(probe.stdout.strip())
    except ValueError as error:
        raise ValueError("Durata fișierului nu a putut fi citită.") from error
    if not 0 < duration <= MAX_DURATION:
        raise ValueError(f"Piesa depășește durata maximă de {MAX_DURATION // 60} minute sau are durată invalidă.")


def _extract_video_audio(job):
    source = str(ROOT / job["source_video"])
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-f", "mov", "-protocol_whitelist", "file",
         "-show_entries", "stream=codec_type:stream_disposition=attached_pic", "-of", "json", source],
        capture_output=True, check=True, timeout=30,
    )
    streams = json.loads(result.stdout)["streams"]
    if not any(s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic") for s in streams):
        raise ValueError("MP4 fără pistă video.")
    if not any(s["codec_type"] == "audio" for s in streams):
        raise ValueError("MP4 fără pistă audio.")
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "mov", "-protocol_whitelist", "file",
         "-i", source, "-map", "0:a:0", "-vn", "-c:a", "libmp3lame", "-q:a", "2",
         str(ROOT / job["song"])],
        capture_output=True, check=True, timeout=120,
    )


def _save(upload, dest, limit):
    """Copiază fișierul până la limită și întoarce numărul de octeți citiți."""
    size = 0
    with open(dest, "wb") as out:
        while True:
            chunk = upload.file.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > limit:
                return size
            out.write(chunk)
    return size


def _has_file(upload):
    return upload is not None and bool(upload.filename)


@app.get("/capabilities")
def capabilities():
    return {
        "stock_configured": bool(os.getenv("PEXELS_API_KEY", "").strip()),
        "library_count": len(pipeline._library_files(ROOT / "assets/backgrounds", recursive=True)),
    }


@app.post("/jobs")
def create_job(
    mp3: Optional[UploadFile] = File(None),
    lyrics_txt: Optional[UploadFile] = File(None),
    artist: str = Form(""),
    title: str = Form(""),
    language: str = Form("auto"),
    vibe: str = Form("auto"),
    font: str = Form("montserrat"),
    source_mode: str = Form("library"),
):
    filename = history.safe_text(Path((mp3.filename or "").replace("\\", "/")).name, 180) if mp3 else ""
    requested = {"file": filename, "language": history.safe_text(language, 16),
                 "vibe": history.safe_text(vibe, 24), "font": history.safe_text(font, 24),
                 "source": history.safe_text(source_mode, 24)}
    attempt = "attempt-" + uuid4().hex
    if not _RUN_LOCK.acquire(blocking=False):
        history.record(attempt, "upload_error", "Se lucrează deja la o piesă.", **requested)
        raise HTTPException(409, "Se lucrează deja la o piesă. Așteaptă să se termine.")
    started = False
    out_dir = None
    try:
        if not _has_file(mp3):
            raise HTTPException(400, "Alege un fișier MP3 sau MP4.")
        extension = Path(mp3.filename).suffix.lower()
        if extension not in (".mp3", ".mp4"):
            raise HTTPException(400, "Fișierul trebuie să fie MP3 sau MP4.")
        video = extension == ".mp4"
        sources = pipeline.SOURCE_MODES.get(source_mode)
        if not sources or (not video and "original" in sources):
            raise HTTPException(400, "Sursa video aleasă nu este disponibilă pentru acest fișier.")
        has_lyrics = _has_file(lyrics_txt)
        if has_lyrics and not lyrics_txt.filename.lower().endswith(".txt"):
            raise HTTPException(400, "Fișierul cu versuri trebuie să fie .txt.")
        language, vibe, font = language.strip().lower(), vibe.strip().lower(), font.strip().lower()
        if language not in LANGUAGES:
            raise HTTPException(400, "Limba trebuie să fie ro, en, es sau auto.")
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

        limit = MAX_VIDEO_BYTES if video else MAX_BYTES
        size = _save(mp3, out_dir / ("source.mp4" if video else "song.mp3"), limit)
        if size > limit:
            raise HTTPException(400, f"Fișierul e prea mare (maximum {limit // MIB} MB).")
        if size == 0:
            raise HTTPException(400, "Fișierul încărcat e gol.")
        if has_lyrics:
            size = _save(lyrics_txt, out_dir / "lyrics.txt", MAX_BYTES)
            if size > MAX_BYTES:
                raise HTTPException(400, "Fișierul cu versuri e prea mare (maximum 50 MB).")

        data = pipeline.new_job(
            job_id,
            song="outputs/%s/song.mp3" % job_id,
            lyrics_txt=("outputs/%s/lyrics.txt" % job_id) if has_lyrics else None,
            artist=artist.strip(), title=title.strip(),
            language=language, vibe=vibe, font=font,
        )
        data["source_mode"] = source_mode
        data["input_filename"] = filename
        data["created_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        if video:
            data["source_video"] = f"outputs/{job_id}/source.mp4"
        pipeline.write_job(job_id, data)
        history.record(job_id, "upload", "Fișierul a fost primit.", **requested)

        threading.Thread(target=_worker, args=(job_id,), daemon=True).start()
        started = True
        return {"job_id": job_id}
    except Exception as error:
        message = error.detail if isinstance(error, HTTPException) else "Încărcarea nu a putut fi salvată."
        history.record(attempt, "upload_error", message, **requested)
        if out_dir is not None and not started:
            shutil.rmtree(out_dir, ignore_errors=True)
        raise
    finally:
        if not started:
            _RUN_LOCK.release()


@app.get("/jobs/{job_id}")
def get_job(job_id: str, compact: bool = False):
    if not JOB_ID_RE.fullmatch(job_id):
        raise HTTPException(404, "Jobul nu există.")
    try:
        data = pipeline.read_job(job_id)
    except FileNotFoundError:
        raise HTTPException(404, "Jobul nu există.")
    except (PermissionError, ValueError):
        raise HTTPException(503, "Jobul se actualizează, încearcă din nou.")
    if data.get("revision", {}).get("status") == "pending" and not _RUN_LOCK.locked():
        data["revision"] = {"status": "error", "message": "Regenerarea a fost întreruptă. Încearcă din nou."}
    if compact:
        data.pop("beats", None)
        data.pop("downbeats", None)
    return JSONResponse(data, headers={"Cache-Control": "no-store"})


class TimedWord(BaseModel):
    word: str = Field(min_length=1, max_length=120)
    start: FiniteFloat
    end: FiniteFloat


class HookEdit(BaseModel):
    start: FiniteFloat
    end: FiniteFloat
    words: list[TimedWord] = Field(max_length=250)


class SectionEdit(BaseModel):
    label: str = Field(min_length=1, max_length=80)
    words: Optional[list[TimedWord]] = Field(default=None, max_length=1500)


class ClipSelection(BaseModel):
    keep: bool


class ChatQuestion(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


class SuggestionDecision(BaseModel):
    approve: bool


class ClientInputError(BaseModel):
    code: str
    filename: str = Field(default="", max_length=180)


def _remove_replaced_exports(job_id, original, edited):
    folder = pipeline.job_dir(job_id).resolve()
    active = {clip.get(field) for clip in edited["clips"] for field in ("file", "credits")}
    for clip in original["clips"]:
        for field in ("file", "credits"):
            value = clip.get(field)
            if not isinstance(value, str) or not value or value in active:
                continue
            path = ROOT / value
            try:
                if (re.fullmatch(r"(?:clip|manual)_[a-zA-Z0-9_]+\.(?:mp4|txt)", path.name)
                        and not path.is_symlink() and path.resolve().parent == folder):
                    path.unlink(missing_ok=True)
            except OSError:
                pipeline._log(job_id, "Nu s-a putut șterge un export înlocuit.")


def _regenerate(job_id, original, edited, targets, render_clip):
    generated = []
    try:
        rows = pipeline._load_credits()
        stock_cache = {}
        for clip in targets:
            pipeline._attach_stock(edited, clip, stock_cache)
            clip.pop("source_error", None)
            path = f'outputs/{job_id}/{clip["id"]}_{uuid4().hex}.mp4'
            generated.append(path)
            render_clip(edited, clip["hook_index"], clip["template"], path,
                        clip["backgrounds"], clip.get("pov_text"))
            credits = Path(path).with_suffix(".txt").as_posix()
            generated.append(credits)
            (ROOT / credits).write_text(pipeline._credits_text(edited, clip, rows), encoding="utf-8")
            clip.update(file=path, status="ok", error=None, credits=credits)
        replacements = {clip["id"]: clip for clip in targets}
        edited["clips"] = [replacements.pop(clip["id"], clip) for clip in edited["clips"]]
        edited["clips"].extend(replacements.values())
        edited["revision"] = {"status": "ok", "message": "Modificările au fost salvate."}
        pipeline.write_job(job_id, edited)
        _remove_replaced_exports(job_id, original, edited)
        history.record(job_id, "revision_ok", "Regenerarea a reușit.", clips=len(targets))
    except Exception as error:
        for path in generated:
            try:
                (ROOT / path).unlink(missing_ok=True)
            except OSError:
                pipeline._log(job_id, "Nu s-a putut șterge un fișier intermediar al regenerării.")
        pipeline._log(job_id, traceback.format_exc())
        original["revision"] = {
            "status": "error",
            "message": (str(error) if isinstance(error, ValueError) else
                        "Regenerarea a eșuat. Rezultatul anterior este disponibil. Vezi error.log."),
        }
        pipeline.write_job(job_id, original)
        history.record(job_id, "revision_error", original["revision"]["message"])
    finally:
        _RUN_LOCK.release()


def _validated_words(payload, start, end, precision):
    words = [{"word": w.word.strip(), "start": round(w.start, precision), "end": round(w.end, precision)}
             for w in payload]
    if any(not w["word"] or not start <= w["start"] < w["end"] <= end for w in words):
        raise HTTPException(400, "Fiecare cuvânt trebuie să aibă timpi valizi în intervalul ales.")
    return sorted(words, key=lambda w: w["start"])


def _edit_section(job, section_id, edit, templates):
    section = next((s for s in job.get("lyrics_sections", []) if s["id"] == section_id), None)
    if section is None:
        raise HTTPException(404, "Secțiunea nu există.")
    label = edit.label.strip()
    if not label:
        raise HTTPException(400, "Introdu numele secțiunii.")
    start, end = section["start"], section["end"]
    words = _validated_words(edit.words, start, end, 3) if edit.words is not None else section["words"]
    changed_words = words != section["words"]
    if "automatic" not in section and (label != section["label"] or changed_words):
        section["automatic"] = {key: section[key] for key in ("label", "words", "review", "estimated")}
    if label != section["label"]:
        section["estimated"] = False
    section["label"] = label
    automatic = section.get("automatic")
    restoring = automatic and label == automatic["label"] and words == automatic["words"]
    if restoring:
        section["estimated"] = automatic["estimated"]
    if not changed_words:
        return []
    section["words"] = words
    section["review"] = (automatic["review"] if restoring
                         else unresolved_review(section.get("review", []), words))

    targets = []
    for index, hook in enumerate(job["hooks"]):
        left, right = hook["start"], hook["end"]
        if end <= left or start >= right:
            continue
        existing = hook.get("words", [])
        replacement = [w for w in existing if w["end"] <= start or w["start"] >= end]
        replacement.extend(w for w in words if left <= w["start"] and w["end"] <= right)
        replacement.sort(key=lambda word: word["start"])
        if replacement == existing:
            continue
        if "automatic" not in hook:
            hook["automatic"] = {key: hook.get(key) for key in ("start", "end", "words")}
        old_review = hook.get("lyrics_review", [])
        review = (clip_review(old_review, left, min(right, start))
                  + clip_review(section["review"], left, right)
                  + clip_review(old_review, max(left, end), right))
        hook.update(words=replacement, has_vocals=bool(replacement), lyrics_review=review,
                    lyrics_status="needs_review" if review else "manual")
        for clip in job["clips"]:
            if clip["hook_index"] != index or clip["status"] != "ok":
                continue
            style = clip["template"]
            if clip.get("requested_template", style) == "karaoke":
                updated_style = "karaoke" if replacement else "pov"
                if updated_style in templates:
                    clip["template"] = updated_style
            if clip["template"] != style or style in ("karaoke", "beatcut"):
                targets.append(clip)
    return targets


def _queue_revision(job_id, hook_index=None, edit=None, clip_id=None, section_id=None, section_edit=None,
                    use_library=False):
    if not JOB_ID_RE.fullmatch(job_id):
        raise HTTPException(404, "Jobul nu există.")
    if not _RUN_LOCK.acquire(blocking=False):
        raise HTTPException(409, "Există o procesare în curs. Încearcă din nou după ce se termină.")
    started = False
    try:
        try:
            original = pipeline.read_job(job_id)
        except FileNotFoundError:
            raise HTTPException(404, "Jobul nu există.")
        if original["status"]["step"] != "done":
            raise HTTPException(409, "Așteaptă finalizarea procesării piesei.")
        from app import render

        edited = deepcopy(original)
        if section_edit is not None:
            targets = _edit_section(edited, section_id, section_edit, render.TEMPLATES)
        elif edit is None:
            targets = [clip for clip in edited["clips"] if clip["id"] == clip_id]
            if not targets:
                raise HTTPException(404, "Clipul nu există.")
            if use_library:
                clip = targets[0]
                if clip.get("source") != "stock":
                    raise HTTPException(409, "Clipul nu mai folosește o sursă stock.")
                clip.update(source="library", backgrounds=[])
                clip.pop("stock_material", None)
                clip.pop("source_error", None)
        else:
            if not 0 <= hook_index < len(edited["hooks"]):
                raise HTTPException(404, "Momentul selectat nu există.")
            start, end = round(edit.start, 2), round(edit.end, 2)
            length = round(end - start, 2)
            if not (0 <= start < end <= edited["duration"] and 8 <= length <= 20):
                raise HTTPException(400, "Alege un interval de 8–20 s în interiorul piesei.")
            words = _validated_words(edit.words, start, end, 2)
            hook = edited["hooks"][hook_index]
            if "automatic" not in hook:
                hook["automatic"] = {key: hook.get(key) for key in ("start", "end", "words")}
            previous_words = hook.get("words", [])
            previous_review = hook.get("lyrics_review", [])
            review = unresolved_review(clip_review(previous_review, start, end), words)
            # Update the full-song transcript only for words that changed, not for trim-only edits.
            old_by_start = {round(w["start"], 2): w for w in previous_words
                            if start <= round(w["start"], 2) < round(w["end"], 2) <= end}
            new_by_start = {w["start"]: w for w in words}
            changed = {time for time, word in new_by_start.items()
                       if time not in old_by_start or word["word"] != old_by_start[time]["word"]
                       or abs(word["end"] - old_by_start[time]["end"]) > .006}
            transcript_by_start = {round(w["start"], 2): w for section in edited.get("lyrics_sections", [])
                                   for w in section["words"]}
            changed = {time for time in changed if time not in transcript_by_start
                       or new_by_start[time]["word"] != transcript_by_start[time]["word"]
                       or abs(new_by_start[time]["end"] - transcript_by_start[time]["end"]) > .006}
            removed = old_by_start.keys() - new_by_start.keys()
            affected = changed | removed
            for section in edited.get("lyrics_sections", []):
                left, right = section["start"], section["end"]
                additions = [w for w in words if w["start"] in changed and left <= w["start"] < w["end"] <= right]
                current = section["words"]
                kept = [w for w in current if round(w["start"], 2) not in affected]
                if additions or kept != current:
                    if "automatic" not in section:
                        section["automatic"] = {key: section[key] for key in ("label", "words", "review", "estimated")}
                    section["words"] = sorted(kept + additions, key=lambda w: w["start"])
                    section["review"] = unresolved_review(section["review"], section["words"])
            interval_changed = (
                abs(start - round(float(hook["start"]), 2)) > 0.005
                or abs(end - round(float(hook["end"]), 2)) > 0.005
            )
            hook.update(start=start, end=end, duration=length, words=words, has_vocals=bool(words),
                        lyrics_status="needs_review" if review else "manual", lyrics_review=review)
            hook_clips = [clip for clip in edited["clips"] if clip["hook_index"] == hook_index]
            upgraded = set()
            for clip in hook_clips:
                if words and clip.get("requested_template") == "karaoke" and clip["template"] != "karaoke":
                    if "karaoke" in render.TEMPLATES:
                        clip["template"] = "karaoke"
                        upgraded.add(clip["id"])
            if interval_changed:
                targets = hook_clips
            else:
                # Modificare doar pe versuri/timpi: regenerăm doar clipurile care afișează versuri (sau tocmai promovate la karaoke).
                targets = [
                    clip for clip in hook_clips
                    if clip["template"] in ("karaoke", "beatcut") or clip["id"] in upgraded
                ]
            if any(c.get("source") != "stock" for c in targets):
                targets = [c for c in targets if not (
                    c.get("source") == "stock" and c.get("status") == "error" and not c.get("backgrounds")
                )]
            if not words and any(c["template"] == "karaoke" for c in targets):
                raise HTTPException(400, "Adaugă cuvinte cu timpi pentru clipul karaoke existent.")
            if not hook_clips and words:
                targets = pipeline._plan_clips(
                    job_id, [hook], render.TEMPLATES, edited["captions"], edited["pov_texts"],
                    edited["vibe"], edited.get("source_video"), edited.get("source_mode", "library"),
                )
                for clip in targets:
                    clip["id"] = f'manual_{hook_index}_{clip["source"]}_{clip["template"]}'
        if (edit is not None or section_edit is not None) and edited.get("lyrics_reference"):
            from app.lyrics import align_reference

            reference = [row["text"] for row in edited["lyrics_reference"]]
            words = sorted((word for section in edited.get("lyrics_sections", []) for word in section["words"]),
                           key=lambda word: word["start"])
            edited["lyrics_reference"], _ = align_reference(reference, words, edited.get("duration") or 0)
        if not targets:
            if edit is None and section_edit is None:
                raise HTTPException(404, "Clipul nu există.")
            edited["revision"] = {"status": "ok", "message": "Modificările au fost salvate."}
            pipeline.write_job(job_id, edited)
            history.record(job_id, "edit", "Modificările au fost salvate.", section=section_id, hook=hook_index)
            return edited["revision"]
        for clip in targets:
            if clip.get("source") == "stock":
                continue
            if not clip.get("backgrounds"):
                clip["backgrounds"] = pipeline._pool(edited["vibe"])[:1]
            if not clip["backgrounds"]:
                raise HTTPException(409, "Lipsește un fundal MP4 în assets/backgrounds.")
        original["revision"] = {"status": "pending", "message": "Se regenerează clipurile selectate…"}
        pipeline.write_job(job_id, original)
        history.record(job_id, "revision", "Se regenerează clipurile selectate.", clip=clip_id,
                       section=section_id, hook=hook_index, clips=len(targets))
        threading.Thread(target=_regenerate,
                         args=(job_id, original, edited, targets, render.render_clip), daemon=True).start()
        started = True
        return original["revision"]
    finally:
        if not started:
            _RUN_LOCK.release()


@app.patch("/jobs/{job_id}/hooks/{hook_index}")
def edit_hook(job_id: str, hook_index: int, edit: HookEdit):
    return _queue_revision(job_id, hook_index=hook_index, edit=edit)


@app.patch("/jobs/{job_id}/sections/{section_id}")
def edit_song_section(job_id: str, section_id: str, edit: SectionEdit):
    return _queue_revision(job_id, section_id=section_id, section_edit=edit)


@app.post("/jobs/{job_id}/clips/{clip_id}/retry")
def retry_clip(job_id: str, clip_id: str):
    return _queue_revision(job_id, clip_id=clip_id)


@app.patch("/jobs/{job_id}/clips/{clip_id}/selection")
def select_clip(job_id: str, clip_id: str, selection: ClipSelection):
    if not JOB_ID_RE.fullmatch(job_id):
        raise HTTPException(404, "Jobul nu există.")
    if not _RUN_LOCK.acquire(blocking=False):
        raise HTTPException(409, "Există o procesare în curs. Încearcă din nou după ce se termină.")
    try:
        try:
            data = pipeline.read_job(job_id)
        except FileNotFoundError:
            raise HTTPException(404, "Jobul nu există.")
        clip = next((clip for clip in data["clips"] if clip["id"] == clip_id), None)
        if clip is None or clip["status"] != "ok":
            raise HTTPException(404, "Clipul nu este disponibil pentru selecție.")
        clip["keep"] = selection.keep
        pipeline.write_job(job_id, data)
        history.record(job_id, "selection", "Selecția ZIP a fost actualizată.", clip=clip_id, keep=selection.keep)
        return {"keep": selection.keep}
    finally:
        _RUN_LOCK.release()


def _history_job(job_id):
    if not JOB_ID_RE.fullmatch(job_id):
        raise HTTPException(404, "Jobul nu există.")
    try:
        return pipeline.read_job(job_id)
    except FileNotFoundError:
        raise HTTPException(404, "Jobul nu există.")
    except (OSError, ValueError):
        raise HTTPException(503, "Jobul se actualizează. Încearcă din nou.")


def _job_summary(job):
    ident = job["job_id"]
    try:
        created = datetime.strptime(ident[:15], "%Y%m%d_%H%M%S").astimezone(timezone.utc).isoformat()
    except ValueError:
        created = ""
    clips = job.get("clips", [])
    state = job.get("status", {})
    revision = job.get("revision") or {}
    if revision.get("status") == "pending" and not _RUN_LOCK.locked():
        revision = {"status": "error", "message": "Regenerarea a fost întreruptă. Încearcă din nou."}
    elapsed = None
    if job.get("finished_at") and job.get("created_at"):
        elapsed = max(0, int((datetime.fromisoformat(job["finished_at"]) -
                              datetime.fromisoformat(job["created_at"])).total_seconds()))
    return {
        "id": ident, "at": job.get("created_at") or created, "kind": "job",
        "file": history.safe_text(job.get("input_filename") or job.get("title") or ident, 180),
        "artist": history.safe_text(job.get("artist"), 180), "title": history.safe_text(job.get("title"), 180),
        "status": state.get("step"), "text": history.safe_text(state.get("text")),
        "language": job.get("language"), "vibe": job.get("vibe"), "requested_vibe": job.get("requested_vibe"),
        "font": job.get("font"), "source": job.get("source_mode", "library"),
        "captions_source": job.get("captions_source"), "duration": job.get("duration"), "elapsed": elapsed,
        "revision": {"status": revision.get("status"), "message": history.safe_text(revision.get("message"))},
        "ok": sum(clip["status"] == "ok" and bool(clip.get("file")) for clip in clips),
        "errors": sum(clip["status"] == "error" for clip in clips),
        "simulated": state.get("simulated", []),
    }


def _safe_clip_summary(clip):
    return {key: history.safe_text(clip.get(key)) for key in ("id", "status", "template", "source", "error")}


@lru_cache(maxsize=1024)
def _history_summary_at(path, mtime_ns, size):
    return _job_summary(pipeline.read_job(path.parent.name))


@app.get("/history")
def list_history(offset: int = 0):
    if not 0 <= offset <= 5000:
        raise HTTPException(400, "Pagina de istoric nu este validă.")
    count = offset + 26
    rows = []
    for path in pipeline.OUTPUTS.glob("*/job.json"):
        if path.parent.is_symlink() or path.is_symlink():
            continue
        try:
            info = path.stat()
            rows.append(_history_summary_at(path, info.st_mtime_ns, info.st_size))
        except (OSError, ValueError, KeyError):
            continue
    for event in history.rejected_uploads(count):
        rows.append({"id": event["job"], "at": event["at"], "kind": "rejected",
                     "text": event["message"], **event["details"]})
    rows.sort(key=lambda row: (row["at"], row["id"]), reverse=True)
    return {"items": rows[offset:offset + 25], "more": len(rows) > offset + 25}


_INPUT_ERRORS = {
    "no_file": "Alege un fișier MP3 sau MP4.",
    "empty_file": "Fișierul încărcat e gol.",
    "wrong_type": "Fișierul trebuie să fie MP3 sau MP4.",
    "too_large": "Fișierul e prea mare (maximum 50 MB pentru MP3).",
    "video_too_large": "Fișierul e prea mare (maximum 500 MB pentru MP4).",
}


@app.post("/history/input-error")
def record_input_error(error: ClientInputError):
    if error.code not in _INPUT_ERRORS:
        raise HTTPException(400, "Validarea nu este cunoscută.")
    history.record("attempt-" + uuid4().hex, "upload_error", _INPUT_ERRORS[error.code],
                   file=history.safe_text(Path(error.filename.replace("\\", "/")).name, 180))
    return {"recorded": True}


@app.get("/history/{job_id}")
def job_history(job_id: str):
    if re.fullmatch(r"attempt-[0-9a-f]{32}", job_id):
        events = history.events(job_id)
        if not events:
            raise HTTPException(404, "Încercarea nu există.")
        return {"job": {"id": job_id, "kind": "rejected", **events[0]["details"]},
                "events": events, "clips": [], "suggestions": []}
    job = _history_job(job_id)
    clips = [_safe_clip_summary(c) for c in job.get("clips", [])]
    return {"job": _job_summary(job), "events": history.events(job_id), "clips": clips,
            "suggestions": history.suggestions(job_id)}


@app.post("/history/{job_id}/chat")
def chat_about_job(job_id: str, question: ChatQuestion):
    job = _history_job(job_id)
    message = history.safe_text(question.message.strip(), 2000)
    if not message:
        raise HTTPException(400, "Scrie un mesaj.")
    if not _CHAT_LOCK.acquire(blocking=False):
        raise HTTPException(409, "Claude procesează deja un mesaj. Încearcă din nou.")
    try:
        conversation = [e for e in history.events(job_id, 50)
                        if e["kind"] in ("chat_question", "chat_answer")][-8:]
        history.record(job_id, "chat_question", message)
        clips = [_safe_clip_summary(c) for c in job.get("clips", [])]
        try:
            answer, proposal = history_assist.ask(_job_summary(job), clips, conversation, message)
        except ValueError as error:
            explanation = history.safe_text(error)
            history.record(job_id, "chat_error", explanation)
            raise HTTPException(503, explanation)
        except Exception:
            explanation = "Claude nu a răspuns. Verifică cheia, conexiunea sau limitele contului."
            history.record(job_id, "chat_error", explanation)
            raise HTTPException(502, explanation)
        history.record(job_id, "chat_answer", answer)
        if isinstance(proposal, dict) and isinstance(proposal.get("type"), str):
            action = proposal["type"]
            clip = next((c for c in clips if c["id"] == proposal.get("clip")), None)
            if action in history.ACTIONS and clip and (action != "use_library" or clip["source"] == "stock"):
                history.propose(job_id, action, clip["id"], proposal.get("reason", "Sugestie din chat."))
        return {"answer": answer}
    finally:
        _CHAT_LOCK.release()


@app.patch("/history/{job_id}/suggestions/{suggestion_id}")
def decide_suggestion(job_id: str, suggestion_id: str, decision: SuggestionDecision):
    job = _history_job(job_id)
    suggestion = history.claim(job_id, suggestion_id, "applying" if decision.approve else "declined")
    if suggestion is None:
        raise HTTPException(409, "Sugestia a fost deja tratată sau nu există.")
    if not decision.approve:
        history.record(job_id, "declined", "Sugestie respinsă.", clip=suggestion["clip"], action=suggestion["action"])
        return {"status": "declined"}
    automatic = suggestion_id == f'{suggestion["action"]}-{suggestion["clip"]}'
    if automatic and not any(c["id"] == suggestion["clip"] and c["status"] == "error"
                             for c in job.get("clips", [])):
        history.set_status(job_id, suggestion_id, "resolved")
        raise HTTPException(409, "Clipul nu mai are eroarea pentru care a fost sugerată remedierea.")
    try:
        revision = _queue_revision(job_id, clip_id=suggestion["clip"],
                                   use_library=suggestion["action"] == "use_library")
    except Exception:
        history.set_status(job_id, suggestion_id, "pending")
        raise
    history.set_status(job_id, suggestion_id, "approved")
    history.record(job_id, "approved", "Remediere aprobată.", clip=suggestion["clip"], action=suggestion["action"])
    return {"status": "approved", "revision": revision}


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
        if c.get("keep") is False:
            continue
        video = _safe_file(c.get("file")) if c.get("status") == "ok" else None
        if video is None:
            continue
        idx = c.get("hook_index", 0)
        label = _ascii(hooks[idx].get("label"), camel=True) if idx < len(hooks) else ""
        base = "%s_%s_%s" % (artist, label or "Hook%d" % (idx + 1), c.get("template", "clip"))
        if len(pipeline.SOURCE_MODES.get(data.get("source_mode"), ())) > 1:
            base += "_" + c.get("source", "library")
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
    if not JOB_ID_RE.fullmatch(job_id):
        raise HTTPException(404, "Jobul nu există.")
    try:
        data = pipeline.read_job(job_id)
    except FileNotFoundError:
        raise HTTPException(404, "Jobul nu există.")
    except (PermissionError, ValueError):
        raise HTTPException(503, "Jobul se actualizează, încearcă din nou.")
    response = _zip_response(data, pipeline.job_dir(job_id), "HookLab_%s.zip" % job_id)
    history.record(job_id, "download", "Arhiva ZIP a fost solicitată.")
    return response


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


WEB_BUILD = ROOT / "web-app" / "dist"


@app.get("/")
@app.get("/web-app/")
def index():
    page = WEB_BUILD / "index.html"
    if not page.is_file():
        raise HTTPException(503, "Buildul HookLab lipsește. Rulează pnpm --dir web-app build.")
    return FileResponse(page, media_type="text/html", headers={"Cache-Control": "no-cache"})


if (WEB_BUILD / "assets").is_dir():
    app.mount("/web-app/assets", StaticFiles(directory=WEB_BUILD / "assets"), name="web-app-assets")


# fișiere statice (StaticFiles/FileResponse răspund cu 206 la cereri Range)
class ExportFiles(StaticFiles):
    async def get_response(self, path, scope):
        file = Path(path)
        if file.suffix.lower() not in (".mp3", ".mp4") and not (
            file.name == "texte.txt" or re.fullmatch(r"(?:clip|manual)_[a-zA-Z0-9_]+\.txt", file.name)
        ):
            raise HTTPException(404, "Fișierul nu este disponibil.")
        return await super().get_response(path, scope)


app.mount("/outputs", ExportFiles(directory=ROOT / "outputs"), name="outputs")
app.mount("/backup", ExportFiles(directory=ROOT / "backup"), name="backup")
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
