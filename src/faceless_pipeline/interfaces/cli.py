from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from faceless_pipeline.infrastructure.composition import build_services, secrets_ready_for_live
from faceless_pipeline.orchestration.orchestrator import PipelineOrchestrator


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the faceless short-form video pipeline.",
    )
    parser.add_argument("--niche", required=True, help="Niche key from configs/niches.yaml")
    parser.add_argument("--topic", default=None, help="Preferred topic id or title, e.g. baseball")
    parser.add_argument(
        "--platforms",
        default="youtube_shorts",
        help="Comma-separated platform keys, e.g. youtube_shorts or youtube_shorts,tiktok",
    )
    parser.add_argument("--count", type=int, default=1, help="Number of videos to produce")
    parser.add_argument("--style", default=None, help="Override the niche default style")
    parser.add_argument("--voice", default=None, help="Override the niche default voice")
    parser.add_argument(
        "--cost-mode",
        choices=["library_first", "balanced", "quality"],
        default=None,
    )
    parser.add_argument("--target-length", type=float, default=None)
    parser.add_argument("--resume", default=None, help="Resume an existing run id")
    parser.add_argument("--force", action="store_true", help="Rerun every stage")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Skip live uploads and paid providers. Default when LLM or YouTube secrets are missing.",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Require live providers. Fails if required secrets are missing.",
    )
    parser.add_argument(
        "--review-mode",
        action="store_true",
        help="Hold finished videos for approval instead of posting. Off by default.",
    )
    parser.add_argument("--root", default=".", help="Repository root")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = Path(args.root).resolve()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    dry_run = args.dry_run or (not args.live and not secrets_ready_for_live())
    if args.live and not secrets_ready_for_live():
        print("Live mode requires LLM_API_KEY and YouTube OAuth secrets.", file=sys.stderr)
        return 2
    platforms = [item.strip() for item in args.platforms.split(",") if item.strip()]
    services = build_services(root, dry_run=dry_run, niche_id=args.niche)
    orchestrator = PipelineOrchestrator(services, root)
    documents = orchestrator.run(
        niche_id=args.niche,
        platforms=platforms,
        count=args.count,
        style_id=args.style,
        voice_id=args.voice,
        cost_mode=args.cost_mode,
        target_length_sec=args.target_length,
        resume_run_id=args.resume,
        force=args.force,
        review_mode=True if args.review_mode else None,
        topic=args.topic,
    )
    for document in documents:
        video = None
        if document.production:
            first = next(iter(document.production.cuts.values()))
            video = first.video_path
        print(f"run={document.run_id} status={document.status} dry_run={document.dry_run} video={video}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
