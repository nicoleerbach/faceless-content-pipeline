from pathlib import Path

from faceless_pipeline.infrastructure.media_probe import sample_frames


class FfmpegEvaluationMedia:
    def sample(self, video_path: Path, destination: Path) -> list[Path]:
        return sample_frames(video_path, destination)

    def voice_duration(self, path: Path) -> float:
        if not path.exists():
            return 0.0
        import subprocess

        result = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
            check=False,
            capture_output=True,
            text=True,
        )
        try:
            return float(result.stdout.strip())
        except ValueError:
            return 0.0
