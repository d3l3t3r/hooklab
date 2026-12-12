"""Transcrierea piesei și a versurilor temporizate pentru hook-uri."""

import difflib
import glob
import json
from itertools import chain
import os
import subprocess
import sys
import unicodedata
from app.subtitles import clip_review, estimate_sections, unresolved_review

SAMPLE_RATE = 16000
PAD_BEFORE = 4.0
PAD_AFTER = 2.0
MIN_PROB = 0.3
MIN_MATCH = 0.4  # sub acest scor, bucata din versuri nu se folosește
TRANSCRIPT_VERSION = 4

_model = None


def load_model():
    """Încarcă modelul Whisper o singură dată și îl ține într-o variabilă globală."""
    global _model
    if _model is not None:
        return _model

    cuda = False
    if os.getenv("HOOKLAB_WHISPER_DEVICE", "").lower() != "cpu":
        # Pe Windows, importul torch pregătește bibliotecile CUDA, dacă există.
        try:
            import torch
            cuda = torch.cuda.is_available()
        except (ImportError, OSError):
            pass
    from faster_whisper import WhisperModel
    from huggingface_hub.errors import LocalEntryNotFoundError

    model = os.getenv("HOOKLAB_WHISPER_MODEL") or ("large-v3" if cuda else "medium")
    options = {"device": "cuda" if cuda else "cpu", "compute_type": "int8_float16" if cuda else "int8"}
    try:
        _model = WhisperModel(model, local_files_only=True, **options)
    except LocalEntryNotFoundError:
        if os.getenv("HF_HUB_OFFLINE", "").lower() in {"1", "true", "yes", "on"}:
            raise
        _model = WhisperModel(model, **options)
    return _model


# ---------------------------------------------------------------- Demucs

def _separate_vocals(mp3_path, out_dir):
    """Rulează Demucs și întoarce calea către vocals.wav (sau None dacă eșuează)."""
    base = [sys.executable, "-m", "demucs", "--two-stems=vocals", "-o", out_dir, mp3_path]
    try:
        res = subprocess.run(base, capture_output=True, text=True, timeout=300)
        if res.returncode != 0 and "out of memory" in (res.stderr or "").lower():
            res = subprocess.run(base[:-1] + ["-d", "cpu", mp3_path], capture_output=True, text=True, timeout=300)
    except subprocess.TimeoutExpired:
        print("Demucs a depășit 300 s. Se folosește piesa originală.", file=sys.stderr)
        return None
    if res.returncode != 0:
        print("Demucs a eșuat, se folosește piesa originală:", (res.stderr or "")[-300:], file=sys.stderr)
        return None
    track = os.path.splitext(os.path.basename(mp3_path))[0]
    found = glob.glob(os.path.join(out_dir, "*", track, "vocals.wav"))
    return found[0] if found else None


# ---------------------------------------------------------------- Versurile corecte

def _norm(word):
    """Litere mici, fără diacritice, fără punctuație."""
    s = unicodedata.normalize("NFD", word.lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return "".join(c for c in s if c.isalnum())


def _apply_lyrics(words, lyric_orig, lyric_norm):
    """Înlocuiește cuvintele auzite cu cele din fișier, unde potrivirea e cuvânt-la-cuvânt."""
    n = len(words)
    if n == 0 or not lyric_norm:
        return words
    heard = [_norm(w["word"]) for w in words]

    sm = difflib.SequenceMatcher(None, lyric_norm, heard, autojunk=False)
    global_match = sm.ratio() >= MIN_MATCH
    out = [dict(w) for w in words]
    for tag, a0, a1, b0, b1 in sm.get_opcodes():
        size = a1 - a0
        if size == b1 - b0 and ((global_match and tag in ("equal", "replace"))
                                or (tag == "equal" and size >= 3)):
            for k in range(size):
                out[b0 + k]["word"] = lyric_orig[a0 + k]
    return out


def _read_lyrics(path):
    with open(path, encoding="utf-8") as f:
        lines = (line.strip() for line in f)
        tokens = [token for line in lines if not (line.startswith("[") and line.endswith("]")) for token in line.split()]
    orig, norm = [], []
    for t in tokens:
        nt = _norm(t)
        if nt:
            orig.append(t)
            norm.append(nt)
    return orig, norm


# ---------------------------------------------------------------- Transcrierea

def _timed_segments(segments, start, end, min_probability=MIN_PROB):
    words = []
    review = []
    for segment in segments:
        for word in segment.words or []:
            text = word.word.strip()
            left = round(max(start, word.start + start), 3)
            right = min(end, round(word.end + start, 3))
            if not text or right <= left:
                continue
            if word.probability is None or word.probability < min_probability:
                if review and left <= review[-1]["end"] + 0.3:
                    review[-1]["end"] = max(review[-1]["end"], right)
                else:
                    review.append({"start": left, "end": right})
            else:
                words.append({"word": text, "start": left, "end": right})
    return words, review


def _enough_words(words, hook):
    return sum(hook["start"] <= w["start"] and w["end"] <= hook["end"] for w in words) >= 4


def _retry_unclear(model, audio, language, words, review, duration):
    """Retry a bounded number of unclear passages without replacing accepted words."""
    windows = []
    for span in review:
        if windows and span["start"] <= windows[-1][1] + 1 and span["end"] - windows[-1][0] <= 12:
            windows[-1][1] = span["end"]
        else:
            windows.append([span["start"], span["end"]])
    cpu = getattr(model.model, "device", None) == "cpu" if hasattr(model, "model") else False
    attempts = 3 if cpu else 6
    for start, end in sorted(windows, key=lambda span: span[1] - span[0], reverse=True)[:attempts]:
        end = min(end, start + 12)
        left, right = max(0, start - 2), min(duration, end + 2)
        try:
            segments, _ = model.transcribe(audio[int(left * SAMPLE_RATE):int(right * SAMPLE_RATE)],
                                           language=language, word_timestamps=True, vad_filter=False,
                                           beam_size=3 if cpu else 5, condition_on_previous_text=False)
            recovered, _ = _timed_segments(segments, left, right, min_probability=.55)
        except RuntimeError as error:
            print("Reverificarea versurilor a eșuat:", type(error).__name__, file=sys.stderr)
            break
        accepted = []
        for word in recovered:
            center = (word["start"] + word["end"]) * .5
            if (start <= center <= end
                    and any(span["start"] <= center <= span["end"] for span in review)
                    and not any(existing["start"] < word["end"] and existing["end"] > word["start"]
                                for existing in chain(words, accepted))):
                accepted.append(word)
        words.extend(accepted)
    words.sort(key=lambda word: word["start"])
    return words, unresolved_review(review, words)


def get_words(mp3_path, out_dir, hooks, language="auto", lyrics_txt=None):
    os.makedirs(out_dir, exist_ok=True)
    cache = os.path.join(out_dir, "words.json")

    # 1. cache
    if os.path.isfile(cache):
        try:
            with open(cache, encoding="utf-8") as f:
                data = json.load(f)
            if (data.get("transcript_version") == TRANSCRIPT_VERSION
                    and len(data.get("words_by_hook", [])) == len(hooks)
                    and len(data.get("review_by_hook", [])) == len(hooks)):
                return data
        except (OSError, ValueError):
            pass

    from faster_whisper import decode_audio

    # 6. Demucs (opțional)
    audio_path = mp3_path
    if os.environ.get("HOOKLAB_DEMUCS") == "1":
        vocals = _separate_vocals(mp3_path, out_dir)
        if vocals:
            audio_path = vocals

    # 2. audio-ul se încarcă o singură dată
    audio = decode_audio(audio_path, sampling_rate=SAMPLE_RATE)
    total = round(len(audio) / SAMPLE_RATE, 3)

    model = load_model()
    lang = None if language in (None, "", "auto") else language
    lyric_orig, lyric_norm = _read_lyrics(lyrics_txt) if lyrics_txt else ([], [])

    segments, info = model.transcribe(audio, language=lang, word_timestamps=True,
                                      vad_filter=True, condition_on_previous_text=False)
    words, review = _timed_segments(segments, 0.0, total)
    lang = lang or info.language
    windows = [(max(0.0, h["start"] - PAD_BEFORE), min(total, h["end"] + PAD_AFTER)) for h in hooks]
    for hook, (left, right) in zip(hooks, windows):
        if _enough_words(words, hook):
            continue
        segments, _ = model.transcribe(audio[int(left * SAMPLE_RATE):int(right * SAMPLE_RATE)],
                                       language=lang, word_timestamps=True, vad_filter=True)
        local_words, local_review = _timed_segments(segments, left, right)
        if _enough_words(local_words, hook):
            start, end = hook["start"], hook["end"]
            words = [w for w in words if w["end"] <= start or w["start"] >= end]
            words.extend(w for w in local_words if w["start"] < end and w["end"] > start)
            review = (clip_review(review, 0.0, start) + clip_review(local_review, start, end)
                      + clip_review(review, end, total))

    words, review = _retry_unclear(model, audio, lang, words, review, total)
    if lyric_norm:
        words = _apply_lyrics(words, lyric_orig, lyric_norm)
    result = {
        "transcript_version": TRANSCRIPT_VERSION,
        "language": lang or info.language or "auto",
        "words_by_hook": [[w for w in words if w["start"] < end and w["end"] > start]
                          for start, end in windows],
        "review_by_hook": [clip_review(review, start, end) for start, end in windows],
        "sections": estimate_sections(words, review, total),
    }
    temp = cache + ".tmp"
    try:
        with open(temp, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=1)
        os.replace(temp, cache)
    finally:
        if os.path.exists(temp):
            os.remove(temp)
    return result


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Folosire: python -m app.lyrics <mp3> <out_dir> [versuri.txt]")
        sys.exit(1)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    job_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fake_job.json")
    with open(job_path, encoding="utf-8") as f:
        job_hooks = json.load(f)["hooks"]
    hooks_in = [{"start": h["start"], "end": h["end"]} for h in job_hooks]

    res = get_words(
        sys.argv[1],
        sys.argv[2],
        hooks_in,
        lyrics_txt=sys.argv[3] if len(sys.argv) > 3 else None,
    )
    for i, ws in enumerate(res["words_by_hook"]):
        print(f"Hook {i}: limba={res['language']}, {len(ws)} cuvinte")
        for w in ws[:15]:
            print(f"  {w['start']:8.2f} - {w['end']:8.2f}  {w['word']}")
