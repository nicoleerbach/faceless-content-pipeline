"""Forged Story kinetic captions: phrase reveals, one accent keyword, no flicker."""

from __future__ import annotations

import json
import re
from pathlib import Path

STOPWORDS = {
    "a",
    "an",
    "the",
    "and",
    "or",
    "of",
    "to",
    "in",
    "on",
    "for",
    "this",
    "that",
    "it",
    "is",
    "as",
    "at",
    "by",
    "with",
    "from",
    "now",
    "then",
    "one",
}


def hex_to_ass(color: str) -> str:
    raw = color.strip().lstrip("#")
    if len(raw) != 6:
        return "&H00FFFFFF"
    red, green, blue = raw[0:2], raw[2:4], raw[4:6]
    return f"&H00{blue}{green}{red}".upper()


def load_alignment(path: Path | None) -> list[dict]:
    if path is None or not path.exists():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    words = payload.get("words") if isinstance(payload, dict) else payload
    if not isinstance(words, list):
        return []
    cleaned = []
    for item in words:
        text = str(item.get("text", "")).strip()
        if not text:
            continue
        cleaned.append(
            {
                "text": text,
                "start": float(item.get("start", 0.0)),
                "end": float(item.get("end", 0.0)),
            }
        )
    return cleaned


def write_kinetic_ass(
    *,
    destination: Path,
    width: int,
    height: int,
    font_name: str,
    font_size: int,
    margin_v: int,
    spacing: float,
    primary: str,
    outline: str,
    accent_hex: str,
    text_hex: str,
    cues: list[tuple[float, float, str]],
    alignment: list[dict] | None = None,
    hidden_windows: list[tuple[float, float]] | None = None,
) -> None:
    accent = hex_to_ass(accent_hex)
    offwhite = hex_to_ass(text_hex) if text_hex else primary
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, \
Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, \
Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Story,{font_name},{font_size},{offwhite},{offwhite},{outline},&H64000000,0,0,0,0,100,\
100,{spacing:.1f},0,1,2,0,2,80,80,{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: list[str] = []
    phrases = _phrases_from_alignment(alignment or []) or _phrases_from_cues(cues)
    hidden = hidden_windows or []
    baseline = height - margin_v
    x = width // 2
    for start, end, words in phrases:
        if _hidden(start, end, hidden):
            continue
        duration = max(end - start, 0.35)
        keyword_index = _keyword_index([word["text"] for word in words])
        body = _phrase_body(words, start, duration, keyword_index, accent, offwhite)
        rise = (
            f"{{\\an2\\move({x},{baseline + 18},{x},{baseline},0,160)"
            f"\\fad(110,90)\\blur2\\t(0,160,\\blur0)}}"
        )
        events.append(f"Dialogue: 0,{_ass_ts(start)},{_ass_ts(end)},Story,,0,0,0,,{rise}{body}")
    destination.write_text(header + "\n".join(events) + "\n", encoding="utf-8")


def parse_srt(raw: str) -> list[tuple[float, float, str]]:
    blocks = [block.strip() for block in raw.split("\n\n") if block.strip()]
    cues = []
    for block in blocks:
        lines = block.splitlines()
        if len(lines) < 3:
            continue
        start_raw, end_raw = [part.strip() for part in lines[1].split("-->")]
        cues.append((_srt_seconds(start_raw), _srt_seconds(end_raw), " ".join(lines[2:])))
    return cues


def _phrases_from_alignment(words: list[dict]) -> list[tuple[float, float, list[dict]]]:
    if not words:
        return []
    phrases: list[tuple[float, float, list[dict]]] = []
    bucket: list[dict] = []
    for word in words:
        bucket.append(word)
        if len(bucket) >= 4 or str(word["text"]).endswith((".", "?", "!")):
            phrases.append((bucket[0]["start"], max(bucket[-1]["end"], bucket[0]["start"] + 0.35), bucket))
            bucket = []
    if bucket:
        phrases.append((bucket[0]["start"], max(bucket[-1]["end"], bucket[0]["start"] + 0.35), bucket))
    return phrases


def _phrases_from_cues(cues: list[tuple[float, float, str]]) -> list[tuple[float, float, list[dict]]]:
    phrases: list[tuple[float, float, list[dict]]] = []
    for start, end, text in cues:
        tokens = [token for token in text.split() if token]
        if not tokens:
            continue
        groups = [tokens[index : index + 4] for index in range(0, len(tokens), 4)]
        slot = max((end - start) / max(len(groups), 1), 0.35)
        cursor = start
        for index, group in enumerate(groups):
            phrase_end = end if index == len(groups) - 1 else min(end, cursor + slot)
            word_slot = max((phrase_end - cursor) / max(len(group), 1), 0.08)
            words = []
            word_cursor = cursor
            for token in group:
                words.append({"text": token, "start": word_cursor, "end": word_cursor + word_slot})
                word_cursor += word_slot
            phrases.append((cursor, phrase_end, words))
            cursor = phrase_end
    return phrases


def _phrase_body(
    words: list[dict],
    phrase_start: float,
    duration: float,
    keyword_index: int,
    accent: str,
    offwhite: str,
) -> str:
    parts = []
    for index, word in enumerate(words):
        local_start = max(0, int(round((word["start"] - phrase_start) * 1000)))
        local_end = min(int(duration * 1000), local_start + 120)
        color = accent if index == keyword_index else offwhite
        safe = _escape_ass(word["text"])
        parts.append(
            f"{{\\c{color}&\\alpha&HFF&\\t({local_start},{local_end},\\alpha&H00&)}}{safe}"
        )
    return " ".join(parts)


def _keyword_index(words: list[str]) -> int:
    ranked = []
    for index, word in enumerate(words):
        token = re.sub(r"[^A-Za-z0-9]", "", word).lower()
        if not token or token in STOPWORDS:
            continue
        ranked.append((len(token), index))
    if not ranked:
        return max(len(words) - 1, 0)
    ranked.sort(reverse=True)
    return ranked[0][1]


def _hidden(start: float, end: float, windows: list[tuple[float, float]]) -> bool:
    mid = (start + end) / 2
    return any(window_start <= mid <= window_end for window_start, window_end in windows)


def _escape_ass(text: str) -> str:
    return text.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}")


def _srt_seconds(stamp: str) -> float:
    hours, minutes, rest = stamp.replace(",", ".").split(":")
    return int(hours) * 3600 + int(minutes) * 60 + float(rest)


def _ass_ts(seconds: float) -> str:
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = seconds % 60
    return f"{hours}:{minutes:02d}:{secs:05.2f}"
