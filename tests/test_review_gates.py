import logging
import subprocess
from pathlib import Path

from PIL import Image

from faceless_pipeline.config.loader import load_catalog
from faceless_pipeline.infrastructure.motion_graphics import layout_manifest, render_motion_picture
from faceless_pipeline.infrastructure.review_packet import write_review_packet
from faceless_pipeline.infrastructure.vision import MockVisionReviewer
from faceless_pipeline.production.domain.layout import subject_band, text_band
from faceless_pipeline.publishing.application.approve import ApprovePublication
from faceless_pipeline.publishing.application.distribute import DistributeCuts
from faceless_pipeline.publishing.domain.model import EligibilityDecision
from faceless_pipeline.quality.domain.visual_gates import (
    SubjectRealismPolicy,
    TextLayoutPolicy,
    VisionReviewPolicy,
)
from faceless_pipeline.shared_kernel.media import FrameSize
from faceless_pipeline.shared_kernel.palette import PaletteLock


def test_text_and_subject_bands_do_not_overlap():
    text = text_band(1080)
    subject = subject_band(1080, 1920)
    assert text.y1 < subject.y0
    assert text.overlaps(subject) is False


def test_text_layout_fails_on_overlap_and_low_contrast():
    overlap = TextLayoutPolicy().evaluate(
        frames=[
            {
                "text_boxes": [{"x0": 80, "y0": 220, "x1": 900, "y1": 400, "role": "title"}],
                "subject_boxes": [{"x0": 80, "y0": 300, "x1": 900, "y1": 1200, "role": "subject"}],
                "graphic_boxes": [],
                "contrast_ratios": [8.0],
            }
        ],
        width=1080,
        height=1920,
        min_contrast=3.0,
    )
    assert overlap.passed is False
    low = TextLayoutPolicy().evaluate(
        frames=[
            {
                "text_boxes": [{"x0": 80, "y0": 220, "x1": 900, "y1": 400, "role": "title"}],
                "subject_boxes": [{"x0": 80, "y0": 700, "x1": 900, "y1": 1400, "role": "subject"}],
                "graphic_boxes": [],
                "contrast_ratios": [1.2],
            }
        ],
        width=1080,
        height=1920,
        min_contrast=3.0,
    )
    assert low.passed is False
    outside = TextLayoutPolicy().evaluate(
        frames=[
            {
                "text_boxes": [{"x0": 80, "y0": 20, "x1": 900, "y1": 80, "role": "title"}],
                "subject_boxes": [{"x0": 80, "y0": 700, "x1": 900, "y1": 1400, "role": "subject"}],
                "graphic_boxes": [],
                "contrast_ratios": [8.0],
            }
        ],
        width=1080,
        height=1920,
        min_contrast=3.0,
    )
    assert outside.passed is False


def test_live_placeholder_subjects_fail():
    result = SubjectRealismPolicy().evaluate(
        clips=[{"source": "cinematic_placeholder"}],
        dry_run=False,
    )
    assert result.passed is False
    dry = SubjectRealismPolicy().evaluate(
        clips=[{"source": "cinematic_placeholder"}],
        dry_run=True,
    )
    assert dry.passed is True
    live = SubjectRealismPolicy().evaluate(
        clips=[{"source": "grok_imagine"}],
        dry_run=False,
    )
    assert live.passed is True


def test_vision_review_uses_mock_and_thresholds(tmp_path):
    frame = tmp_path / "frame.jpg"
    Image.new("RGB", (1080, 1920), (247, 244, 236)).save(frame)
    reviewer = MockVisionReviewer(
        {
            "subject_score": 0.4,
            "text_score": 0.9,
            "overall_score": 0.5,
            "photoreal_subject": False,
            "text_readable": True,
            "detail": "Vector baseball covers the caption.",
        }
    )
    review = reviewer.review_frame(image_path=frame, beat_text="Cork and rubber form a pill.", topic_title="Baseball")
    result = VisionReviewPolicy().evaluate(
        reviews=[review],
        min_subject=0.7,
        min_text=0.7,
        min_overall=0.7,
    )
    assert result.passed is False
    assert reviewer.calls


def test_approval_uploads_private_then_sets_public(tmp_path, repo_root):
    catalog = load_catalog(repo_root)
    video = tmp_path / "cut.mp4"
    video.write_bytes(b"fake")
    account = catalog.account("youtube_shorts")
    assert account.privacy == "private"
    publisher = _RecordingPublisher()
    receipts = DistributeCuts({"youtube_shorts": publisher}).execute(
        platforms=["youtube_shorts"],
        cuts={"youtube_shorts": video},
        scripts={
            "youtube_shorts": {
                "title": "How a baseball is made",
                "hook": "Hook",
                "cta": "Follow",
                "hashtags": [],
            }
        },
        accounts={"youtube_shorts": account},
        specs=catalog.platform_specs,
        dry_run=False,
        destination=tmp_path / "receipts.json",
        decide=EligibilityDecision,
        review_mode=True,
    )
    assert publisher.published_privacy == "private"
    assert receipts[0].status == "held_for_review"
    approved = ApprovePublication({"youtube_shorts": publisher}).execute(
        platform_id="youtube_shorts",
        video_id="abc123",
    )
    assert approved.status == "public"
    assert publisher.privacy_updates == [("abc123", "public")]


def test_review_packet_encrypts_when_recipient_is_set(tmp_path, monkeypatch):
    video = tmp_path / "video.mp4"
    _solid_video(video)
    identity = tmp_path / "identity.txt"
    subprocess_keygen(identity)
    recipient = subprocess_recipient(identity)
    monkeypatch.setenv("REVIEW_AGE_RECIPIENT", recipient)
    packet = write_review_packet(
        run_dir=tmp_path / "run",
        video_path=video,
        title="How a baseball is made",
        script_text="League standards since 1872 fix weight and size.",
        youtube_url="https://youtube.com/shorts/abc123",
        beat_count=2,
        duration=2.0,
    )
    encrypted = Path(packet["encrypted_path"])
    assert encrypted.exists()
    blob = encrypted.read_bytes()
    assert b"League standards" not in blob
    assert b"abc123" not in blob
    assert b"How a baseball is made" not in blob


def test_review_packet_is_withheld_without_recipient(tmp_path, monkeypatch, caplog):
    video = tmp_path / "video.mp4"
    _solid_video(video)
    monkeypatch.delenv("REVIEW_AGE_RECIPIENT", raising=False)
    monkeypatch.delenv("REVIEW_AGE_RECIPIENT_VAR", raising=False)
    with caplog.at_level(logging.INFO):
        packet = write_review_packet(
            run_dir=tmp_path / "run",
            video_path=video,
            title="How a baseball is made",
            script_text="League standards since 1872 fix weight and size.",
            youtube_url="https://youtube.com/shorts/abc123",
            beat_count=1,
            duration=2.0,
        )
    assert packet["withheld"] is True
    assert packet["encrypted_path"] == ""
    assert "review packet withheld: no recipient configured" in caplog.text
    assert "League standards" not in caplog.text
    assert "abc123" not in caplog.text


def test_renderer_keeps_type_in_the_text_band(tmp_path):
    destination = tmp_path / "motion.mp4"
    palette = PaletteLock(black="#0B0B0B", white="#F7F4EC", accent="#C8102E", accent_name="baseball")
    photo = tmp_path / "hero.png"
    Image.new("RGB", (800, 800), (180, 40, 40)).save(photo)
    scenes = [
        {
            "text": "Cork and rubber make a pill near 10.5 centimeters.",
            "impact_word": "centimeters",
            "hero_path": str(photo),
            "layout": "hero_circle",
            "background": "white",
            "motion": "pop",
        }
    ]
    render_motion_picture(
        scenes=scenes,
        palette=palette,
        frame=FrameSize(1080, 1920),
        duration=1.0,
        destination=destination,
    )
    manifest = layout_manifest(scenes, FrameSize(1080, 1920))
    result = TextLayoutPolicy().evaluate(
        frames=[
            {
                **manifest[0],
                "contrast_ratios": [8.0],
            }
        ],
        width=1080,
        height=1920,
        min_contrast=3.0,
    )
    assert result.passed is True
    assert destination.exists()


class _RecordingPublisher:
    platform_id = "youtube_shorts"

    def __init__(self) -> None:
        self.published_privacy = ""
        self.privacy_updates: list[tuple[str, str]] = []

    def publish(self, plan):
        from faceless_pipeline.publishing.domain.model import UploadReceipt
        from faceless_pipeline.shared_kernel.identity import PlatformId

        self.published_privacy = plan.privacy
        return UploadReceipt(
            platform_id=PlatformId("youtube_shorts"),
            status="published",
            remote_id="abc123",
            url="https://youtube.com/shorts/abc123",
            dry_run=False,
        )

    def set_privacy(self, video_id: str, privacy: str):
        from faceless_pipeline.publishing.domain.model import UploadReceipt
        from faceless_pipeline.shared_kernel.identity import PlatformId

        self.privacy_updates.append((video_id, privacy))
        return UploadReceipt(
            platform_id=PlatformId("youtube_shorts"),
            status=privacy,
            remote_id=video_id,
            url=f"https://youtube.com/shorts/{video_id}",
            dry_run=False,
        )


def subprocess_keygen(destination: Path) -> None:
    subprocess.run(["age-keygen", "-o", str(destination)], check=True, capture_output=True)


def subprocess_recipient(identity: Path) -> str:
    result = subprocess.run(
        ["age-keygen", "-y", str(identity)],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def _solid_video(path: Path) -> None:
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=white:s=1080x1920:d=2:r=30",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        check=True,
        capture_output=True,
    )
