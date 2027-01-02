from pathlib import Path

from faceless_pipeline.infrastructure.frame_sampler import measure_frame_layout, sample_beat_frames


class FfmpegQualityFrames:
    def sample(self, *, video_path: Path, beat_count: int, duration: float, destination_dir: Path) -> list[Path]:
        return sample_beat_frames(
            video_path=video_path, beat_count=beat_count, duration=duration, destination_dir=destination_dir
        )

    def measure(self, image_path: Path, scene: dict) -> dict:
        return measure_frame_layout(image_path, scene)
