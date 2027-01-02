from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from faceless_pipeline.evaluation.application.evaluate_cut import EvaluateCut
from faceless_pipeline.evaluation.domain.model import EvaluationReport


class EvaluationMedia(Protocol):
    def sample(self, video_path: Path, destination: Path) -> list[Path]: ...

    def voice_duration(self, path: Path) -> float: ...


@dataclass(frozen=True)
class DestinationEvaluationInput:
    run_id: str
    channel: str
    style_id: str
    video_path: Path
    script_payload: dict
    pack: dict
    palette: dict
    style: dict
    spec: dict
    rubric: dict
    reference: dict
    destination_dir: Path
    dry_run: bool


class EvaluateDestination:
    def __init__(self, cut: EvaluateCut, media: EvaluationMedia) -> None:
        self.cut = cut
        self.media = media

    def execute(self, data: DestinationEvaluationInput) -> EvaluationReport:
        frames = self.media.sample(data.video_path, data.destination_dir / "frames")
        return self.cut.execute(
            run_id=data.run_id,
            channel=data.channel,
            style_id=data.style_id,
            video_path=data.video_path,
            script_payload=data.script_payload,
            scenes=list(data.pack.get("scenes") or []),
            palette=data.palette,
            style=data.style,
            spec=data.spec,
            rubric=data.rubric,
            reference=data.reference,
            captions=caption_cues(Path(data.pack["captions_path"])),
            voice_duration=self.media.voice_duration(Path(data.pack["voiceover_path"])),
            frame_paths=frames,
            destination_dir=data.destination_dir,
            dry_run=data.dry_run,
        )


def caption_cues(path: Path) -> list[dict]:
    if not path.exists():
        return []
    cues: list[dict] = []
    blocks = path.read_text(encoding="utf-8").strip().split("\n\n")
    for block in blocks:
        lines = [line for line in block.splitlines() if line.strip()]
        timing = next((line for line in lines if "-->" in line), "")
        if not timing:
            continue
        start_raw, end_raw = [part.strip() for part in timing.split("-->")]
        cues.append({"start": _srt_seconds(start_raw), "end": _srt_seconds(end_raw)})
    return cues


def _srt_seconds(value: str) -> float:
    hours, minutes, rest = value.replace(",", ".").split(":")
    return int(hours) * 3600 + int(minutes) * 60 + float(rest)
