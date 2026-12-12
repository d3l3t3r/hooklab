"""Versurile piesei: transcrierea hook-urilor cu faster-whisper."""

import difflib
import glob
import json
import os
import subprocess
import sys
import unicodedata

SAMPLE_RATE = 16000
PAD_BEFORE = 4.0
PAD_AFTER = 2.0
MIN_PROB = 0.3
MIN_MATCH = 0.4  # sub acest scor, bucata din versuri nu se folosește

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

    model = os.getenv("HOOKLAB_WHISPER_MODEL")
    if cuda:
        _model = WhisperModel(model or "large-v3", device="cuda", compute_type="int8_float16")
    else:
        _model = WhisperModel(model or "medium", device="cpu", compute_type="int8")
    return _model


# ---------------------------------------------------------------- Demucs

def _separate_vocals(mp3_path, out_dir):
    """Rulează Demucs și întoarce calea către vocals.wav (sau None dacă eșuează)."""
    base = [sys.executable, "-m", "demucs", "--two-stems=vocals", "-o", out_dir, mp3_path]
    res = subprocess.run(base, capture_output=True, text=True)
    if res.returncode != 0 and "out of memory" in (res.stderr or "").lower():
        res = subprocess.run(base[:-1] + ["-d", "cpu", mp3_path], capture_output=True, text=True)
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

    best_ratio, best_start, best_len = 0.0, 0, 0
    win = min(n, len(lyric_norm))
    for i in range(0, len(lyric_norm) - win + 1):
        ratio = difflib.SequenceMatcher(None, lyric_norm[i:i + win], heard, autojunk=False).ratio()
        if ratio > best_ratio:
            best_ratio, best_start, best_len = ratio, i, win
    if best_ratio < MIN_MATCH:
        return words

    seg_norm = lyric_norm[best_start:best_start + best_len]
    seg_orig = lyric_orig[best_start:best_start + best_len]
    out = [dict(w) for w in words]
    sm = difflib.SequenceMatcher(None, seg_norm, heard, autojunk=False)
    for tag, a0, a1, b0, b1 in sm.get_opcodes():
        if tag in ("equal", "replace") and (a1 - a0) == (b1 - b0):
            for k in range(a1 - a0):
                out[b0 + k]["word"] = seg_orig[a0 + k]
    return out


def _read_lyrics(path):
    with open(path, encoding="utf-8") as f:
        tokens = f.read().split()
    orig, norm = [], []
    for t in tokens:
        nt = _norm(t)
        if nt:
            orig.append(t)
            norm.append(nt)
    return orig, norm


# ---------------------------------------------------------------- Transcrierea

def get_words(mp3_path, out_dir, hooks, language="auto", lyrics_txt=None):
    os.makedirs(out_dir, exist_ok=True)
    cache = os.path.join(out_dir, "words.json")

    # 1. cache
    if os.path.isfile(cache):
        try:
            with open(cache, encoding="utf-8") as f:
                data = json.load(f)
            if (len(data.get("words_by_hook", [])) == len(hooks)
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
    total = len(audio) / SAMPLE_RATE

    model = load_model()
    lang = None if language in (None, "", "auto") else language
    lyric_orig, lyric_norm = _read_lyrics(lyrics_txt) if lyrics_txt else ([], [])

    words_by_hook = []
    review_by_hook = []
    for hook in hooks:
        t0 = max(0.0, hook["start"] - PAD_BEFORE)
        t1 = min(total, hook["end"] + PAD_AFTER)
        chunk = audio[int(t0 * SAMPLE_RATE):int(t1 * SAMPLE_RATE)]
        if len(chunk) < SAMPLE_RATE // 2:
            words_by_hook.append([])
            review_by_hook.append([])
            continue

        # 3. transcrierea; la "auto" limba se fixează după primul hook
        segments, info = model.transcribe(
            chunk, language=lang, word_timestamps=True, vad_filter=True
        )
        if lang is None:
            lang = info.language

        words = []
        review = []
        for seg in segments:
            for w in seg.words or []:
                text = w.word.strip()
                start, end = round(w.start + t0, 3), round(w.end + t0, 3)
                if not text or start < t0 or end > t1 + 1e-3 or end <= start:
                    continue
                if w.probability is None or w.probability < MIN_PROB:
                    if review and start <= review[-1]["end"] + 0.3:
                        review[-1]["end"] = max(review[-1]["end"], end)
                    else:
                        review.append({"start": start, "end": end})
                    continue
                words.append({"word": text, "start": start, "end": end})

        # 5. versurile corecte
        if lyric_norm:
            words = _apply_lyrics(words, lyric_orig, lyric_norm)
        words_by_hook.append(words)
        review_by_hook.append(review)

    result = {"language": lang or "auto", "words_by_hook": words_by_hook,
              "review_by_hook": review_by_hook}
    with open(cache, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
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
