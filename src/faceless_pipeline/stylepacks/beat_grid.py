"""Lay scenes on a music track's beat grid.

Every cut lands on a beat. The last scene ends on the track's final hit and
holds through its ring-out, so the video never ends in silence or mid-phrase.
"""

from __future__ import annotations

from dataclasses import dataclass

from faceless_pipeline.shared_kernel.errors import InvariantViolation


@dataclass(frozen=True)
class SceneSlot:
    index: int
    start: float
    end: float
    beats: int

    @property
    def duration(self) -> float:
        return self.end - self.start


@dataclass(frozen=True)
class BeatGrid:
    bpm: float
    beat_sec: float
    music_start: float
    total_sec: float
    slots: tuple[SceneSlot, ...]

    def slot_at(self, seconds: float) -> SceneSlot:
        for slot in self.slots:
            if slot.start <= seconds < slot.end:
                return slot
        return self.slots[-1]

    def beat_times(self) -> list[float]:
        times: list[float] = []
        cursor = 0.0
        while cursor < self.total_sec:
            times.append(round(cursor, 4))
            cursor += self.beat_sec
        return times


def plan_beat_grid(
    weights: list[float],
    *,
    bpm: float,
    downbeat_sec: float,
    end_hit_sec: float | None,
    track_end_sec: float | None,
    target_sec: float,
    min_beats: int,
    max_beats: int,
    tail_sec: float,
    hits_sec: tuple[float, ...] = (),
    beats_per_bar: int = 4,
    max_total_sec: float | None = None,
) -> BeatGrid:
    """Place one slot per scene.

    ``weights`` are relative scene lengths (for example word counts). The grid
    holds ``min_beats`` to ``max_beats`` beats per scene, starts on a bar line,
    and ends on ``end_hit_sec`` when the track has one. Cuts are nudged onto
    the track's marked hits when a hit is within one beat.
    """

    count = len(weights)
    if count == 0:
        raise InvariantViolation("A beat grid needs at least one scene")
    if bpm <= 0:
        raise InvariantViolation("A beat grid needs a positive tempo")
    beat = 60.0 / bpm
    wanted = max(1, int(round((target_sec - tail_sec) / beat)))
    lowest = count * min_beats
    highest = count * max_beats
    total_beats = min(max(wanted, lowest), highest)
    if max_total_sec is not None:
        ceiling = int((max_total_sec - tail_sec) / beat)
        if ceiling >= lowest:
            total_beats = min(total_beats, ceiling)
    # Round up to a whole bar so the music starts on a bar line.
    remainder = total_beats % beats_per_bar
    if remainder:
        total_beats += beats_per_bar - remainder
        if total_beats > highest:
            total_beats -= beats_per_bar
        if total_beats < lowest:
            total_beats += beats_per_bar
    beats = _allocate(weights, total_beats, min_beats, max_beats)

    if end_hit_sec is not None:
        music_start = end_hit_sec - total_beats * beat
        if music_start < downbeat_sec - 1e-6:
            # The track is too short to end on its hit: start at the top instead.
            music_start = downbeat_sec
    else:
        music_start = downbeat_sec

    boundaries = [0]
    for item in beats:
        boundaries.append(boundaries[-1] + item)
    boundaries = _nudge_to_hits(boundaries, music_start, beat, hits_sec, min_beats, max_beats)
    content_end = boundaries[-1] * beat
    total = content_end + tail_sec
    if track_end_sec is not None:
        total = min(total, max(content_end + 0.2, track_end_sec - music_start))
    slots = []
    for index in range(count):
        start = boundaries[index] * beat
        end = boundaries[index + 1] * beat if index < count - 1 else total
        slots.append(
            SceneSlot(
                index=index, start=round(start, 4), end=round(end, 4), beats=boundaries[index + 1] - boundaries[index]
            )
        )
    return BeatGrid(
        bpm=bpm, beat_sec=beat, music_start=round(music_start, 4), total_sec=round(total, 4), slots=tuple(slots)
    )


def _allocate(weights: list[float], total: int, low: int, high: int) -> list[int]:
    count = len(weights)
    beats = [low] * count
    spare = total - low * count
    safe = [max(float(item), 0.1) for item in weights]
    while spare > 0:
        room = [index for index in range(count) if beats[index] < high]
        if not room:
            break
        pick = max(room, key=lambda index: safe[index] / beats[index])
        beats[pick] += 1
        spare -= 1
    return beats


def _nudge_to_hits(
    boundaries: list[int],
    music_start: float,
    beat: float,
    hits_sec: tuple[float, ...],
    low: int,
    high: int,
) -> list[int]:
    moved = list(boundaries)
    for hit in hits_sec:
        target = (hit - music_start) / beat
        if abs(target - round(target)) > 0.15:
            continue
        target_beat = int(round(target))
        for index in range(1, len(moved) - 1):
            if moved[index] == target_beat:
                break
            if abs(moved[index] - target_beat) == 1:
                before = target_beat - moved[index - 1]
                after = moved[index + 1] - target_beat
                if low <= before <= high and low <= after <= high:
                    moved[index] = target_beat
                break
    return moved
