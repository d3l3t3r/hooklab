"""Section estimates from timed transcription and recurring lyric lines."""

from difflib import SequenceMatcher
import re
import unicodedata


def _tokens(text):
    normalized = unicodedata.normalize("NFKD", text.casefold())
    return re.findall(r"[^\W\d_]+", "".join(c for c in normalized if not unicodedata.combining(c)))


def _lines(words):
    lines = []
    for word in words:
        if (not lines or len(lines[-1]) >= 9 or word["start"] - lines[-1][-1]["end"] > 0.85
                or (len(lines[-1]) >= 4 and lines[-1][-1]["word"].endswith((".", "!", "?")))):
            lines.append([])
        lines[-1].append(word)
    return lines


def estimate_sections(words, review, duration):
    """Create editable estimates. A repeated line is evidence for a refrain."""
    lines = _lines(words)
    tokens = [_tokens(" ".join(w["word"] for w in line)) for line in lines]
    repeated = set()
    previous_by_word = {}
    for i, current in enumerate(tokens):
        if len(current) < 3:
            continue
        distinctive = {token for token in current if len(token) >= 3}
        candidates = set().union(*(previous_by_word.get(word, ()) for word in distinctive))
        for earlier in candidates:
            if lines[i][0]["start"] - lines[earlier][0]["start"] < 12:
                continue
            if SequenceMatcher(None, tokens[earlier], current, autojunk=False).ratio() >= 0.8:
                repeated.update((earlier, i))
        for word in distinctive:
            previous_by_word.setdefault(word, []).append(i)

    sections = []
    if not lines:
        sections.append({"label": "Piesă · verifică versurile", "start": 0.0, "end": duration, "words": []})
    for i, line in enumerate(lines):
        start, end = line[0]["start"], line[-1]["end"]
        label = "Refren" if i in repeated else "Strofă"
        previous = sections[-1] if sections else None
        if not previous and start >= 2:
            sections.append({"label": "Intro", "start": 0.0, "end": start, "words": []})
        elif previous and start - previous["end"] >= 5:
            sections.append({"label": "Pauză", "start": previous["end"], "end": start, "words": []})
        elif previous and (start < previous["end"] or
                           (previous["label"] == label and end - previous["start"] <= 45)):
            previous["end"] = max(end, previous["end"])
            previous["words"].extend(line)
            continue
        start = sections[-1]["end"] if sections else 0.0
        sections.append({"label": label, "start": start, "end": max(end, start), "words": list(line)})
    if sections[-1]["end"] < duration:
        if duration - sections[-1]["end"] >= 4:
            sections.append({"label": "Final", "start": sections[-1]["end"], "end": duration, "words": []})
        else:
            sections[-1]["end"] = duration

    for index, section in enumerate(sections):
        section.update(id=f"s{index + 1}", estimated=True,
                       review=clip_review(review, section["start"], section["end"]))
    return sections


def clip_review(review, start, end):
    if end <= start:
        return []
    clipped = []
    for interval in review:
        if interval["start"] >= end or interval["end"] <= start:
            continue
        left, right = max(interval["start"], start), min(interval["end"], end)
        record = {"start": left, "end": right}
        if interval.get("suggestion") and left == interval["start"] and right == interval["end"]:
            record["suggestion"] = interval["suggestion"]
        clipped.append(record)
    return clipped


def unresolved_review(review, words):
    remaining = []
    for interval in review:
        cursor = interval["start"]
        end = interval["end"]
        if interval.get("suggestion") and not any(word["start"] < end and word["end"] > cursor for word in words):
            remaining.append(dict(interval))
            continue
        for word in words:
            if word["end"] <= cursor:
                continue
            if word["start"] >= end:
                break
            if word["start"] - cursor >= 0.15:
                remaining.append({"start": cursor, "end": word["start"]})
            cursor = min(end, word["end"])
        if end - cursor >= 0.15:
            remaining.append({"start": cursor, "end": end})
    return remaining
