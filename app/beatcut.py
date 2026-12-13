"""Șablonul beatcut: fundalul se schimbă la fiecare al doilea beat, cu primul rând de vers sus."""

import glob
from functools import lru_cache
import json
import os
import random
import subprocess
import sys
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

MIN_SEGMENT = 0.3
MIN_BEATS = 4
MAX_WORDS = 5
PAUSE = 0.6
SAFE = {"x": 60, "y": 220, "w": 858, "h": 1280}


def _ass_header(fontname, size, bold):
    from app.render import ass_header

    return ass_header(
        f"Style: Default,{fontname},{size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,"
        f"{bold},0,0,0,100,100,0,0,1,5,0,5,60,162,0,1"
    )


# ---------- logica beatcut ----------

def _cut_points(beats, start, end):
    """Tăieturile (secunde relative la start) și durata hook-ului."""
    dur = end - start
    rel = [b - start for b in beats if start <= b < end]
    if len(rel) < MIN_BEATS:
        cuts = [float(s) for s in range(1, int(dur) + 1)]
    else:
        cuts = rel[::2]
    bounds = [0.0] + [c for c in cuts if 0 < c < dur] + [dur]
    # un segment scurt se lipește de cel dinainte (primul, de cel de după)
    i = 1
    while i < len(bounds):
        if bounds[i] - bounds[i - 1] < MIN_SEGMENT and len(bounds) > 2:
            del bounds[1 if i == 1 else i - 1]
            i = max(1, i - 1)
        else:
            i += 1
    return bounds


def _first_line(words):
    """Primul rând de vers: maximum 5 cuvinte, rupt la pauză > 0,6 s, complet lowercase."""
    from app.render import _format_lyric_word

    line = []
    for w in words or []:
        if line and (len(line) >= MAX_WORDS or w["start"] - line[-1]["end"] > PAUSE):
            break
        line.append(w)
    parts = [_format_lyric_word(w["word"]) for w in line]
    return " ".join(part for part in parts if part)


def _ass_time(t):
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


@lru_cache(maxsize=256)
def _duration_at(path, mtime):
    from app.render import _run

    value = _run("ffprobe", "-v", "error", "-show_entries", "format=duration",
                 "-of", "default=nw=1:nk=1", path)
    try:
        return float(value)
    except ValueError:
        return 0.0


def _rel(path):
    """Cale relativă cu „/”, dacă e în proiect."""
    try:
        path = os.path.relpath(path, ROOT)
    except ValueError:
        pass
    return path.replace("\\", "/")


def render_beatcut(job, hook_index, out_path, backgrounds, text=None):
    if not backgrounds:
        raise ValueError("beatcut are nevoie de cel puțin un fundal")
    from app.render import _format_lyric_line, audio_filter, check_clip, encode

    hook = job["hooks"][hook_index]
    start, end = float(hook["start"]), float(hook["end"])
    dur = end - start
    bounds = _cut_points(job.get("beats", []), start, end)
    n = len(bounds) - 1

    # Decode and scale each background once, then trim branches for the cuts.
    by_input = {}
    for i in range(n):
        bg = os.path.abspath(os.path.join(ROOT, backgrounds[i % len(backgrounds)]))
        by_input.setdefault(bg, []).append(i)
    inputs, chains = [], []
    for source, (bg, indices) in enumerate(by_input.items()):
        bg_duration = _duration_at(bg, os.stat(bg).st_mtime_ns)
        inputs += ["-stream_loop", "-1", "-i", _rel(bg)]
        base = (f"[{source}:v]scale=1080:1920:force_original_aspect_ratio=increase,"
                "crop=1080:1920,setsar=1,fps=30,setpts=PTS-STARTPTS")
        branches = "".join(f"[bg{i}]" for i in indices)
        chains.append(base + (f",split={len(indices)}" if len(indices) > 1 else "") + branches)
        for i in indices:
            segment = bounds[i + 1] - bounds[i]
            offset = random.uniform(0, min(4, max(0, bg_duration - segment - .1)))
            chains.append(f"[bg{i}]trim=start={offset:.3f}:duration={segment:.3f},setpts=PTS-STARTPTS[v{i}]")
    inputs += ["-i", _rel(job["song"])]

    concat_in = "".join(f"[v{i}]" for i in range(n))
    last = "vc"
    chains.append(f"{concat_in}concat=n={n}:v=1:a=0[vc]")
    chains.append("[vc]eq=brightness=-0.08[vdark]")
    last = "vdark"

    # text (întotdeauna complet lowercase, fără punctuație marginală)
    if text is None and hook.get("has_vocals", True):
        text = _first_line(hook.get("words"))
    elif text is not None:
        text = _format_lyric_line(text)
    ass_path = None
    if text:
        anton = str(job.get("font", "")).lower() == "anton"
        header = _ass_header("Anton" if anton else "Montserrat", 88 if anton else 76,
                             0 if anton else -1)
        ass_path = f"tmp_{hook_index}_beatcut_{uuid.uuid4().hex[:8]}.ass"
        line = (f"Dialogue: 0,{_ass_time(0)},{_ass_time(dur)},Default,,0,0,0,,"
                f"{{\\pos(489,360)}}{text}\n")
        with open(os.path.join(ROOT, ass_path), "w", encoding="utf-8") as f:
            f.write(header + line)
        chains.append(f"[{last}]subtitles={ass_path}:fontsdir=assets/fonts[vtxt]")
        last = "vtxt"

    if os.environ.get("HOOKLAB_SAFEZONE") == "1":
        chains.append(f"[{last}]drawbox=x={SAFE['x']}:y={SAFE['y']}:w={SAFE['w']}:h={SAFE['h']}"
                      ":color=red@0.8:t=4[vbox]")
        last = "vbox"

    chains.append(f"[{len(by_input)}:a]{audio_filter(dur, start=start)}[a]")
    filter_complex = ";".join(chains)

    out_abs = out_path if os.path.isabs(out_path) else os.path.join(ROOT, out_path)
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)

    command = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-filter_complex_threads", "2",
               *inputs, "-filter_complex", filter_complex, "-map", f"[{last}]", "-map", "[a]",
               "-t", f"{dur:.3f}"]
    try:
        encode(command, out_abs)
    except subprocess.CalledProcessError as error:
        raise RuntimeError("ffmpeg a eșuat: " + error.stderr.strip()[-800:]) from error
    finally:
        if ass_path:
            try:
                os.remove(os.path.join(ROOT, ass_path))
            except OSError:
                pass

    check_clip(out_abs)
    return out_path


if __name__ == "__main__":
    os.chdir(ROOT)
    with open("fake_job.json", encoding="utf-8") as f:
        job = json.load(f)
    songs = sorted(glob.glob("assets/songs/*.mp3"))
    if not songs:
        sys.exit("Nu există niciun .mp3 în assets/songs/")
    job["song"] = songs[0]
    bgs = sorted(glob.glob("assets/backgrounds/**/*.mp4", recursive=True))[:5]
    if not bgs:
        sys.exit("Nu există fundaluri în assets/backgrounds/")
    out = "outputs/test_beatcut.mp4"
    render_beatcut(job, 1, out, bgs, None)
    print("Gata:", out)
