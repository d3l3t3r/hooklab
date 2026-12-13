"""Transcrierea piesei și a versurilor temporizate pentru hook-uri."""

import difflib
import glob
from itertools import chain
import json
import os
import re
import subprocess
import sys
import unicodedata

import numpy as np
from app.subtitles import clip_review, estimate_sections, unresolved_review

SAMPLE_RATE = 16000
PAD_BEFORE = 4.0
PAD_AFTER = 2.0
MIN_PROB = 0.3
RETRY_MIN_PROB = 0.35
MIN_MATCH = 0.4  # sub acest scor, alinierea globală nu se aplică fără ancore
TRANSCRIPT_VERSION = 8

VAD_PARAMETERS = {
    "threshold": 0.35,
    "min_silence_duration_ms": 700,
    "speech_pad_ms": 300,
}

_REPEAT_MARKER = re.compile(r"^(?:\(?x\d+\)?|\(\d+x\)|\[\s*x\d+\s*\])$", re.I)
_LRC_LINE = re.compile(r"^((?:\[\d{1,2}:\d{2}(?:[.,]\d{1,3})?\])+)\s*(.*)$")
_LRC_TIME = re.compile(r"\[(\d{1,2}):(\d{2})(?:[.,](\d{1,3}))?\]")
_HALLUCINATION_PHRASES = (
    "subtitrare realizata de",
    "subtitrare de",
    "subtitrare",
    "subtitrari",
    "multumesc pentru vizionare",
    "va multumesc pentru vizionare",
    "multumim pentru vizionare",
    "nu uitati sa va abonati",
    "abonati va",
    "aboneaza te",
    "thank you for watching",
    "thanks for watching",
    "please subscribe",
    "subscribe",
    "subtitles by",
    "amara org",
    "captioning",
)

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
    s = unicodedata.normalize("NFD", str(word or "").lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return "".join(c for c in s if c.isalnum())


def _is_heading(line):
    stripped = (line or "").strip()
    return bool(stripped) and stripped.startswith("[") and stripped.endswith("]")


def _read_lyrics(path):
    """Citește rândurile ne-goale ale fișierului de versuri, păstrând ordinea și heading-urile."""
    with open(path, encoding="utf-8-sig") as f:
        return [line.strip() for line in f if line.strip()]


def _extract_tokens(lines):
    """Extrage tokenii de versuri (ignorând [Refren], [Strofă], (x2) etc.)."""
    orig, norm = [], []
    for line in lines:
        if _is_heading(line):
            continue
        cleaned = re.sub(r"\[[^\]]*\]", " ", line)
        cleaned = re.sub(r"\(\s*x\d+\s*\)|\(\s*\d+x\s*\)", " ", cleaned, flags=re.I)
        for token in cleaned.split():
            if _REPEAT_MARKER.fullmatch(token):
                continue
            nt = _norm(token)
            if nt:
                orig.append(token)
                norm.append(nt)
    return orig, norm


def _parse_lrc(path):
    """Parsează un fișier LRC opțional în [(secunde, text), ...]."""
    entries = []
    if not path or not os.path.isfile(path):
        return entries
    try:
        with open(path, encoding="utf-8-sig") as f:
            for raw in f:
                match = _LRC_LINE.match(raw.strip())
                if not match:
                    continue
                text = match.group(2).strip()
                if not text or _is_heading(text):
                    continue
                for stamp in _LRC_TIME.finditer(match.group(1)):
                    minutes = int(stamp.group(1))
                    seconds = int(stamp.group(2))
                    frac = stamp.group(3) or "0"
                    ms = int(frac.ljust(3, "0")[:3])
                    entries.append((minutes * 60 + seconds + ms / 1000.0, text))
    except OSError:
        return []
    entries.sort(key=lambda item: item[0])
    return entries


def _clean_prompt(tokens, max_chars=700):
    """Construiește un initial_prompt curat, încadrat în bugetul Whisper (~224 tokeni)."""
    if not tokens:
        return None
    out = []
    total = 0
    for token in tokens:
        step = len(token) + (1 if out else 0)
        if total + step > max_chars:
            break
        out.append(token)
        total += step
    return " ".join(out) or None


def _prompt_for_window(lrc_entries, fallback_tokens, left, right):
    if lrc_entries:
        window_lines = [text for ts, text in lrc_entries if left - 5.0 <= ts <= right + 5.0]
        if window_lines:
            tokens, _ = _extract_tokens(window_lines)
            prompt = _clean_prompt(tokens)
            if prompt:
                return prompt
    return _clean_prompt(fallback_tokens)


def align_reference(lines, words, duration):
    """Aliniază rândurile din lyrics.txt cu cuvintele transcrise fără a inventa timpi."""
    tokens = []
    line_ranges = []  # (row_index, token_start, token_end)
    rows = []
    for index, raw in enumerate(lines):
        if _is_heading(raw):
            rows.append({"text": raw, "status": "heading"})
            continue
        rows.append({"text": raw, "status": "needs_review"})
        line_orig, _ = _extract_tokens([raw])
        if line_orig:
            start_tok = len(tokens)
            tokens.extend(line_orig)
            line_ranges.append((index, start_tok, len(tokens)))

    if not words or not tokens:
        return rows, tokens

    sorted_words = sorted(words, key=lambda item: item["start"])
    lyric_norm = [_norm(t) for t in tokens]
    heard_norm = [_norm(w["word"]) for w in sorted_words]
    sm = difflib.SequenceMatcher(None, lyric_norm, heard_norm, autojunk=False)
    token_to_word = {}
    for tag, a0, a1, b0, b1 in sm.get_opcodes():
        if tag == "equal":
            for k in range(a1 - a0):
                token_to_word[a0 + k] = sorted_words[b0 + k]

    aligned_indices = []
    for row_index, start_tok, end_tok in line_ranges:
        matched = [token_to_word[k] for k in range(start_tok, end_tok) if k in token_to_word]
        if matched and len(matched) * 2 >= (end_tok - start_tok):
            rows[row_index].update(
                status="aligned",
                start=matched[0]["start"],
                end=matched[-1]["end"],
            )
            aligned_indices.append(row_index)

    if aligned_indices:
        for index, row in enumerate(rows):
            if row["status"] != "needs_review":
                continue
            prev_end = next(
                (rows[i]["end"] for i in range(index - 1, -1, -1) if rows[i]["status"] == "aligned"),
                None,
            )
            next_start = next(
                (rows[i]["start"] for i in range(index + 1, len(rows)) if rows[i]["status"] == "aligned"),
                None,
            )
            left = prev_end if prev_end is not None else 0.0
            right = next_start if next_start is not None else float(duration or 0.0)
            if right > left:
                row["start"] = left
                row["end"] = right

    return rows, tokens


def _char_sim(a, b):
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


def _interpolate_words(replacement_tokens, start, end):
    """Distribuie timpi monotoni proporțional cu lungimea fiecărui cuvânt."""
    if not replacement_tokens:
        return []
    span = max(0.02 * len(replacement_tokens), end - start)
    weights = [max(1, len(_norm(tok))) for tok in replacement_tokens]
    total_w = sum(weights)
    cursor = float(start)
    result = []
    for index, (tok, weight) in enumerate(zip(replacement_tokens, weights)):
        if index == len(replacement_tokens) - 1:
            right = max(cursor + 0.01, float(end))
        else:
            right = round(cursor + span * (weight / total_w), 3)
            right = max(cursor + 0.01, min(right, float(end) - 0.01 * (len(replacement_tokens) - 1 - index)))
        result.append({"word": tok, "start": round(cursor, 3), "end": round(right, 3)})
        cursor = right
    return result


def _apply_lyrics(words, lyric_orig, lyric_norm):
    """Aliniază cuvintele auzite cu versurile corecte, reparând inclusiv blocurile replace."""
    n = len(words)
    if n == 0 or not lyric_norm:
        return words
    heard = [_norm(w["word"]) for w in words]
    sm = difflib.SequenceMatcher(None, lyric_norm, heard, autojunk=False)
    global_match = sm.ratio() >= MIN_MATCH
    opcodes = sm.get_opcodes()

    def is_anchor(idx):
        tag, a0, a1, b0, b1 = opcodes[idx]
        if tag == "equal":
            return (a1 - a0) >= 2 or global_match
        if tag == "replace" and (a1 - a0) == (b1 - b0) and (a1 - a0) <= 3:
            return all(_char_sim(lyric_norm[a0 + k], heard[b0 + k]) >= 0.75 for k in range(a1 - a0))
        return False

    anchors = [is_anchor(i) for i in range(len(opcodes))]
    out = []
    for idx, (tag, a0, a1, b0, b1) in enumerate(opcodes):
        if tag == "delete":
            continue
        if tag == "insert":
            out.extend(dict(w) for w in words[b0:b1])
            continue
        a_len = a1 - a0
        b_len = b1 - b0
        if tag == "equal":
            if global_match or a_len >= 3 or (a_len >= 1 and (
                (idx > 0 and anchors[idx - 1]) or (idx + 1 < len(opcodes) and anchors[idx + 1])
            )):
                for k in range(b_len):
                    out.append({**words[b0 + k], "word": lyric_orig[a0 + k]})
            else:
                out.extend(dict(w) for w in words[b0:b1])
            continue

        # tag == "replace"
        has_left = any(anchors[j] for j in range(max(0, idx - 2), idx))
        has_right = any(anchors[j] for j in range(idx + 1, min(len(opcodes), idx + 3)))
        bounded = has_left and has_right
        fuzzy_pair = (a_len == b_len and a_len <= 3 and
                      all(_char_sim(lyric_norm[a0 + k], heard[b0 + k]) >= 0.75 for k in range(a_len)))
        joined_sim = _char_sim("".join(lyric_norm[a0:a1]), "".join(heard[b0:b1]))
        plausible = a_len <= 6 and b_len <= 6 and (max(a_len, b_len) / min(a_len, b_len)) <= 3.0
        can_replace = (
            fuzzy_pair
            or (global_match and a_len == b_len)
            or (plausible and (bounded or (global_match and joined_sim >= 0.45)
                               or ((has_left or has_right) and joined_sim >= 0.65)))
        )
        if not can_replace:
            out.extend(dict(w) for w in words[b0:b1])
        elif a_len == b_len:
            for k in range(b_len):
                out.append({**words[b0 + k], "word": lyric_orig[a0 + k]})
        else:
            out.extend(_interpolate_words(lyric_orig[a0:a1], words[b0]["start"], words[b1 - 1]["end"]))

    out.sort(key=lambda item: item["start"])
    return out


def _best_lyric_slice(heard_norm, lyric_norm):
    """Găsește fereastra din versuri care se potrivește cel mai bine cu un fragment local."""
    if not heard_norm or not lyric_norm:
        return None
    n = len(heard_norm)
    m = len(lyric_norm)
    if m <= n + 10:
        return 0, m
    index = {}
    for pos, tok in enumerate(lyric_norm):
        index.setdefault(tok, []).append(pos)
    votes = {}
    for offset, tok in enumerate(heard_norm):
        for pos in index.get(tok, ()):
            bucket = max(0, pos - offset) // 4 * 4
            votes[bucket] = votes.get(bucket, 0) + 1
    if not votes:
        return None
    best_score, best_slice = 0.0, None
    pad = max(6, n // 2)
    for start_guess, _ in sorted(votes.items(), key=lambda kv: -kv[1])[:8]:
        lo = max(0, start_guess - pad)
        hi = min(m, start_guess + n + pad)
        ratio = difflib.SequenceMatcher(None, lyric_norm[lo:hi], heard_norm, autojunk=False).ratio()
        if ratio > best_score:
            best_score, best_slice = ratio, (lo, hi)
    return best_slice if best_score >= 0.35 else None


def _apply_lyrics_local(words, lyric_orig, lyric_norm, windows):
    """Aplică alinierea local pe ferestrele hook-urilor, apoi global pe restul piesei."""
    if not words or not lyric_norm:
        return words
    aligned = _apply_lyrics(words, lyric_orig, lyric_norm)
    for start, end in windows:
        inside = [w for w in aligned if w["start"] >= start and w["end"] <= end]
        if len(inside) < 3:
            continue
        heard_norm = [_norm(w["word"]) for w in inside]
        match_slice = _best_lyric_slice(heard_norm, lyric_norm)
        if not match_slice:
            continue
        lo, hi = match_slice
        local_fixed = _apply_lyrics(inside, lyric_orig[lo:hi], lyric_norm[lo:hi])
        if local_fixed != inside:
            aligned = [w for w in aligned if w["start"] < start or w["end"] > end]
            aligned.extend(local_fixed)
            aligned.sort(key=lambda item: item["start"])
    return aligned


# ---------------------------------------------------------------- Rândurile din LRCLIB (synced.lrc)

LRC_SILENT_GAP = 4.0     # între două rânduri LRC: peste 4 s fără versuri = zonă instrumentală
LRC_SEC_PER_WORD = 0.75  # cât poate dura cel mult un rând: 0,75 s pe cuvânt (minimum 2 s)


def _lrc_lines(lrc_entries, duration):
    lines = []
    for index, (stamp, text) in enumerate(lrc_entries):
        orig, norm = _extract_tokens([text])
        if not orig:
            continue
        following = lrc_entries[index + 1][0] if index + 1 < len(lrc_entries) else float(duration or stamp + 10)
        end = min(following - 0.05, stamp + max(2.0, LRC_SEC_PER_WORD * len(orig)))
        if end <= stamp:
            end = stamp + 0.4 * len(orig)
        lines.append({"start": stamp, "end": end, "orig": orig, "norm": norm})
    return lines


def _lrc_offset(lines, words):
    """Decalajul dintre LRC și piesa urcată (videoclipurile au des intro). None dacă nu e sigur."""
    heard = [_norm(w["word"]) for w in words]
    offsets = []
    for line in lines:
        if len(line["norm"]) < 3:
            continue
        key = line["norm"][:2]
        best = None
        for i in range(len(heard) - 1):
            if heard[i] == key[0] and heard[i + 1] == key[1]:
                delta = words[i]["start"] - line["start"]
                if abs(delta) <= 20 and (best is None or abs(delta) < abs(best)):
                    best = delta
        if best is not None:
            offsets.append(best)
    if len(offsets) < 3:
        return None
    offsets.sort()
    median = offsets[len(offsets) // 2]
    close = [o for o in offsets if abs(o - median) <= 1.0]
    if len(close) < max(3, len(offsets) // 2):
        return None
    return sum(close) / len(close)


def _rebuild_line(line, heard):
    """Rândul complet din LRC: cuvintele auzite își păstrează timpii (cu textul corect),
    cele lipsă primesc timpi împărțiți în golul dintre vecini. None = nu schimbăm nimic."""
    heard = sorted(heard, key=lambda item: item["start"])
    heard_norm = [_norm(w["word"]) for w in heard]
    if heard_norm == line["norm"]:
        return None
    matcher = difflib.SequenceMatcher(None, line["norm"], heard_norm, autojunk=False)
    blocks = matcher.get_opcodes()
    matched = sum(a1 - a0 for tag, a0, a1, b0, b1 in blocks if tag == "equal")
    if heard and matched == 0 and len(heard) >= len(line["norm"]):
        return None                      # Whisper a auzit altceva acolo: nu riscăm
    out = []
    for tag, a0, a1, b0, b1 in blocks:
        if tag == "insert":
            continue                     # cuvinte auzite care nu sunt în versuri: zgomot
        if tag == "equal" or (tag == "replace" and a1 - a0 == b1 - b0):
            out.extend({**heard[b0 + k], "word": line["orig"][a0 + k]} for k in range(a1 - a0))
            continue
        if tag == "replace":
            start, end = heard[b0]["start"], heard[b1 - 1]["end"]
        else:                            # delete: cuvinte din versuri pe care Whisper nu le-a auzit
            start = out[-1]["end"] if out else line["start"]
            end = heard[b0]["start"] if b0 < len(heard) else line["end"]
            if end - start < 0.15 * (a1 - a0):
                end = start + 0.15 * (a1 - a0)
        out.extend({**w, "filled": True} for w in _interpolate_words(line["orig"][a0:a1], start, end))
    return out


def _lrc_fill(words, lrc_entries, windows, duration):
    """În hook-uri: completează rândurile pe care Whisper nu le-a auzit, cu timpii rândului din LRC,
    și scoate cuvintele din zonele în care LRC nu are versuri (de obicei inventate)."""
    lines = _lrc_lines(lrc_entries, duration)
    if not lines or not words:
        return words, None
    words = sorted(words, key=lambda item: item["start"])
    offset = _lrc_offset(lines, words)
    if offset is None:
        return words, None
    for line in lines:
        line["start"] += offset
        line["end"] += offset

    silent = []
    if lines[0]["start"] > LRC_SILENT_GAP:
        silent.append((0.0, lines[0]["start"]))
    for prev, nxt in zip(lines, lines[1:]):
        if nxt["start"] - prev["end"] > LRC_SILENT_GAP:
            silent.append((prev["end"], nxt["start"]))
    if float(duration or 0) - lines[-1]["end"] > LRC_SILENT_GAP:
        silent.append((lines[-1]["end"], float(duration)))

    def center(w):
        return (w["start"] + w["end"]) * 0.5

    out = list(words)
    for left, right in windows:
        for gap_start, gap_end in silent:
            lo, hi = max(left, gap_start + 0.5), min(right, gap_end - 0.5)
            if hi > lo:
                out = [w for w in out if not lo <= center(w) <= hi]
        for line in lines:
            if line["end"] <= left or line["start"] >= right:
                continue
            lo, hi = line["start"] - 0.3, line["end"] + 0.3
            heard = [w for w in out if lo <= center(w) <= hi]
            rebuilt = _rebuild_line(line, heard)
            if rebuilt is None:
                continue
            out = [w for w in out if not lo <= center(w) <= hi] + rebuilt
    out.sort(key=lambda item: item["start"])
    return out, round(offset, 2)


def _lrc_expected(lrc_entries, start, end):
    """Câte cuvinte ar trebui să aibă intervalul, după LRC (fără decalaj; doar ca prag)."""
    total = 0
    for index, (stamp, text) in enumerate(lrc_entries):
        following = lrc_entries[index + 1][0] if index + 1 < len(lrc_entries) else stamp + 6
        if following > start and stamp < end:
            total += len(_extract_tokens([text])[0])
    return total


# ---------------------------------------------------------------- Curățarea cuvintelor & anti-halucinații

def _filter_hallucinations(words):
    """Elimină halucinațiile tipice Whisper pe zone instrumentale și buclele repetitive."""
    if not words:
        return []
    # 1. Elimină simboluri izolate fără litere/cifre (ex. ♪, ♫, ...)
    cleaned = [w for w in words if _norm(w["word"])]
    if not cleaned:
        return []

    # 2. Elimină fraze-șablon de halucinație Whisper (subtitrare, subscribe, mulțumesc pentru vizionare)
    norms = [_norm(w["word"]) for w in cleaned]
    drop = set()
    for phrase in _HALLUCINATION_PHRASES:
        parts = phrase.split()
        plen = len(parts)
        for i in range(len(norms) - plen + 1):
            if norms[i:i + plen] == parts:
                # Pentru cuvinte scurte (ex. "subtitrare" / "subscribe"), elimină întotdeauna;
                # verifică totuși ca grupul să fie complet potrivit.
                drop.update(range(i, i + plen))

    # 3. Elimină repetiții obsesive (>= 4 repetări consecutive ale aceluiași cuvânt sau bigram)
    i = 0
    while i < len(norms):
        j = i + 1
        while j < len(norms) and norms[j] == norms[i] and cleaned[j]["start"] - cleaned[j - 1]["end"] <= 1.0:
            j += 1
        if j - i >= 4:
            drop.update(range(i + 1, j))
        i = j

    i = 0
    while i + 1 < len(norms):
        pair = (norms[i], norms[i + 1])
        reps = 1
        cursor = i + 2
        while (cursor + 1 < len(norms)
               and (norms[cursor], norms[cursor + 1]) == pair
               and cleaned[cursor]["start"] - cleaned[cursor - 1]["end"] <= 1.0):
            reps += 1
            cursor += 2
        if reps >= 4:
            drop.update(range(i + 2, cursor))
            i = cursor
        else:
            i += 1

    return [w for idx, w in enumerate(cleaned) if idx not in drop]


def _tidy(words):
    """Lipește formele cu cratimă rupte de Whisper („n” + „-ai” → „n-ai”, „și” + „-l” → „și-l”)
    și scoate cuvintele dublate care se suprapun în timp („le” + „Le”)."""
    out = []
    for w in sorted(words, key=lambda item: item["start"]):
        text = w["word"].strip()
        if out and text.startswith("-") and w["start"] - out[-1]["end"] <= 0.3:
            out[-1] = {**out[-1], "word": out[-1]["word"].rstrip() + text, "end": max(out[-1]["end"], w["end"])}
            continue
        if out and _norm(text) and _norm(text) == _norm(out[-1]["word"]) and w["start"] < out[-1]["end"]:
            continue
        out.append({**w, "word": text})
    return _filter_hallucinations(out)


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


def _suspected_gaps(audio, words):
    """Identifică goluri scurte (1.2–3.5 s) cu energie audio reală între cuvinte recunoscute."""
    if len(words) < 2 or len(audio) == 0:
        return []
    ordered = sorted(words, key=lambda item: item["start"])
    gaps = []
    for prev, nxt in zip(ordered, ordered[1:]):
        gap_start, gap_end = float(prev["end"]), float(nxt["start"])
        span = gap_end - gap_start
        if not 1.2 <= span <= 3.5:
            continue
        left = max(0, int(round(gap_start * SAMPLE_RATE)))
        right = min(len(audio), int(round(gap_end * SAMPLE_RATE)))
        if right <= left:
            continue
        chunk = audio[left:right]
        rms = float(np.sqrt(np.mean(chunk * chunk)))
        if rms >= 0.012:
            gaps.append({"start": round(gap_start, 3), "end": round(gap_end, 3)})
    return gaps


def _merge_spans(spans):
    merged = []
    for span in sorted(spans, key=lambda item: item["start"]):
        if merged and span["start"] <= merged[-1]["end"] + 0.3:
            merged[-1]["end"] = max(merged[-1]["end"], span["end"])
        else:
            merged.append({"start": span["start"], "end": span["end"]})
    return merged


def _retry_unclear(model, audio, language, words, review, duration, prompt=None):
    """Reverifică un număr limitat de pasaje neclare fără a înlocui cuvintele acceptate."""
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
        kwargs = {
            "language": language,
            "word_timestamps": True,
            "vad_filter": False,
            "beam_size": 3 if cpu else 5,
            "condition_on_previous_text": False,
        }
        if prompt:
            kwargs["initial_prompt"] = prompt
        try:
            segments, _ = model.transcribe(audio[int(left * SAMPLE_RATE):int(right * SAMPLE_RATE)], **kwargs)
            recovered, _ = _timed_segments(segments, left, right, min_probability=RETRY_MIN_PROB)
            recovered = _filter_hallucinations(recovered)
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
    lyric_lines = _read_lyrics(lyrics_txt) if lyrics_txt and os.path.isfile(lyrics_txt) else []
    lyric_orig, lyric_norm = _extract_tokens(lyric_lines)
    lrc_entries = _parse_lrc(os.path.join(out_dir, "synced.lrc"))
    lyric_prompt = _clean_prompt(lyric_orig)

    first_kwargs = {
        "language": lang,
        "word_timestamps": True,
        "vad_filter": True,
        "vad_parameters": VAD_PARAMETERS,
        "condition_on_previous_text": False,
    }
    if lyric_prompt:
        first_kwargs["initial_prompt"] = lyric_prompt
    segments, info = model.transcribe(audio, **first_kwargs)
    words, review = _timed_segments(segments, 0.0, total)
    lang = lang or info.language

    windows = [(max(0.0, h["start"] - PAD_BEFORE), min(total, h["end"] + PAD_AFTER)) for h in hooks]
    for hook, (left, right) in zip(hooks, windows):
        heard_inside = sum(hook["start"] <= w["start"] and w["end"] <= hook["end"] for w in words)
        expected = _lrc_expected(lrc_entries, hook["start"], hook["end"]) if lrc_entries else 0
        # cu LRC: reîncercăm dacă s-a auzit sub 70% din cuvintele așteptate; fără LRC: sub 4 cuvinte
        if (heard_inside >= 0.7 * expected) if expected else _enough_words(words, hook):
            continue
        # Hook cu prea puține cuvinte: re-transcriem fără VAD, deoarece VAD taie des vocea cântată.
        hook_prompt = _prompt_for_window(lrc_entries, lyric_orig, left, right)
        hook_kwargs = {
            "language": lang,
            "word_timestamps": True,
            "vad_filter": False,
            "condition_on_previous_text": False,
        }
        if hook_prompt:
            hook_kwargs["initial_prompt"] = hook_prompt
        segments, _ = model.transcribe(audio[int(left * SAMPLE_RATE):int(right * SAMPLE_RATE)], **hook_kwargs)
        local_words, local_review = _timed_segments(segments, left, right)
        local_words = _filter_hallucinations(local_words)
        start, end = hook["start"], hook["end"]

        def inside(ws):
            return sum(w["start"] < end and w["end"] > start for w in ws)

        if inside(local_words) > inside(words):
            words = [w for w in words if w["end"] <= start or w["start"] >= end]
            words.extend(w for w in local_words if w["start"] < end and w["end"] > start)
            review = (clip_review(review, 0.0, start) + clip_review(local_review, start, end)
                      + clip_review(review, end, total))

    suspected = _suspected_gaps(audio, words)
    if suspected:
        review = _merge_spans(review + suspected)

    words, review = _retry_unclear(model, audio, lang, words, review, total, prompt=lyric_prompt)
    words = _tidy(words)
    if lyric_norm:
        words = _apply_lyrics_local(words, lyric_orig, lyric_norm, windows)
    lrc_offset = None
    if lrc_entries:
        words, lrc_offset = _lrc_fill(words, lrc_entries, windows, total)
    reference_lines, _ = align_reference(lyric_lines, words, total) if lyric_lines else ([], [])

    result = {
        "transcript_version": TRANSCRIPT_VERSION,
        "language": lang or info.language or "auto",
        "words_by_hook": [[w for w in words if w["start"] < end and w["end"] > start]
                          for start, end in windows],
        "review_by_hook": [clip_review(review, start, end) for start, end in windows],
        "sections": estimate_sections(words, review, total),
        "reference_lines": reference_lines,
        "lrc_offset": lrc_offset,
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
