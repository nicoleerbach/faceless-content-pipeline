from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import tarfile
from pathlib import Path

from faceless_pipeline.infrastructure.frame_sampler import sample_beat_frames, write_contact_sheet

logger = logging.getLogger(__name__)
WITHHELD = "review packet withheld: no recipient configured"


def write_review_packet(
    *,
    run_dir: Path,
    video_path: Path,
    title: str,
    script_text: str,
    youtube_url: str,
    beat_count: int,
    duration: float,
) -> dict:
    review_dir = run_dir / "review"
    frames = sample_beat_frames(
        video_path=video_path,
        beat_count=beat_count,
        duration=duration,
        destination_dir=review_dir / "frames",
    )
    contact = write_contact_sheet(frames, review_dir / "contact_sheet.jpg")
    packet = {
        "title": title,
        "youtube_url": youtube_url,
        "script": script_text,
        "contact_sheet": contact.name,
    }
    packet_path = review_dir / "packet.json"
    packet_path.write_text(json.dumps(packet, indent=2) + "\n", encoding="utf-8")
    encrypted = encrypt_review_packet(review_dir, packet_path, contact)
    return {
        "encrypted_path": str(encrypted) if encrypted else "",
        "withheld": encrypted is None,
    }


def encrypt_review_packet(review_dir: Path, packet_path: Path, contact_sheet: Path) -> Path | None:
    recipient = (
        os.getenv("REVIEW_AGE_RECIPIENT", "").strip()
        or os.getenv("REVIEW_AGE_RECIPIENT_VAR", "").strip()
    )
    if not recipient:
        logger.info(WITHHELD)
        return None
    archive = review_dir / "packet.tar"
    with tarfile.open(archive, "w") as tar:
        tar.add(packet_path, arcname="packet.json")
        tar.add(contact_sheet, arcname="contact_sheet.jpg")
    destination = review_dir / "packet.age"
    subprocess.run(
        ["age", "-r", recipient, "-o", str(destination), str(archive)],
        check=True,
        capture_output=True,
    )
    archive.unlink(missing_ok=True)
    return destination


def write_public_job_summary(*, status: str, quality_passed: bool | None, spent_usd: float) -> None:
    summary_path = os.getenv("GITHUB_STEP_SUMMARY", "").strip()
    if not summary_path:
        return
    gate = "pass" if quality_passed else "fail"
    lines = [
        "## Run",
        "",
        f"- Status: {status}",
        f"- Gate: {gate}",
        f"- Cost: ${spent_usd:.2f}",
        "",
    ]
    with Path(summary_path).open("a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def public_outputs_are_clean(paths: list[Path], forbidden: list[str]) -> bool:
    for path in paths:
        if not path.exists() or path.is_dir():
            continue
        blob = path.read_bytes()
        for item in forbidden:
            if item.encode("utf-8") in blob:
                return False
    return True


def remove_plaintext_review_media(review_dir: Path) -> None:
    for name in ("packet.json", "contact_sheet.jpg", "packet.tar"):
        target = review_dir / name
        if target.exists():
            target.unlink()
    frames = review_dir / "frames"
    if frames.exists():
        shutil.rmtree(frames)
