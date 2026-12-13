"""Detect and rank musical excerpts for Hooklab."""

import argparse
import json
from pathlib import Path
from time import perf_counter

import librosa
import numpy as np


SAMPLE_RATE = 22050
HOP_LENGTH = 512
MIN_DURATION = 30
SIM_PRAG = 0.8
HOOK_TYPES = (
    ("refren", "Refren", "karaoke"),
    ("crestere", "Drop", "beatcut"),
    ("distinct", "Build-up", "pov"),
)


def _percentiles(values):
    unique, inverse, counts = np.unique(
        values, return_inverse=True, return_counts=True
    )
    if len(unique) == 1:
        return np.zeros(len(values))
    ranks = np.cumsum(counts) - (counts + 1) / 2
    return (10 * (ranks - ranks[0]) / (ranks[-1] - ranks[0]))[inverse]


def _fits(starts, length, occupied, needed):
    """Earliest-finish scheduling for equal-length candidates."""
    for start in starts:
        if all(start + length <= left + 1e-8 or start >= right - 1e-8
               for left, right in occupied):
            occupied = (*occupied, (start, start + length))
            needed -= 1
            if needed == 0:
                return True
    return False


def _candidate_windows(duration, downbeats, measure):
    if measure:
        min_bars = max(1, int(np.ceil(8 / measure)))
        max_bars = int(20 / measure)
        counts = sorted(
            range(min_bars, max_bars + 1),
            key=lambda bars: (bars not in (8, 4), abs(bars * measure - 15), -bars),
        )
        for bars in counts:
            length = bars * measure
            starts = downbeats[downbeats + length <= duration + 1e-8]
            if _fits(starts, length, (), 3):
                return starts, length, bars

    length = 15.0
    starts = np.arange(0, duration - length + 1e-8, 2.0)
    if not _fits(starts, length, (), 3):
        # A short track may need shorter windows to fit three distinct excerpts.
        length = min(length, duration / 3)
        starts = np.union1d(np.arange(0, duration - length + 1e-8, 2.0),
                            length * np.arange(3))
    return starts, length, 0


def _select(starts, length, measure, score, contrast, similarity):
    def interval(start):
        return (start, start + length)

    chorus = next(
        i for i in np.argsort(-score, kind="stable")
        if _fits(starts, length, (interval(starts[i]),), 2)
    )
    chorus_window = interval(starts[chorus])
    growth_options = []
    for i, start in enumerate(starts):
        if not (start + length <= chorus_window[0] + 1e-8
                or start >= chorus_window[1] - 1e-8):
            continue
        shifted = max(0.0, start - measure)
        for final_start in dict.fromkeys((shifted, start)):
            if not (final_start + length <= chorus_window[0] + 1e-8
                    or final_start >= chorus_window[1] - 1e-8):
                continue
            if _fits(starts, length, (chorus_window, interval(final_start)), 1):
                growth_options.append((i, final_start))
                break

    def growth_rank(option):
        i, final_start = option
        sim = similarity[chorus, i]
        return (sim < SIM_PRAG, final_start >= 10, score[i], contrast[i], -sim)

    growth, growth_start = max(growth_options, key=growth_rank)
    return chorus, growth, growth_start


def _waveform(rms, bars=180):
    """Downsample RMS envelope into 0..100 integer bars for the visual audio scrubber."""
    if rms is None or len(rms) == 0:
        return []
    count = min(bars, len(rms))
    peaks = np.array([float(chunk.max()) for chunk in np.array_split(rms, count) if len(chunk)], dtype=float)
    if len(peaks) == 0:
        return []
    scale = float(np.percentile(peaks, 98))
    if scale <= 1e-9:
        scale = float(peaks.max())
    if scale <= 1e-9:
        return [0] * len(peaks)
    normalized = np.clip(np.round(peaks / scale * 100.0), 0, 100).astype(int)
    return normalized.tolist()


def _analyse(mp3_path):
    audio, sr = librosa.load(mp3_path, sr=SAMPLE_RATE, mono=True)
    duration = len(audio) / sr
    result = {"hooks": [], "beats": [], "downbeats": [], "waveform": [], "duration": round(duration, 2)}
    if duration < MIN_DURATION:
        # Rounding must not move a rejected track across the pipeline's cutoff.
        result["duration"] = min(result["duration"], MIN_DURATION - 0.01)
        return result, []

    onset = librosa.onset.onset_strength(y=audio, sr=sr, hop_length=HOP_LENGTH)
    _, beat_frames = librosa.beat.beat_track(
        onset_envelope=onset, sr=sr, hop_length=HOP_LENGTH
    )
    beat_frames = beat_frames[beat_frames < len(onset)]
    beats = librosa.frames_to_time(beat_frames, sr=sr, hop_length=HOP_LENGTH)
    phase = max(range(4), key=lambda p: onset[beat_frames[p::4]].sum())
    downbeats = beats[phase::4]
    rhythmic = len(beats) >= 16
    measure = float(np.diff(downbeats).mean()) if rhythmic else 0.0
    starts, length, bars = _candidate_windows(duration, downbeats, measure)

    chroma = librosa.feature.chroma_stft(y=audio, sr=sr, hop_length=HOP_LENGTH)
    if rhythmic:
        boundaries = np.unique(np.r_[0, beat_frames[beat_frames < chroma.shape[1]],
                                     chroma.shape[1]])
    else:
        boundaries = np.arange(chroma.shape[1] + 1)
    if rhythmic:
        chroma = librosa.util.sync(chroma, boundaries, pad=False)
    chroma -= chroma.mean(axis=0, keepdims=True)
    chroma = librosa.util.normalize(chroma, norm=2, axis=0)
    rms = librosa.feature.rms(y=audio, hop_length=HOP_LENGTH)[0]
    frames_per_second = sr / HOP_LENGTH
    sample_count = bars * 4 if bars else 32

    def chroma_excerpt(start):
        if bars:
            left = np.searchsorted(beats, start - 1e-8)
            right = min(left + sample_count, np.searchsorted(beats, start + length))
            indices = np.searchsorted(boundaries[1:], beat_frames[left:right], side="right")
            excerpt = np.zeros((chroma.shape[0], sample_count), dtype=chroma.dtype)
            excerpt[:, :len(indices)] = chroma[:, np.minimum(indices, chroma.shape[1] - 1)]
            return excerpt.ravel()
        times = start + length * np.arange(sample_count) / sample_count
        frames = np.rint(times * frames_per_second).astype(int)
        indices = np.searchsorted(boundaries[1:], frames, side="right")
        return chroma[:, np.minimum(indices, chroma.shape[1] - 1)].ravel()

    def mean_rms(start, end):
        left = round(max(0.0, start) * frames_per_second)
        right = round(end * frames_per_second)
        return float(rms[left:right].mean()) if right > left else 0.0

    vectors = np.stack([chroma_excerpt(start) for start in starts])
    similarities = np.clip(vectors @ vectors.T / sample_count, -1, 1)
    separated = np.abs(starts[:, None] - starts) >= length - 1e-8
    repetition_raw = np.max(np.where(separated, similarities, -np.inf), axis=1)
    repetition = _percentiles(np.where(np.isfinite(repetition_raw), repetition_raw, -1))
    energy = _percentiles([mean_rms(s, s + length) for s in starts])
    contrast = _percentiles([
        mean_rms(s, s + 2) / (mean_rms(s - 2, s) + 1e-6) for s in starts
    ])
    edge = (starts < 10) | (starts + length > duration - 10)
    scores = np.clip(np.round(0.5 * repetition + 0.3 * energy + 0.2 * contrast - 3 * edge, 1), 0, 10)
    chorus, growth, growth_start = _select(
        starts, length, measure if bars else 0.0, scores, contrast, similarities
    )
    growth_vector = chroma_excerpt(growth_start)
    growth_sim = np.clip(vectors @ growth_vector / sample_count, -1, 1)
    similarity_to_selected = np.maximum(similarities[chorus], growth_sim)
    distinct_options = np.flatnonzero(
        separated[chorus] & (np.abs(starts - growth_start) >= length - 1e-8)
    )
    distinct = max(distinct_options, key=lambda i: (
        similarity_to_selected[i] < SIM_PRAG,
        energy[i] if similarity_to_selected[i] < SIM_PRAG else -similarity_to_selected[i],
    ))

    for index, (candidate, start) in enumerate(
        ((chorus, starts[chorus]), (growth, growth_start), (distinct, starts[distinct]))
    ):
        hook_type, label, suggested = HOOK_TYPES[index]
        reason = (
            f"Secțiune repetată, cu repetitivitate {repetition[candidate]:.1f}/10.",
            f"Drop: energia sare brusc, cu contrast {contrast[candidate]:.1f}/10.",
            f"Moment distinct, cu energie {energy[candidate]:.1f}/10.",
        )[index]
        result["hooks"].append({
            "index": index,
            "type": hook_type,
            "label": label,
            "start": round(float(start), 2),
            "end": round(float(start + length), 2),
            "duration": round(length, 2),
            "bars": bars,
            "score": float(scores[candidate]),
            "repetition": round(float(repetition[candidate]), 2),
            "energy": round(float(energy[candidate]), 2),
            "contrast": round(float(contrast[candidate]), 2),
            "reason": reason,
            "suggested": suggested,
            "has_vocals": True,
            "words": [],
        })
    result["beats"] = np.round(beats, 2).tolist()
    result["downbeats"] = np.round(downbeats, 2).tolist()
    result["waveform"] = _waveform(rms)
    return result, [growth_sim[chorus], similarities[chorus, distinct], growth_sim[distinct]]


def find_hooks(mp3_path):
    """Return Hooks, beat timings and track duration for the pipeline."""
    result, _ = _analyse(mp3_path)
    return result


def refine_hooks(hooks, words_by_hook, downbeats):
    """Align clip starts to downbeats and retain complete timed words."""
    edge_tol = 0.05
    refined = []
    for index, hook in enumerate(hooks):
        words = words_by_hook[index] if index < len(words_by_hook) else []
        start = hook["start"]
        end = hook["end"]
        if any(word["start"] < start - edge_tol and start < word["end"] for word in words):
            previous = max((beat for beat in downbeats if beat < start), default=None)
            other_hooks = refined + hooks[index + 1:]
            proposed_end = previous + hook["duration"] if previous is not None else None
            if previous is not None and all(proposed_end <= other["start"] + 1e-8
                                            or previous >= other["end"] - 1e-8 for other in other_hooks):
                start, end = previous, proposed_end
        r_start = round(start, 2)
        r_end = round(end, 2)
        r_duration = round(r_end - r_start, 2)
        selected = []
        for word in words:
            if word["start"] >= r_start - edge_tol and word["end"] <= r_end + edge_tol:
                w_start = round(max(r_start, word["start"]), 2)
                w_end = round(min(r_end, word["end"]), 2)
                if w_end > w_start:
                    selected.append({**word, "start": w_start, "end": w_end})
        refined.append({
            **hook,
            "start": r_start,
            "end": r_end,
            "duration": r_duration,
            "words": selected,
            "has_vocals": len(selected) >= 4,
        })
    return refined


def _check_fixture():
    fixture_path = Path(__file__).resolve().parents[1] / "fake_job.json"
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    hooks = fixture["hooks"]
    words = [hook.get("words", []) for hook in hooks]
    for hook in refine_hooks(hooks, words, fixture["downbeats"]):
        if not all(hook["start"] <= w["start"] <= w["end"] <= hook["end"]
                   for w in hook["words"]):
            raise ValueError(f'Cuvinte în afara intervalului pentru {hook["label"]}.')
        print(f'{hook["label"]}: {len(hook["words"])} cuvinte; voce: {hook["has_vocals"]}')


def _time_label(seconds):
    minutes, remainder = divmod(int(seconds), 60)
    return f"{minutes}:{remainder:02d}"


def _main():
    parser = argparse.ArgumentParser(description="Găsește hook-urile unei piese.")
    parser.add_argument("mp3", type=Path, nargs="?")
    parser.add_argument("--check-refine", action="store_true", help="Verifică versurile din fake_job.json.")
    args = parser.parse_args()
    if args.check_refine:
        _check_fixture()
    if args.mp3 is None:
        if args.check_refine:
            return
        parser.error("Indică o piesă sau folosește --check-refine.")
    started = perf_counter()
    result, similarities = _analyse(args.mp3)
    for hook in result["hooks"]:
        print(
            f'{hook["label"]} {_time_label(hook["start"])}–{_time_label(hook["end"])} '
            f'| Hook Score {hook["score"]:.1f} | repetitivitate {hook["repetition"]:.2f} '
            f'| energie {hook["energy"]:.2f} | contrast {hook["contrast"]:.2f} '
            f'| {hook["reason"]}'
        )
    for pair, similarity in zip(("0–1", "0–2", "1–2"), similarities):
        print(f"Similaritate {pair}: {similarity:.2f}")
    print(f"Analiză: {perf_counter() - started:.2f} s")
    if not result["hooks"]:
        print(f"Piesa e prea scurtă (minimum {MIN_DURATION} de secunde).")
        return
    reference = Path(__file__).resolve().parents[1] / "assets" / "chorus.txt"
    if reference.is_file():
        for entry in reference.read_text(encoding="utf-8").splitlines():
            entry = entry.split("#", 1)[0].strip()
            name, _, stamp = entry.rpartition(" ")
            if name.casefold() == args.mp3.stem.casefold():
                minutes, seconds = map(int, stamp.split(":"))
                difference = result["hooks"][0]["start"] - (minutes * 60 + seconds)
                print(f"Diferență față de refrenul notat: {difference:+.2f} s")
                break


if __name__ == "__main__":
    _main()
