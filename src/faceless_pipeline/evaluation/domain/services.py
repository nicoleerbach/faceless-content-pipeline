from __future__ import annotations

from faceless_pipeline.evaluation.domain.model import EvalCheck
from faceless_pipeline.evaluation.domain.ports import ReferenceFidelity, TextSimilarity


class TechnicalEvalPolicy:
    def evaluate(self, *, probe: dict, spec: dict, rubric: dict, dry_run: bool = False) -> list[EvalCheck]:
        checks: list[EvalCheck] = []
        duration = float(probe.get("duration_sec") or 0.0)
        slack = float(rubric.get("length_slack_sec") or 1.0)
        min_len = 4.0 if dry_run else float(spec["min_length_sec"])
        max_len = float(spec["max_length_sec"]) + slack
        length_ok = min_len <= duration <= max_len
        checks.append(
            EvalCheck(
                "length",
                length_ok,
                1.0 if length_ok else 0.0,
                f"Duration {duration:.2f}s; expected {min_len:.0f}-{float(spec['max_length_sec']):.0f}s.",
                "production",
            )
        )
        width_ok = int(probe.get("width") or 0) == int(spec["width"])
        height_ok = int(probe.get("height") or 0) == int(spec["height"])
        checks.append(
            EvalCheck(
                "resolution",
                width_ok and height_ok,
                1.0 if width_ok and height_ok else 0.0,
                f"Frame {probe.get('width')}x{probe.get('height')}.",
                "production",
            )
        )
        aspect_ok = str(spec.get("aspect")) == "9:16" and height_ok and width_ok
        checks.append(
            EvalCheck("aspect", aspect_ok, 1.0 if aspect_ok else 0.0, f"Aspect {spec.get('aspect')}.", "production")
        )
        lufs = probe.get("lufs")
        target = float(rubric.get("lufs_target") or -14.0)
        tolerance = float(rubric.get("lufs_tolerance") or 8.0)
        lufs_ok = lufs is not None and abs(float(lufs) - target) <= tolerance
        checks.append(
            EvalCheck(
                "loudness",
                lufs_ok,
                1.0 if lufs_ok else 0.2,
                f"Integrated loudness {lufs} LUFS; target {target} +/- {tolerance}.",
                "production",
            )
        )
        peak = probe.get("peak_db")
        peak_ok = peak is not None and float(peak) <= float(rubric.get("max_peak_db") or -0.1)
        checks.append(
            EvalCheck(
                "clipping",
                peak_ok,
                1.0 if peak_ok else 0.0,
                f"Peak {peak} dB.",
                "production",
            )
        )
        silence = float(probe.get("longest_silence_sec") or 0.0)
        silence_ok = silence <= float(rubric.get("max_silence_sec") or 2.5)
        checks.append(
            EvalCheck(
                "silence",
                silence_ok,
                1.0 if silence_ok else 0.3,
                f"Longest silence {silence:.2f}s.",
                "assets",
            )
        )
        size_mb = float(probe.get("size_mb") or 0.0)
        size_ok = 0 < size_mb <= float(spec["max_file_size_mb"])
        codec_ok = str(probe.get("video_codec") or "") in {str(spec["video_codec"]), "h264", "avc1"}
        checks.append(
            EvalCheck(
                "platform_file",
                size_ok and codec_ok,
                1.0 if size_ok and codec_ok else 0.0,
                f"Size {size_mb:.2f} MB, codec {probe.get('video_codec')}.",
                "production",
            )
        )
        return checks


class CaptionEvalPolicy:
    def evaluate(self, *, style: dict, captions: list[dict], voice_duration: float, rubric: dict) -> list[EvalCheck]:
        font_size = int(style.get("caption_size") or 0)
        min_size = int(rubric.get("min_font_size") or 48)
        size_ok = font_size >= min_size
        margin = int(style.get("caption_margin_v") or 0)
        safe_bottom = int(rubric.get("safe_bottom_px") or 420)
        safe_top = int(rubric.get("safe_top_px") or 180)
        # Alignment 8 is top-centered; margin_v is the distance from the top.
        alignment = int(style.get("caption_alignment") or 2)
        if alignment in {7, 8, 9}:
            zone_ok = margin >= safe_top
        else:
            zone_ok = margin >= safe_bottom
        drift = 0.0
        if captions and voice_duration > 0:
            drift = abs(float(captions[-1].get("end") or 0.0) - voice_duration)
        sync_ok = drift <= float(rubric.get("max_sync_drift_sec") or 1.0)
        hook_ok = bool(captions) and float(captions[0].get("start") or 0.0) <= 2.0
        return [
            EvalCheck("caption_size", size_ok, 1.0 if size_ok else 0.2, f"Caption size {font_size}.", "production"),
            EvalCheck(
                "safe_zone",
                zone_ok,
                1.0 if zone_ok else 0.2,
                f"Caption margin {margin}px, alignment {alignment}.",
                "production",
            ),
            EvalCheck(
                "caption_sync",
                sync_ok,
                1.0 if sync_ok else 0.3,
                f"Caption end drifts {drift:.2f}s from the voice.",
                "assets",
            ),
            EvalCheck("hook_timing", hook_ok, 1.0 if hook_ok else 0.0, "First caption starts within 2s.", "script"),
        ]


class PacingEvalPolicy:
    def evaluate(self, *, scenes: list[dict], palette: dict, rubric: dict) -> list[EvalCheck]:
        layouts = [str(scene.get("layout") or "") for scene in scenes]
        variety = all(left != right for left, right in zip(layouts, layouts[1:], strict=False))
        if not rubric.get("require_layout_variety", True):
            variety = True
        cuts_ok = len(scenes) >= int(rubric.get("min_cuts", 0))
        palette_ok = bool(palette.get("black") and palette.get("white") and palette.get("accent"))
        if not rubric.get("require_palette_lock", True):
            palette_ok = True
        return [
            EvalCheck("cut_count", cuts_ok, 1.0 if cuts_ok else 0.3, f"{len(scenes)} scenes.", "script"),
            EvalCheck(
                "layout_variety",
                variety,
                1.0 if variety else 0.2,
                "Consecutive layouts stay distinct." if variety else "A layout repeats on consecutive beats.",
                "script",
            ),
            EvalCheck(
                "palette_lock",
                palette_ok,
                1.0 if palette_ok else 0.0,
                "Palette lock is present." if palette_ok else "Palette lock is missing.",
                "production",
            ),
        ]


class ScriptEvalPolicy:
    def evaluate(
        self,
        *,
        beats: list[dict],
        reference: dict,
        similarity: TextSimilarity,
        rubric: dict,
        fidelity: ReferenceFidelity,
    ) -> EvalCheck:
        if not rubric.get("require_reference_order", True) or not reference:
            return EvalCheck("script_reference", True, 1.0, "No reference rubric required.", "script")
        result = fidelity.evaluate(beats=beats, reference=reference, similarity=similarity)
        return EvalCheck(
            "script_reference",
            result.passed,
            1.0 if result.passed else 0.1,
            result.detail,
            "script",
        )
