"""Decides what the destinations of one run may share.

Everything here compares inputs. Nothing is shared because it looks similar.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from faceless_pipeline.assets.application.acl import AssetScriptView
from faceless_pipeline.assets.domain.model import BrollClip, BrollLibrary, VisualNeed, Voiceover
from faceless_pipeline.config.schemas import VoiceConfig
from faceless_pipeline.shared_kernel.media import Duration, FrameSize

PACK = "pack.json"
# A clip from before this run, or one only matched by its tags, has no exact shot.
ANY_SHOT = ""


def digest_of(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode("utf-8")).hexdigest()


def file_sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def shot_digest(need: VisualNeed, frame: FrameSize) -> str:
    return digest_of([asdict(need), frame.width, frame.height])


@dataclass(frozen=True, slots=True)
class PackInputs:
    """Everything one destination's asset pack is made from."""

    script: AssetScriptView
    voice: VoiceConfig
    # Voice providers in planned order, with the digest of a local model.
    speech: tuple[tuple[str, str | None], ...]
    target_length_sec: float
    frame: FrameSize
    # What all destinations of the run have in common, such as style and palette.
    common: dict[str, Any]
    # A new attempt asks for new assets on purpose.
    attempt: str = ""

    @property
    def voice_sha256(self) -> str:
        return digest_of(
            [self.attempt, self.script.spoken_text, self.voice.model_dump(mode="json"), self.speech,
             self.target_length_sec]
        )

    @property
    def sha256(self) -> str:
        return digest_of([self.voice_sha256, self.script.beats, self.frame.width, self.frame.height, self.common])


class RunAssets:
    """The finished packs of one run and the shots its clips were made for."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.record = root / "clips.json"
        self.shots: dict[str, list[str]] = {}
        if self.record.exists():
            self.shots = json.loads(self.record.read_text(encoding="utf-8"))
        self.finished: list[dict[str, Any]] = []

    def saved_pack(self, folder: Path, inputs: PackInputs) -> dict[str, Any] | None:
        """A pack from before a restart, if it has the same inputs and none of its files changed."""
        try:
            pack = json.loads((folder / PACK).read_text(encoding="utf-8"))
            matches = pack["inputs_sha256"] == inputs.sha256
            intact = matches and all(file_sha256(Path(name)) == sha for name, sha in pack["files"].items())
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None
        return pack if intact else None

    def voiceover(self, inputs: PackInputs, destination: Path) -> Voiceover | None:
        """A copy of another destination's recording of the same words in the same voice."""
        for pack in self.finished:
            made = pack.get("voiceover") or {}
            if made.get("inputs_sha256") != inputs.voice_sha256:
                continue
            shutil.copyfile(pack["voiceover_path"], destination)
            if pack["alignment_path"]:
                shutil.copyfile(pack["alignment_path"], destination.with_suffix(".words.json"))
            return Voiceover(destination, Duration(made["duration_sec"]), made["provider"], made["voice_id"])
        return None

    def same_shot(self, library: BrollLibrary, shot: str, used: set[str]) -> BrollClip | None:
        return next(
            (clip for clip in library.clips if clip.clip_id not in used and shot in self.shots.get(clip.clip_id, [])),
            None,
        )

    def reusable(self, library: BrollLibrary, shot: str) -> BrollLibrary:
        """Leaves out clips this run made for a different shot. They may show other words or end too early."""
        return BrollLibrary(
            [
                clip
                for clip in library.clips
                if clip.clip_id not in self.shots or {shot, ANY_SHOT} & set(self.shots[clip.clip_id])
            ]
        )

    def collides(self, clip: BrollClip, library: BrollLibrary) -> bool:
        """Whether storing this clip would replace a different one that a pack of this run uses."""
        stored = next((item for item in library.clips if item.clip_id == clip.clip_id), None)
        return (
            clip.clip_id in self.shots
            and stored is not None
            and stored.path.exists()
            and file_sha256(stored.path) != file_sha256(clip.path)
        )

    def remember_shots(self, shots: dict[str, str]) -> None:
        for clip_id, shot in shots.items():
            known = self.shots.setdefault(clip_id, [])
            if shot not in known:
                known.append(shot)
        self.root.mkdir(parents=True, exist_ok=True)
        temporary = self.record.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(self.shots, indent=2) + "\n", encoding="utf-8")
        temporary.replace(self.record)
