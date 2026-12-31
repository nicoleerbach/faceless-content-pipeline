from __future__ import annotations

import json
from pathlib import Path

from faceless_pipeline.assets.application.acl import AssetScriptView
from faceless_pipeline.assets.domain.model import AssetPack, CaptionCue, VisualNeed
from faceless_pipeline.assets.domain.ports import (
    BrollLibraryRepository,
    MusicCatalog,
    SpeechSynthesizer,
    VisualProvider,
)
from faceless_pipeline.assets.domain.services import LibraryFirstMatcher
from faceless_pipeline.config.schemas import PlatformSpec, StyleConfig, VoiceConfig
from faceless_pipeline.shared_kernel.media import Duration, FrameSize


class SourceAssets:
    def __init__(
        self,
        library_repo: BrollLibraryRepository,
        synthesizer: SpeechSynthesizer,
        providers: dict[str, VisualProvider],
        music: MusicCatalog,
        matcher: LibraryFirstMatcher | None = None,
    ) -> None:
        self.library_repo = library_repo
        self.synthesizer = synthesizer
        self.providers = providers
        self.music = music
        self.matcher = matcher or LibraryFirstMatcher()

    def execute(
        self,
        *,
        script: AssetScriptView,
        voice: VoiceConfig,
        style: StyleConfig,
        spec: PlatformSpec,
        fallback_chain: list[str],
        reuse_threshold: float,
        max_reuse: int,
        target_length: Duration,
        work_dir: Path,
        niche_id: str,
        synthesizer: SpeechSynthesizer | None = None,
    ) -> AssetPack:
        work_dir.mkdir(parents=True, exist_ok=True)
        clips_dir = work_dir / "clips"
        clips_dir.mkdir(exist_ok=True)

        speaker = synthesizer or self.synthesizer
        voiceover = speaker.synthesize(
            text=script.spoken_text,
            voice_id=voice.provider_voice_id,
            destination=work_dir / "voiceover.wav",
            target_duration=target_length,
        )
        captions = _captions_from_beats(script.beats, voiceover.duration.seconds)
        captions_path = work_dir / "captions.srt"
        captions_path.write_text(_to_srt(captions), encoding="utf-8")

        library = self.library_repo.load()
        frame = FrameSize(spec.width, spec.height)
        queries = script.visual_queries or ["abstract background"]
        per_clip = Duration(max(style.pacing.clip_min_sec, voiceover.duration.seconds / max(len(queries), 1)))
        pack = AssetPack(voiceover=voiceover, captions=captions)
        used: set[str] = set()

        for index, query in enumerate(queries):
            need = VisualNeed(query=query, duration=per_clip, tags=tuple(query.split()))
            reused = self.matcher.choose(
                library,
                need,
                threshold=reuse_threshold,
                already_used=used,
                max_reuse=max_reuse,
            )
            clip = reused
            if clip is None:
                clip = self._acquire_new(need, clips_dir, frame, fallback_chain, index)
                stored = self.library_repo.ingest_file(clip.path, clip)
                library.ingest(stored)
                pack.generated_clip_ids.append(stored.clip_id)
                clip = stored
            else:
                pack.reused_clip_ids.append(clip.clip_id)
            used.add(clip.clip_id)
            pack.clips.append(clip)

        pack.music = self.music.bed_for(
            style_id=style.display_name,
            destination=work_dir / "music.wav",
            duration=voiceover.duration,
            volume=style.music.volume if style.music.enabled else 0.0,
        )
        pack.ensure_complete()
        self.library_repo.save(library)
        manifest = {
            "voiceover_path": str(voiceover.path),
            "captions_path": str(captions_path),
            "music_path": str(pack.music.path) if pack.music and pack.music.path else None,
            "clips": [
                {
                    "clip_id": clip.clip_id,
                    "path": str(clip.path),
                    "source": clip.source,
                    "tags": list(clip.tags),
                    "duration_sec": clip.duration.seconds,
                }
                for clip in pack.clips
            ],
            "reused_clip_ids": pack.reused_clip_ids,
            "generated_clip_ids": pack.generated_clip_ids,
            "niche": niche_id,
        }
        (work_dir / "pack.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        return pack

    def _acquire_new(
        self,
        need: VisualNeed,
        clips_dir: Path,
        frame: FrameSize,
        fallback_chain: list[str],
        index: int,
    ):
        errors: list[str] = []
        for name in fallback_chain:
            if name == "library":
                continue
            provider = self.providers.get(name)
            if provider is None:
                continue
            try:
                clip = provider.acquire(need, clips_dir, frame)
            except Exception as exc:  # noqa: BLE001 - fallback chain must continue
                errors.append(f"{name}: {exc}")
                continue
            if clip is not None:
                return clip
        raise RuntimeError(f"No visual provider could satisfy '{need.query}': {errors}")


def _captions_from_beats(beats: list[dict], duration: float) -> list[CaptionCue]:
    texts = [str(beat.get("text", "")).strip() for beat in beats if str(beat.get("text", "")).strip()]
    if not texts:
        texts = [" "]
    slot = duration / len(texts)
    cues: list[CaptionCue] = []
    cursor = 0.0
    for text in texts:
        end = min(duration, cursor + slot)
        cues.append(CaptionCue(start=cursor, end=end, text=text))
        cursor = end
    return cues


def _to_srt(cues: list[CaptionCue]) -> str:
    blocks = []
    for index, cue in enumerate(cues, start=1):
        blocks.append(
            f"{index}\n{_ts(cue.start)} --> {_ts(cue.end)}\n{cue.text}\n"
        )
    return "\n".join(blocks)


def _ts(seconds: float) -> str:
    millis = int(round(seconds * 1000))
    hours, rem = divmod(millis, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"
