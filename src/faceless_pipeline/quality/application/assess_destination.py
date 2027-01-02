from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from faceless_pipeline.config.schemas import PlatformSpec, QualityConfig
from faceless_pipeline.quality.application.assess_reference import AssessReference, ReferenceQualityInput
from faceless_pipeline.quality.domain.model import GateResult, SourceCitation
from faceless_pipeline.quality.domain.ports import (
    ClipUsage,
    QualityFrames,
    ScriptArchive,
    TextSimilarity,
    VisionReviewer,
)
from faceless_pipeline.quality.domain.services import (
    DisclosurePolicy,
    FactSupportPolicy,
    NoveltyPolicy,
    StoryStructurePolicy,
    VisualVarietyPolicy,
)
from faceless_pipeline.quality.domain.visual_gates import SubjectRealismPolicy, TextLayoutPolicy, VisionReviewPolicy


@dataclass(frozen=True)
class DestinationQualityInput:
    script_payload: dict
    pack: dict
    reference: dict
    transcript: str
    sources: list[SourceCitation]
    quality: QualityConfig
    spec: PlatformSpec
    edit_template: str
    dry_run: bool
    topic_title: str
    video_path: Path
    duration_sec: float
    frames_dir: Path
    reviews: list[dict] | None = None


@dataclass(frozen=True)
class DestinationQualityResult:
    results: list[GateResult]
    contains_synthetic_media: bool
    reviews: list[dict] | None


class AssessDestination:
    def __init__(
        self,
        *,
        frames: QualityFrames,
        similarity: TextSimilarity,
        archive: ScriptArchive,
        vision: VisionReviewer | None,
        reference: AssessReference,
        clip_usage: ClipUsage,
    ) -> None:
        self.frames = frames
        self.similarity = similarity
        self.archive = archive
        self.vision = vision
        self.reference = reference
        self.clip_usage = clip_usage

    def execute(self, data: DestinationQualityInput) -> DestinationQualityResult:
        script_checks = self._script_checks(data)
        visual = self._visual_checks(data)
        return DestinationQualityResult(script_checks + visual.results, visual.contains_synthetic_media, visual.reviews)

    def _script_checks(self, data: DestinationQualityInput) -> list[GateResult]:
        quality = data.quality
        script_payload = data.script_payload
        script_text = " ".join(beat.get("text", "") for beat in script_payload.get("beats") or [])
        results: list[GateResult] = []
        script_mode = str(script_payload.get("script_mode") or "explainer")
        if script_mode == "reference_story":
            results.append(
                self.reference.execute(
                    ReferenceQualityInput(
                        beats=script_payload.get("beats") or [],
                        reference=data.reference,
                        transcript=data.transcript,
                    )
                )
            )
        else:
            results.append(
                FactSupportPolicy().evaluate(
                    beats=script_payload.get("beats") or [],
                    sources=data.sources,
                    overlap_threshold=quality.fact_overlap_threshold,
                    similarity=self.similarity,
                )
            )
        results.append(
            StoryStructurePolicy().evaluate(
                beats=script_payload.get("beats") or [],
                script_mode=str(script_payload.get("script_mode") or "explainer"),
            )
        )
        results.append(
            NoveltyPolicy().evaluate(
                text=script_text,
                past_texts=[text for text in self.archive.past_scripts() if text != script_text],
                threshold=quality.novelty_threshold,
                similarity=self.similarity,
                gate_name="script_novelty",
            )
        )
        return results

    def _visual_checks(self, data: DestinationQualityInput) -> DestinationQualityResult:
        quality = data.quality
        pack = data.pack
        reviews = data.reviews
        script_payload = data.script_payload
        results: list[GateResult] = []
        clip_ids = [clip["clip_id"] for clip in pack.get("clips") or []]
        results.append(
            VisualVarietyPolicy().evaluate(
                clip_ids=clip_ids,
                recent_counts=self.clip_usage.recent_counts(quality.recent_video_window),
                max_per_video=quality.max_clip_reuse_per_video,
                max_across_recent=quality.max_clip_reuse_across_recent_videos,
                line_match_scores=[float(clip.get("line_match_score", 1.0)) for clip in pack.get("clips") or []],
                min_line_match=quality.min_line_match_score,
            )
        )
        disclosure = DisclosurePolicy()
        needs = disclosure.needs_disclosure(
            [clip.get("source", "") for clip in pack.get("clips") or []],
            [bool(clip.get("realistic_ai")) for clip in pack.get("clips") or []],
        )
        results.append(disclosure.evaluate(needs_disclosure=needs, disclosure_set=True))
        results.append(
            SubjectRealismPolicy().evaluate(
                clips=list(pack.get("clips") or []),
                dry_run=data.dry_run,
            )
        )
        spec = data.spec
        video_path = data.video_path
        beats = script_payload.get("beats") or []
        frames = self.frames.sample(
            video_path=video_path,
            beat_count=max(len(beats), 1),
            duration=data.duration_sec,
            destination_dir=data.frames_dir,
        )
        scenes = list(pack.get("scenes") or [])
        layout_frames = []
        for index, frame_path in enumerate(frames):
            scene = scenes[index] if index < len(scenes) else {}
            if data.edit_template == "cinematic":
                measured = self.frames.measure(frame_path, scene)
            else:
                measured = {
                    "text_boxes": [
                        {
                            "x0": 64,
                            "y0": spec.height - 500,
                            "x1": spec.width - 64,
                            "y1": spec.height - 420,
                            "role": "caption",
                        }
                    ],
                    "subject_boxes": [],
                    "graphic_boxes": [],
                    "contrast_ratios": [quality.min_text_contrast],
                }
            layout_frames.append(measured)
        results.append(
            TextLayoutPolicy().evaluate(
                frames=layout_frames,
                width=spec.width,
                height=spec.height,
                min_contrast=quality.min_text_contrast,
            )
        )
        if self.vision is None and not data.dry_run:
            results.append(
                VisionReviewPolicy().evaluate(
                    reviews=[],
                    min_subject=quality.vision_min_subject,
                    min_text=quality.vision_min_text,
                    min_overall=quality.vision_min_overall,
                )
            )
        elif self.vision is not None:
            if reviews is None:
                reviews = [
                    self.vision.review_frame(
                        image_path=frame_path,
                        beat_text=str(beats[index].get("text") or "") if index < len(beats) else "",
                        topic_title=data.topic_title,
                    )
                    for index, frame_path in enumerate(frames)
                ]
            results.append(
                VisionReviewPolicy().evaluate(
                    reviews=reviews,
                    min_subject=quality.vision_min_subject,
                    min_text=quality.vision_min_text,
                    min_overall=quality.vision_min_overall,
                )
            )
        return DestinationQualityResult(results, needs, reviews)


def unavailable_quality(detail: str) -> DestinationQualityResult:
    return DestinationQualityResult([GateResult("artifact_evidence", False, detail)], False, None)
