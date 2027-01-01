from __future__ import annotations

import json
import shutil
from pathlib import Path

from faceless_pipeline.assets.domain.model import BrollClip, BrollLibrary
from faceless_pipeline.shared_kernel.media import Duration, FrameSize


class FilesystemBrollLibrary:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.clips_dir = root / "clips"
        self.index_path = root / "index.json"
        self.clips_dir.mkdir(parents=True, exist_ok=True)

    def load(self) -> BrollLibrary:
        if not self.index_path.exists():
            return BrollLibrary()
        payload = json.loads(self.index_path.read_text(encoding="utf-8"))
        clips = []
        for item in payload.get("clips", []):
            path = Path(item["path"])
            if not path.is_absolute():
                path = self.root / path
            if not path.exists():
                continue
            clips.append(
                BrollClip(
                    clip_id=item["clip_id"],
                    path=path,
                    tags=tuple(item.get("tags") or []),
                    duration=Duration(float(item["duration_sec"])),
                    frame=FrameSize(int(item.get("width", 1080)), int(item.get("height", 1920))),
                    source=item.get("source", "library"),
                    niche=item.get("niche"),
                    realistic_ai=bool(item.get("realistic_ai", False)),
                )
            )
        return BrollLibrary(clips=clips)

    def save(self, library: BrollLibrary) -> None:
        payload = {
            "schema_version": "1.0",
            "clips": [
                {
                    "clip_id": clip.clip_id,
                    "path": _relative(clip.path, self.root),
                    "tags": list(clip.tags),
                    "duration_sec": clip.duration.seconds,
                    "width": clip.frame.width,
                    "height": clip.frame.height,
                    "source": clip.source,
                    "niche": clip.niche,
                    "realistic_ai": clip.realistic_ai,
                }
                for clip in library.clips
            ],
        }
        self.index_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    def ingest_file(self, source: Path, clip: BrollClip) -> BrollClip:
        suffix = source.suffix or ".mp4"
        destination = self.clips_dir / f"{clip.clip_id}{suffix}"
        if source.resolve() != destination.resolve():
            shutil.copy2(source, destination)
            # A style pack's cutout travels with its clip so later videos can reuse it.
            sidecar = source.with_suffix(".cutout.png")
            if sidecar.exists():
                shutil.copy2(sidecar, destination.with_suffix(".cutout.png"))
        return BrollClip(
            clip_id=clip.clip_id,
            path=destination,
            tags=clip.tags,
            duration=clip.duration,
            frame=clip.frame,
            source=clip.source,
            niche=clip.niche,
            realistic_ai=clip.realistic_ai,
            line_match_score=clip.line_match_score,
        )


def _relative(path: Path, root: Path) -> str:
    try:
        return str(path.resolve().relative_to(root.resolve()))
    except ValueError:
        return str(path)
