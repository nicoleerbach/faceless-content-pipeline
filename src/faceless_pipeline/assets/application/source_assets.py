from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from faceless_pipeline.assets.application.acl import AssetScriptView
from faceless_pipeline.assets.application.sharing import (
    ANY_SHOT,
    PACK,
    PackInputs,
    RunAssets,
    file_sha256,
    shot_digest,
)
from faceless_pipeline.assets.domain.model import AssetPack, CaptionCue, VisualNeed
from faceless_pipeline.assets.domain.ports import (
    BrollLibraryRepository,
    MusicCatalog,
    SpeechSynthesizer,
    VisualProvider,
)
from faceless_pipeline.assets.domain.services import LibraryFirstMatcher
from faceless_pipeline.config.schemas import PlatformSpec, StyleConfig, VoiceConfig
from faceless_pipeline.shared_kernel.errors import ProvidersFailed
from faceless_pipeline.shared_kernel.media import Duration, FrameSize
from faceless_pipeline.shared_kernel.safe_errors import safe_detail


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
        recent_counts: dict[str, int] | None = None,
        max_across_recent: int = 2,
        min_line_match: float = 0.34,
        visual_mode: str = "broll",
        art_direction: str = "",
        cost_budget=None,
        palette: dict[str, str] | None = None,
        inputs: PackInputs | None = None,
        shared: RunAssets | None = None,
    ) -> AssetPack:
        """One destination's pack. `inputs` and `shared` let it take what the run made from the same inputs."""
        shared = shared or RunAssets(work_dir)
        work_dir.mkdir(parents=True, exist_ok=True)
        clips_dir = work_dir / "clips"
        clips_dir.mkdir(exist_ok=True)

        speaker = synthesizer or self.synthesizer
        voice_path = work_dir / "voiceover.wav"
        alignment_path = voice_path.with_suffix(".words.json")
        # Not every voice writes word timings, and those of an earlier recording would be wrong.
        alignment_path.unlink(missing_ok=True)
        voiceover = shared.voiceover(inputs, voice_path) if inputs else None
        voiceover = voiceover or speaker.synthesize(
            text=script.spoken_text,
            voice_id=voice.provider_voice_id,
            destination=voice_path,
            target_duration=target_length,
        )
        captions = _captions_from_beats(script.beats, voiceover.duration.seconds)
        captions_path = work_dir / "captions.srt"
        captions_path.write_text(_to_srt(captions), encoding="utf-8")
        title_card_windows = _title_card_windows(script.beats, voiceover.duration.seconds)

        library = self.library_repo.load()
        frame = FrameSize(spec.width, spec.height)
        queries = script.visual_queries or ["abstract background"]
        per_clip = Duration(max(style.pacing.clip_min_sec, voiceover.duration.seconds / max(len(queries), 1)))
        pack = AssetPack(voiceover=voiceover, captions=captions)
        used: set[str] = set()
        used_counts: dict[str, int] = {}
        shots: dict[str, str] = {}
        line_scores: list[float] = []
        beats = script.beats or [{"visual_query": query, "text": query} for query in queries]

        for index, beat in enumerate(beats):
            query = str(beat.get("visual_query") or beat.get("text") or "abstract background")
            overlay = str(beat.get("text") or query)
            shot_kind = str(beat.get("shot_kind") or "object")
            if beat.get("role") == "title_card":
                shot_kind = "title_card"
            need = VisualNeed(
                query=query,
                duration=per_clip,
                tags=tuple(query.split()),
                overlay_text=overlay if visual_mode in {"labeled_diagram", "cinematic"} else "",
                visual_prompt=str(beat.get("visual_prompt") or query),
                shot_kind=shot_kind,
                art_direction=art_direction,
            )
            shot = shot_digest(need, frame)
            same = shared.same_shot(library, shot, used)
            reused = same or self.matcher.choose(
                shared.reusable(library, shot),
                need,
                threshold=reuse_threshold,
                already_used=used,
                max_reuse=max_reuse,
                recent_counts=recent_counts,
                max_across_recent=max_across_recent,
                min_line_match=min_line_match,
                used_counts=used_counts,
            )
            clip = reused
            if clip is None:
                clip = self._acquire_new(
                    need,
                    clips_dir,
                    frame,
                    fallback_chain,
                    index,
                    blocked_ids={
                        clip_id
                        for clip_id, count in (recent_counts or {}).items()
                        if count >= max_across_recent
                    }
                    | used,
                )
                if shared.collides(clip, library):
                    clip = replace(clip, clip_id=f"{clip.clip_id}-{file_sha256(clip.path)[:8]}")
                stored = self.library_repo.ingest_file(clip.path, clip)
                library.ingest(stored)
                pack.generated_clip_ids.append(stored.clip_id)
                clip = stored
            else:
                pack.reused_clip_ids.append(clip.clip_id)
            exact = same is not None or clip.clip_id in pack.generated_clip_ids
            shots[clip.clip_id] = shot if exact else ANY_SHOT
            used.add(clip.clip_id)
            used_counts[clip.clip_id] = used_counts.get(clip.clip_id, 0) + 1
            score = clip.matches(need) if clip.source != "diagram" else 1.0
            generated = {
                "procedural",
                "diagram",
                "cinematic_placeholder",
                "ken_burns",
                "higgsfield",
                "grok_imagine",
            }
            if exact and clip.source in generated:
                score = max(score, min_line_match)
            line_scores.append(score)
            pack.clips.append(replace(clip, line_match_score=score))

        pack.music = self.music.bed_for(
            style_id=style.display_name,
            destination=work_dir / "music.wav",
            duration=voiceover.duration,
            volume=style.music.volume if style.music.enabled else 0.0,
        )
        pack.ensure_complete()
        files = [voiceover.path, captions_path, *(clip.path for clip in pack.clips)]
        if alignment_path.exists():
            files.append(alignment_path)
        if pack.music and pack.music.path:
            files.append(pack.music.path)
        manifest = {
            "inputs_sha256": inputs.sha256 if inputs else None,
            "files": {str(path): file_sha256(path) for path in files},
            "voiceover": {
                "inputs_sha256": inputs.voice_sha256 if inputs else None,
                "duration_sec": voiceover.duration.seconds,
                "provider": voiceover.provider,
                "voice_id": voiceover.voice_id,
            },
            "voiceover_path": str(voiceover.path),
            "captions_path": str(captions_path),
            "alignment_path": str(alignment_path) if alignment_path.exists() else None,
            "title_card_windows": title_card_windows,
            "palette": palette or {},
            "scenes": _scenes_from_beats(beats, pack.clips),
            "music_path": str(pack.music.path) if pack.music and pack.music.path else None,
            "clips": [
                {
                    "clip_id": clip.clip_id,
                    "path": str(clip.path),
                    "source": clip.source,
                    "tags": list(clip.tags),
                    "duration_sec": clip.duration.seconds,
                    "realistic_ai": clip.realistic_ai,
                    "line_match_score": clip.line_match_score,
                    "shot_kind": str(beats[index].get("shot_kind") or "object")
                    if index < len(beats)
                    else "object",
                    "role": str(beats[index].get("role") or "") if index < len(beats) else "",
                }
                for index, clip in enumerate(pack.clips)
            ],
            "reused_clip_ids": pack.reused_clip_ids,
            "generated_clip_ids": pack.generated_clip_ids,
            "line_match_scores": line_scores,
            "niche": niche_id,
            "cost": {
                "spent_usd": getattr(cost_budget, "spent_usd", 0.0),
                "cap_usd": getattr(cost_budget, "cap_usd", None),
                "entries": getattr(cost_budget, "entries", []),
            },
        }
        # In this order, a stop in between never leaves a clip in the library whose shot is unknown.
        shared.remember_shots(shots)
        temporary = work_dir / f"{PACK}.tmp"
        temporary.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        temporary.replace(work_dir / PACK)
        self.library_repo.save(library)
        return pack

    def _acquire_new(
        self,
        need: VisualNeed,
        clips_dir: Path,
        frame: FrameSize,
        fallback_chain: list[str],
        index: int,
        blocked_ids: set[str] | None = None,
    ):
        errors: list[str] = []
        blocked_ids = blocked_ids or set()
        for name in fallback_chain:
            if name == "library":
                continue
            provider = self.providers.get(name)
            if provider is None:
                continue
            try:
                clip = provider.acquire(need, clips_dir, frame)
            except Exception as exc:  # noqa: BLE001 - fallback chain must continue
                if not getattr(exc, "retryable", True):
                    raise
                errors.append(f"{name}: {safe_detail(exc)}")
                continue
            if clip is None:
                continue
            if clip.clip_id in blocked_ids:
                variant = VisualNeed(
                    query=f"{need.query} variant {index}",
                    duration=need.duration,
                    tags=need.tags,
                    overlay_text=need.overlay_text,
                )
                clip = provider.acquire(variant, clips_dir, frame)
            if clip is not None and clip.clip_id not in blocked_ids:
                return clip
        raise ProvidersFailed(f"No visual provider could satisfy '{need.query}': {errors}")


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


def _scenes_from_beats(beats: list[dict], clips: list) -> list[dict]:
    scenes = []
    for index, beat in enumerate(beats):
        clip = clips[index] if index < len(clips) else None
        hero_path = ""
        context_path = ""
        if clip is not None:
            stem = Path(clip.path).stem
            digest = stem.split("_")[-1]
            hero = Path(clip.path).with_name(f"hero_{digest}.png")
            context = Path(clip.path).with_name(f"context_{digest}.png")
            hero_path = str(hero) if hero.exists() else ""
            context_path = str(context) if context.exists() else ""
        scenes.append(
            {
                "role": beat.get("role"),
                "text": beat.get("text"),
                "background": beat.get("background") or "white",
                "hero_object": beat.get("hero_object") or beat.get("visual_query") or "object",
                "context_prompt": beat.get("context_prompt") or beat.get("visual_prompt") or "",
                "graphic": beat.get("graphic") or "none",
                "impact_word": beat.get("impact_word") or "",
                "motion": beat.get("motion") or "pop",
                "text_chunks": list(beat.get("text_chunks") or []),
                "counter_value": beat.get("counter_value"),
                "layout": beat.get("layout") or "context_hero",
                "hero_path": hero_path,
                "context_path": context_path,
                "clip_path": str(clip.path) if clip is not None else "",
                "hero_source": clip.source if clip is not None else "",
            }
        )
    return scenes


def _title_card_windows(beats: list[dict], duration: float) -> list[list[float]]:
    spoken = [beat for beat in beats if str(beat.get("text", "")).strip()]
    if not spoken:
        return []
    slot = duration / len(spoken)
    windows = []
    for index, beat in enumerate(spoken):
        if beat.get("role") == "title_card" or beat.get("shot_kind") == "title_card":
            windows.append([index * slot, min(duration, (index + 1) * slot)])
    return windows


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
