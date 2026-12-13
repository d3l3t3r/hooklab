"""Export vertical Hooklab clips with FFmpeg."""

import argparse
import json
import os
from pathlib import Path
import random
import subprocess
from threading import Lock
from tempfile import NamedTemporaryFile
from textwrap import wrap


ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ["karaoke", "pov"]
EXPORT_ARGS = [
    "-profile:v", "high", "-pix_fmt", "yuv420p", "-r", "30",
    "-b:v", "8M", "-maxrate", "10M", "-bufsize", "16M",
    "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-movflags", "+faststart",
]
KARAOKE_STYLE = (
    "Style: Karaoke,Montserrat,84,&H004DE1FF,&H00FFFFFF,&H00000000,"
    "&H00000000,-1,0,0,0,100,100,0,0,1,6,0,5,0,0,0,1"
)
ANTON_STYLE = KARAOKE_STYLE.replace("Montserrat,84", "Anton,96").replace(",-1,0,0,0,", ",0,0,0,0,")
POV_STYLE = (
    "Style: POV,Montserrat Black,92,&H00FFFFFF,&H00FFFFFF,&H00000000,"
    "&H00000000,0,0,0,0,100,100,0,0,1,5,0,5,0,0,0,1"
)


PROBE_TIMEOUT = 30
RENDER_TIMEOUT = 180
_ENCODER_LOCK = Lock()
_encoder = None

_EDGE_PUNCT = ".,;:!?\"'„”“«»()[]…–— "
_ASS_ESCAPE = str.maketrans({"\\": "＼", "{": "｛", "}": "｝"})


def _run(*args, timeout=None):
    timeout = timeout or (PROBE_TIMEOUT if args[0] == "ffprobe" else RENDER_TIMEOUT)
    try:
        return subprocess.run(args, cwd=ROOT, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", check=True, timeout=timeout).stdout
    except subprocess.TimeoutExpired as error:
        raise ValueError(f"{args[0]} a depășit limita de {timeout} s.") from error


def pick_encoder():
    global _encoder
    with _ENCODER_LOCK:
        if _encoder is None:
            _encoder = "libx264"
            for candidate in ("h264_nvenc", "h264_videotoolbox"):
                try:
                    _run("ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                         "-i", "color=black:s=128x128:r=30", "-frames:v", "1",
                         "-c:v", candidate, "-f", "null", "-", timeout=PROBE_TIMEOUT)
                except (OSError, ValueError, subprocess.CalledProcessError):
                    continue
                _encoder = candidate
                break
        return _encoder


def encode(command, destination):
    global _encoder
    workers = max(1, int(os.getenv("HOOKLAB_WORKERS", "2") or 2))
    threads = max(1, min(4, (os.cpu_count() or 2) // workers))

    def run(encoder):
        presets = {"libx264": ["-preset", "veryfast"], "h264_nvenc": ["-preset", "p4", "-rc", "vbr"]}
        _run(*command, "-c:v", encoder, *presets.get(encoder, ()),
             "-threads:v", str(threads), *EXPORT_ARGS, str(destination))

    encoder = pick_encoder()
    try:
        run(encoder)
    except subprocess.CalledProcessError:
        if encoder == "libx264":
            raise
        with _ENCODER_LOCK:
            _encoder = "libx264"
        run("libx264")


def audio_filter(duration, start=None):
    """Tăiere audio sample-accurate (atrim + asetpts=PTS-STARTPTS) + fade + loudnorm."""
    prefix = (
        f"atrim=start={max(0.0, float(start)):.3f}:duration={float(duration):.3f},asetpts=PTS-STARTPTS,"
        if start is not None else "asetpts=PTS-STARTPTS,"
    )
    return (f"{prefix}afade=t=in:st=0:d=0.3,afade=t=out:st={max(0, duration - 0.5):.3f}:d=0.5,"
            "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=44100")


def check_clip(path, expected_duration=None):
    info = json.loads(_run("ffprobe", "-v", "error", "-show_streams", "-show_format",
                           "-of", "json", str(path)))
    streams = info.get("streams", [])
    video = next((stream for stream in streams if stream["codec_type"] == "video"), {})
    if (video.get("width"), video.get("height"), video.get("pix_fmt")) != (1080, 1920, "yuv420p"):
        raise ValueError("Clipul trebuie să aibă video 1080×1920, yuv420p.")
    if not any(stream["codec_type"] == "audio" for stream in streams):
        raise ValueError("Clipul exportat nu are sunet.")
    duration = float(info.get("format", {}).get("duration", 0))
    if not 8 - 1 / 30 <= duration <= 20 + 1 / 30:
        raise ValueError(f"Durata clipului este {duration:.2f} s. Intervalul acceptat este 8–20 s.")
    if expected_duration is not None and abs(duration - expected_duration) > 0.15:
        raise ValueError("Video-ul original nu acoperă tot intervalul ales.")


def ass_header(styles):
    if not isinstance(styles, str):
        styles = "\n".join(styles)
    return (
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n"
        "WrapStyle: 0\nScaledBorderAndShadow: yes\n\n[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"{styles}\n\n[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )


def _ass_time(centiseconds):
    hours, remainder = divmod(centiseconds, 360000)
    minutes, remainder = divmod(remainder, 6000)
    seconds, fraction = divmod(remainder, 100)
    return f"{hours}:{minutes:02d}:{seconds:02d}.{fraction:02d}"


def _format_lyric_word(word):
    """Litere mici complet, diacritice + cratime/apostrofuri interne păstrate, fără punctuație la capete."""
    text = " ".join(str(word or "").split())
    cleaned = text.strip(_EDGE_PUNCT)
    if not cleaned:
        return ""
    return cleaned.lower().translate(_ASS_ESCAPE)


def _format_lyric_line(text):
    """Formatează un rând întreg de vers (lowercase, fără punctuație marginală, ASS-safe)."""
    parts = [_format_lyric_word(token) for token in str(text or "").split()]
    return " ".join(part for part in parts if part)


def _karaoke(words, start, duration, font="montserrat", tidy=True):
    end = start + duration
    dur_cs = round(duration * 100)

    # 1. Normalizare cuvinte: sortare, clamping durată anormală (pauza de dinaintea vocii) și monotonie strictă.
    normalized = []
    prev_finish = 0
    prev_ends_punct = False
    for word in sorted(words, key=lambda item: item["start"]):
        if word["end"] <= start or word["start"] >= end:
            continue
        raw_text = " ".join(str(word["word"]).split())
        value = _format_lyric_word(raw_text)
        if not value:
            continue
        begin = round(max(0.0, word["start"] - start) * 100)
        finish = round(min(duration, word["end"] - start) * 100)
        if finish <= begin:
            continue

        starts_upper = raw_text[:1].isupper()
        ends_punct = raw_text[-1:] in ",.;!?"
        alpha_len = max(1, sum(ch.isalnum() for ch in value))
        raw_dur = finish - begin
        # Whisper începe frecvent primul cuvânt al unei fraze pe liniștea anterioară (1.0–3.0 s).
        max_natural = max(75, alpha_len * 14 + 30)
        phrase_start = (not normalized) or (begin - prev_finish >= 20) or starts_upper or prev_ends_punct
        if raw_dur > max_natural and (phrase_start or raw_dur > max(110, alpha_len * 16 + 40)):
            target_dur = max(45, alpha_len * 11 + 22)
            begin = max(begin, finish - target_dur)

        if begin < prev_finish:
            begin = prev_finish
        if finish <= begin:
            finish = min(dur_cs, begin + 1)
        if finish <= begin:
            continue

        normalized.append((begin, finish, value, starts_upper, ends_punct))
        prev_finish = finish
        prev_ends_punct = ends_punct

    if not normalized:
        raise ValueError("Hook-ul nu are cuvinte cu timpi pentru karaoke.")

    # 2. Grupare în rânduri (detectăm verse_break din indiciile originale înainte de lowercase).
    groups = []
    for item in normalized:
        begin, finish, value, starts_upper, ends_punct = item
        verse_break = bool(groups) and len(groups[-1]) >= 2 and (
            starts_upper or groups[-1][-1][4]
        )
        if not groups or len(groups[-1]) == 5 or begin - groups[-1][-1][1] > 60 or verse_break:
            groups.append([])
        groups[-1].append(item)

    # 3. Generare Dialogue fără tăierea ultimului cuvânt și fără drift la \k / \kf.
    lines = []
    prev_right = 0
    for index, group in enumerate(groups):
        first_begin = group[0][0]
        last_finish = group[-1][1]
        next_begin = groups[index + 1][0][0] if index + 1 < len(groups) else dur_cs

        left = max(prev_right, first_begin - 18)
        right = min(dur_cs, last_finish + 25, next_begin)
        right = max(right, last_finish)
        if right <= left:
            continue

        cursor = left
        words_ass = []
        for begin, finish, value, _, _ in group:
            pause = max(0, begin - cursor)
            tag = f"{{\\k{pause}}}" if pause else ""
            word_length = max(1, finish - max(cursor, begin))
            words_ass.append(f"{tag}{{\\kf{word_length}}}{value}")
            cursor = max(cursor, begin) + word_length
        prev_right = right
        lines.append(
            f"Dialogue: 0,{_ass_time(left)},{_ass_time(right)},Karaoke,,0,0,0,,"
            r"{\pos(489,1180)}" + " ".join(words_ass)
        )
    style = ANTON_STYLE if font == "anton" else KARAOKE_STYLE
    return ass_header(style) + "\n".join(lines) + "\n"


def _pov(text, duration, font):
    text = " ".join(text.split())
    if len(text) > 60:
        text = text[:61].rsplit(" ", 1)[0][:60]
    text = text.translate(_ASS_ESCAPE)
    lines = r"\N".join(wrap(text, width=22)[:3])
    style = POV_STYLE.replace("Montserrat Black,92", "Anton,104") if font == "anton" else POV_STYLE
    return (ass_header(style) + f"Dialogue: 0,0:00:00.00,{_ass_time(round(duration * 100))},POV,,0,0,0,,"
            + r"{\pos(489,420)\fad(300,0)}" + lines + "\n")


def render_clip(job, hook_index, template, out_path, backgrounds, text=None):
    if template not in TEMPLATES:
        raise ValueError(f"Șablon necunoscut: {template}")
    if template == "beatcut":
        return render_beatcut(job, hook_index, out_path, backgrounds, text)
    hook = job["hooks"][hook_index]
    if template == "karaoke" and hook.get("has_vocals") is False:
        raise ValueError("Hook fără voce, folosiți POV.")
    if not backgrounds:
        raise ValueError("Lipsește fundalul video. Adaugă un MP4 în assets/backgrounds sau alege altă sursă.")

    start = float(hook["start"])
    duration = float(hook["duration"])
    original = str(backgrounds[0]) == job.get("source_video")
    if not 8 <= duration <= 20:
        raise ValueError("Durata hook-ului trebuie să fie între 8 și 20 de secunde.")
    destination = ROOT / out_path
    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".ass",
                            prefix=f"tmp_{hook_index}_{template}_", dir=ROOT,
                            delete=False) as subtitle:
        subtitle_path = Path(subtitle.name)
    try:
        font = job.get("font")
        if template == "pov":
            content = _pov(text or next(iter(job.get("pov_texts") or ()), "") or hook["label"], duration, font)
        else:
            content = _karaoke(hook.get("words", []), start, duration, font)
        subtitle_path.write_text(content, encoding="utf-8")
        fonts = ":fontsdir=assets/fonts" if (ROOT / "assets/fonts").is_dir() else ""
        video_filter = ("setpts=PTS-STARTPTS,"
                        "scale=1080:1920:force_original_aspect_ratio=increase,"
                        "crop=1080:1920,setsar=1,fps=30,eq=brightness=-0.08,"
                        f"subtitles={subtitle_path.name}{fonts}")
        if os.getenv("HOOKLAB_SAFEZONE") == "1":
            video_filter += ",drawbox=x=60:y=220:w=858:h=1280:color=red@0.8:t=4"
        video_input = (
            ["-f", "mov", "-protocol_whitelist", "file", "-ss", str(start)] if original
            else ["-stream_loop", "-1", "-ss", f"{random.uniform(0, 5):.3f}"]
        )
        command = [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-filter_threads", "2",
            *video_input, "-i", str(backgrounds[0]),
            "-i", str(job["song"]), "-t", str(duration),
            "-map", "0:V:0", "-map", "1:a:0", "-vf", video_filter,
            "-af", audio_filter(duration, start=start),
        ]
        if original:
            command.append("-shortest")
        encode(command, destination)
        check_clip(destination, expected_duration=duration if original else None)
    except subprocess.CalledProcessError as error:
        raise RuntimeError(error.stderr.strip() or str(error)) from error
    finally:
        subtitle_path.unlink(missing_ok=True)


def _main():
    from time import perf_counter

    parser = argparse.ArgumentParser(description="Randează un clip Hooklab de probă.")
    parser.add_argument("template", choices=TEMPLATES)
    args = parser.parse_args()
    song = next(iter(sorted((ROOT / "assets/songs").glob("*.mp3"))), None)
    backgrounds = sorted((ROOT / "assets/backgrounds").rglob("*.mp4"))
    if song is None or not backgrounds:
        parser.error("Adaugă un MP3 în assets/songs și un MP4 în assets/backgrounds.")
    job = json.loads((ROOT / "fake_job.json").read_text(encoding="utf-8"))
    job["song"] = str(song)
    start = perf_counter()
    output = f"outputs/test_{args.template}.mp4"
    render_clip(job, 0, args.template, output, backgrounds)
    print(f"{output} · {perf_counter() - start:.2f} s")


try:
    from app.beatcut import render_beatcut
except ImportError:
    render_beatcut = None
if render_beatcut:
    TEMPLATES.append("beatcut")


if __name__ == "__main__":
    _main()
