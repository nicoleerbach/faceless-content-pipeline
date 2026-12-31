from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from faceless_pipeline.config.loader import load_catalog
from faceless_pipeline.infrastructure.composition import build_services, secrets_ready_for_live
from faceless_pipeline.infrastructure.log_redaction import install_log_redaction
from faceless_pipeline.orchestration.orchestrator import PipelineOrchestrator


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the faceless short-form video pipeline.",
    )
    parser.add_argument("--channel", default=None, help="Channel key from configs/channels.yaml")
    parser.add_argument("--niche", default=None, help="Niche key from configs/niches.yaml")
    parser.add_argument("--topic", default=None, help="Preferred topic id or title, e.g. baseball")
    parser.add_argument(
        "--platforms",
        default=None,
        help="Comma-separated platform keys, e.g. youtube_shorts or youtube_shorts,tiktok",
    )
    parser.add_argument("--count", type=int, default=None, help="Number of videos to produce")
    parser.add_argument("--style", default=None, help="Override the channel or niche default style")
    parser.add_argument("--voice", default=None, help="Override the channel or niche default voice")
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
    parser.add_argument("--list-channels", action="store_true", help="Print enabled channel ids as JSON")
    parser.add_argument(
        "--approve",
        default=None,
        help="Set a privately uploaded video public after review. Pass the platform video id.",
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
    install_log_redaction()
    catalog = load_catalog(root)
    if args.list_channels:
        print(__import__("json").dumps([channel.channel_id for channel in catalog.enabled_channels()]))
        return 0
    if args.approve:
        return _approve(args, root, catalog)
    channel = catalog.channel(args.channel) if args.channel else None
    if channel is None and args.niche:
        channel = catalog.channel_for_niche(args.niche)
    if channel is None and not args.niche:
        print("Pass --channel or --niche.", file=sys.stderr)
        return 2
    niche_id = channel.niche_id if channel and not args.niche else args.niche
    if channel and args.niche and args.niche != channel.niche_id:
        print("Channel niche does not match --niche.", file=sys.stderr)
        return 2
    platforms = (
        [item.strip() for item in args.platforms.split(",") if item.strip()]
        if args.platforms
        else list(channel.platforms if channel else catalog.niche(niche_id).default_platforms)
    )
    count = args.count if args.count is not None else (channel.count if channel else 1)
    dry_run = args.dry_run or (
        not args.live and not secrets_ready_for_live(channel.channel_id if channel else None, root)
    )
    if args.live and not secrets_ready_for_live(channel.channel_id if channel else None, root):
        print("Live mode requires LLM_API_KEY and the channel YouTube OAuth secrets.", file=sys.stderr)
        return 2
    services = build_services(
        root,
        dry_run=dry_run,
        niche_id=niche_id,
        channel_id=channel.channel_id if channel else None,
    )
    orchestrator = PipelineOrchestrator(services, root)
    documents = orchestrator.run(
        niche_id=niche_id,
        platforms=platforms,
        count=count,
        style_id=args.style,
        voice_id=args.voice,
        cost_mode=args.cost_mode,
        target_length_sec=args.target_length,
        resume_run_id=args.resume,
        force=args.force,
        review_mode=True if args.review_mode else None,
        topic=args.topic,
        channel_id=channel.channel_id if channel else None,
    )
    for document in documents:
        video = None
        if document.production:
            first = next(iter(document.production.cuts.values()))
            video = first.video_path
        print(
            f"run={document.run_id} channel={document.channel} status={document.status} "
            f"dry_run={document.dry_run} video={video}"
        )
    return 0


def _approve(args: argparse.Namespace, root: Path, catalog) -> int:
    from faceless_pipeline.publishing.application.approve import ApprovePublication

    channel = catalog.channel(args.channel) if args.channel else None
    if channel is None and args.niche:
        channel = catalog.channel_for_niche(args.niche)
    niche_id = channel.niche_id if channel and not args.niche else args.niche
    if not niche_id:
        print("Pass --channel or --niche with --approve.", file=sys.stderr)
        return 2
    from faceless_pipeline.infrastructure.channel_secrets import resolve_youtube_secrets

    youtube_ready = resolve_youtube_secrets(channel.secrets).present() if channel else False
    dry_run = args.dry_run or (not args.live and not youtube_ready)
    if args.live and not youtube_ready:
        print("Approving a live video requires the channel YouTube OAuth secrets.", file=sys.stderr)
        return 2
    services = build_services(
        root,
        dry_run=dry_run,
        niche_id=niche_id,
        channel_id=channel.channel_id if channel else None,
    )
    platform = (
        args.platforms.split(",")[0].strip()
        if args.platforms
        else (channel.platforms[0] if channel else "youtube_shorts")
    )
    receipt = ApprovePublication(services.distribute.publishers).execute(
        platform_id=platform,
        video_id=args.approve,
    )
    print(
        f"approve video={receipt.remote_id} status={receipt.status} "
        f"url={receipt.url} dry_run={receipt.dry_run}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
