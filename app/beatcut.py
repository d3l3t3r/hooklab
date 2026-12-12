"""Șablonul beatcut: fundalul se schimbă la fiecare al doilea beat, cu primul rând de vers sus."""

import glob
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


# ---------- variante locale minime (folosite doar dacă app.render nu are funcțiile) ----------

_LOCAL_EXPORT_ARGS = [
    "-profile:v", "high", "-pix_fmt", "yuv420p", "-r", "30",
    "-b:v", "8M", "-maxrate", "10M", "-bufsize", "16M",
    "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-movflags", "+faststart",
]


def _local_pick_encoder():
    try:
        out = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"],
                             capture_output=True, text=True, cwd=ROOT).stdout
    except OSError:
        return "libx264"
    for name in ("h264_nvenc", "h264_videotoolbox"):
        if name in out:
            return name
    return "libx264"


def _local_audio_filter(duration):
    fade_out = max(0.0, duration - 0.5)
    return (f"afade=t=in:st=0:d=0.3,afade=t=out:st={fade_out:.3f}:d=0.5,"
            "loudnorm=I=-14:TP=-1.5:LRA=11")


def _local_check_clip(path):
    """Ridică ValueError dacă clipul nu respectă regulile din README 7.3."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "stream=codec_type,width,height,pix_fmt:format=duration",
         "-of", "json", path],
        capture_output=True, text=True, cwd=ROOT).stdout
    info = json.loads(out or "{}")
    streams = info.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if not video:
        raise ValueError("clipul nu are video")
    if (video.get("width"), video.get("height")) != (1080, 1920):
        raise ValueError(f"rezoluție greșită: {video.get('width')}x{video.get('height')}")
    if video.get("pix_fmt") != "yuv420p":
        raise ValueError(f"pix_fmt greșit: {video.get('pix_fmt')}")
    if not any(s.get("codec_type") == "audio" for s in streams):
        raise ValueError("clipul nu are audio")
    dur = float(info.get("format", {}).get("duration", 0))
    if not 8 <= dur <= 20:
        raise ValueError(f"durată în afara 8–20 s: {dur:.1f}")


def _ass_header(fontname, size, bold):
    # Local: semnătura ass_header din app.render nu e cunoscută, iar stilul beatcut e simplu.
    return (
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,{fontname},{size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,"
        f"{bold},0,0,0,100,100,0,0,1,5,0,5,60,162,0,1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )


def _common():
    """Funcțiile comune din app.render; ce lipsește se înlocuiește cu variantele locale."""
    try:
        from app import render
    except ImportError:
        render = None
    pick_encoder = getattr(render, "pick_encoder", _local_pick_encoder)
    export_args = getattr(render, "EXPORT_ARGS", _LOCAL_EXPORT_ARGS)
    audio_filter = getattr(render, "audio_filter", _local_audio_filter)
    check_clip = getattr(render, "check_clip", _local_check_clip)
    return pick_encoder, export_args, audio_filter, check_clip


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
    """Primul rând de vers: maximum 5 cuvinte, rupt la o pauză mai mare de 0,6 s."""
    line = []
    for w in words or []:
        if line and (len(line) >= MAX_WORDS or w["start"] - line[-1]["end"] > PAUSE):
            break
        line.append(w)
    return " ".join(w["word"].strip() for w in line).strip()


def _ass_escape(text):
    return text.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")


def _ass_time(t):
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def _duration(path, cache):
    if path not in cache:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", path],
            capture_output=True, text=True, cwd=ROOT).stdout.strip()
        try:
            cache[path] = float(out)
        except ValueError:
            cache[path] = 0.0
    return cache[path]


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
    pick_encoder, export_args, audio_filter, check_clip = _common()

    hook = job["hooks"][hook_index]
    start, end = float(hook["start"]), float(hook["end"])
    dur = end - start
    bounds = _cut_points(job.get("beats", []), start, end)
    n = len(bounds) - 1

    # intrări: câte una pe segment, fundalurile prin rotație
    durations = {}
    inputs = []
    chains = []
    for i in range(n):
        seg = bounds[i + 1] - bounds[i]
        bg = backgrounds[i % len(backgrounds)]
        bg_dur = _duration(bg if os.path.isabs(bg) else os.path.join(ROOT, bg), durations)
        ss = random.uniform(0, max(0.0, bg_dur - seg - 0.1)) if bg_dur else 0.0
        inputs += ["-stream_loop", "-1", "-ss", f"{ss:.3f}", "-t", f"{seg:.3f}", "-i", _rel(bg)]
        chains.append(
            f"[{i}:v]scale=1080:1920:force_original_aspect_ratio=increase,"
            f"crop=1080:1920,setsar=1,fps=30,setpts=PTS-STARTPTS[v{i}]")
    inputs += ["-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", _rel(job["song"])]

    concat_in = "".join(f"[v{i}]" for i in range(n))
    last = "vc"
    chains.append(f"{concat_in}concat=n={n}:v=1:a=0[vc]")
    chains.append("[vc]eq=brightness=-0.08[vdark]")
    last = "vdark"

    # text
    if text is None and hook.get("has_vocals", True):
        text = _first_line(hook.get("words"))
    ass_path = None
    if text:
        anton = str(job.get("font", "")).lower() == "anton"
        header = _ass_header("Anton" if anton else "Montserrat", 88 if anton else 76,
                             0 if anton else -1)
        ass_path = f"tmp_{hook_index}_beatcut_{uuid.uuid4().hex[:8]}.ass"
        line = (f"Dialogue: 0,{_ass_time(0)},{_ass_time(dur)},Default,,0,0,0,,"
                f"{{\\pos(489,360)}}{_ass_escape(text)}\n")
        with open(os.path.join(ROOT, ass_path), "w", encoding="utf-8") as f:
            f.write(header + line)
        chains.append(f"[{last}]subtitles={ass_path}:fontsdir=assets/fonts[vtxt]")
        last = "vtxt"

    if os.environ.get("HOOKLAB_SAFEZONE") == "1":
        chains.append(f"[{last}]drawbox=x={SAFE['x']}:y={SAFE['y']}:w={SAFE['w']}:h={SAFE['h']}"
                      ":color=red@0.8:t=4[vbox]")
        last = "vbox"

    chains.append(f"[{n}:a]{audio_filter(dur)}[a]")
    filter_complex = ";".join(chains)

    out_abs = out_path if os.path.isabs(out_path) else os.path.join(ROOT, out_path)
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)

    def run(encoder):
        cmd = (["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"] + inputs +
               ["-filter_complex", filter_complex, "-map", f"[{last}]", "-map", "[a]",
                "-c:v", encoder] + list(export_args) + ["-t", f"{dur:.3f}", out_abs])
        return subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT,
                              encoding="utf-8", errors="replace")

    try:
        encoder = pick_encoder()
        res = run(encoder)
        if res.returncode != 0 and encoder != "libx264":
            res = run("libx264")
        if res.returncode != 0:
            raise RuntimeError("ffmpeg a eșuat: " + res.stderr.strip()[-800:])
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
