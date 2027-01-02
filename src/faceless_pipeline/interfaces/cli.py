from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from traceback import extract_tb

from pydantic import ValidationError

from faceless_pipeline.config.loader import ConfigError, load_catalog
from faceless_pipeline.infrastructure.composition import build_services, secrets_ready_for_live
from faceless_pipeline.infrastructure.log_redaction import install_log_redaction
from faceless_pipeline.orchestration.orchestrator import PipelineOrchestrator
from faceless_pipeline.shared_kernel.errors import DomainError
from faceless_pipeline.shared_kernel.safe_errors import safe_detail, scrub_text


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
        "--evaluate-published",
        action="store_true",
        help="Pull post-publish analytics for videos already in run history",
    )
    parser.add_argument(
        "--improvement-report",
        action="store_true",
        help="Write the weekly per-channel improvement report",
    )
    parser.add_argument(
        "--approve",
        default=None,
        help="Set a privately uploaded video public after review. Pass the platform video id.",
    )
    parser.add_argument("--root", default=".", help="Repository root")
    return parser


def command(argv: list[str] | None = None) -> int:
    """What the shell runs. Python's own traceback would quote provider errors and every error behind them."""
    try:
        return main(argv)
    except KeyboardInterrupt:
        print("Interrupted", file=sys.stderr)
        return 130
    except Exception as exc:  # noqa: BLE001 - nothing may reach Python's own traceback
        print(f"Error: {_diagnosis(exc)}", file=sys.stderr)
        return 1


def _diagnosis(error: Exception) -> str:
    """The safe message, and for an error that is not ours also the place in our code it passed last."""
    if isinstance(error, ConfigError | DomainError):
        return scrub_text(str(error))
    detail = safe_detail(error)
    if isinstance(error, ValidationError):
        # Its message quotes the input. The names of the fields are enough to find the mistake.
        detail += scrub_text(" in " + ", ".join(".".join(map(str, item["loc"])) for item in error.errors()))
    package = Path(__file__).resolve().parents[1]
    own = [frame for frame in extract_tb(error.__traceback__) if Path(frame.filename).is_relative_to(package)]
    return f"{detail} at {Path(own[-1].filename).relative_to(package)}:{own[-1].lineno}" if own else detail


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
    if args.evaluate_published:
        from faceless_pipeline.evaluation.application.evaluate_published import EvaluatePublished
        from faceless_pipeline.infrastructure.youtube_analytics import YoutubeAnalyticsReader

        publications = _published_videos(root / catalog.pipeline.paths.runs)
        rows = EvaluatePublished(YoutubeAnalyticsReader()).execute(
            publications=publications,
            destination=root / catalog.pipeline.paths.runs / "evaluation" / "post_publish.jsonl",
            feedback_path=root / catalog.pipeline.paths.runs / "evaluation" / "feedback.json",
        )
        _write_snapshots(root, catalog, rows)
        print(f"evaluated {len(publications)} published videos")
        _review_channels(root, catalog)
        return 0
    if args.improvement_report:
        _review_channels(root, catalog)
        print("wrote improvement reports")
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
    if args.resume and not dry_run and not args.live:
        # Keys that happen to be present do not say how the run was started.
        print("Pass --live or --dry-run with --resume.", file=sys.stderr)
        return 2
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
            + (" preview=True (below the minimum length, not publishable)" if document.preview else "")
        )
    return 0


def _review_channels(root: Path, catalog) -> None:
    import json

    from faceless_pipeline.improvement.application.review_channel import ReviewChannel

    runs = root / catalog.pipeline.paths.runs
    metrics_path = runs / "evaluation" / "post_publish.jsonl"
    metrics = []
    if metrics_path.exists():
        metrics = [json.loads(line) for line in metrics_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    for channel in catalog.channels.values():
        channel_dir = runs / "improvement" / channel.channel_id
        if not channel_dir.exists():
            continue
        config = {
            **(catalog.improvement.get("defaults") or {}),
            **((catalog.improvement.get("channels") or {}).get(channel.channel_id) or {}),
        }
        result = ReviewChannel().execute(
            channel=channel.channel_id, channel_dir=channel_dir, metrics=metrics, config=config
        )
        _write_learnings(root, catalog, channel, channel_dir, result.get("learnings") or [])


def _published_videos(runs_dir: Path) -> list[dict]:
    import json

    publications: list[dict] = []
    if not runs_dir.exists():
        return publications
    for receipts in runs_dir.glob("*/publishing/receipts.json"):
        payload = json.loads(receipts.read_text(encoding="utf-8"))
        handoff_path = receipts.parents[1] / "handoff.json"
        handoff = json.loads(handoff_path.read_text(encoding="utf-8")) if handoff_path.exists() else {}
        report_path = receipts.parents[1] / "evaluation" / "report.json"
        score = None
        if report_path.exists():
            checks = json.loads(report_path.read_text(encoding="utf-8")).get("checks") or []
            if checks:
                score = sum(float(item.get("score") or 0.0) for item in checks) / len(checks)
        script_dir = receipts.parents[1] / "script"
        script_files = sorted(script_dir.glob("*.json")) if script_dir.exists() else []
        script_path = script_files[0] if script_files else script_dir / "missing.json"
        hook = ""
        if script_path.exists():
            beats = json.loads(script_path.read_text(encoding="utf-8")).get("beats") or []
            hook = str((beats[0] or {}).get("text") or "") if beats else ""
        for item in payload:
            if item.get("status") == "published" and item.get("remote_id"):
                publications.append(
                    {
                        "run_id": handoff.get("run_id"),
                        "platform": item.get("platform"),
                        "channel_id": handoff.get("channel"),
                        "video_id": item.get("remote_id"),
                        "topic_title": (handoff.get("research") or {}).get("selected_title"),
                        "hook": hook,
                        "pre_publish_score": score,
                    }
                )
    return publications


def _write_snapshots(root: Path, catalog, rows: list[dict]) -> None:
    from faceless_pipeline.analytics.application.project_warehouse import ProjectWarehouse
    from faceless_pipeline.infrastructure.warehouse_store import JsonWarehouseStore

    ProjectWarehouse(JsonWarehouseStore(root / catalog.pipeline.paths.runs / "warehouse")).record_snapshots(rows)


def _write_learnings(root: Path, catalog, channel, channel_dir: Path, learnings: list[dict]) -> None:
    import json

    from faceless_pipeline.analytics.application.project_warehouse import ProjectWarehouse
    from faceless_pipeline.infrastructure.warehouse_store import JsonWarehouseStore

    experiments = []
    experiments_path = channel_dir / "experiments.jsonl"
    if experiments_path.exists():
        experiments = [
            json.loads(line) for line in experiments_path.read_text(encoding="utf-8").splitlines() if line.strip()
        ]
    variants = []
    variants_path = channel_dir / "variants.jsonl"
    if variants_path.exists():
        variants = [json.loads(line) for line in variants_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    platform = channel.platforms[0] if channel.platforms else ""
    rows = []
    for learning, experiment in zip(learnings, experiments, strict=False):
        run_id = str(experiment.get("run_id") or "")
        variant = next((item for item in reversed(variants) if item.get("run_id") == run_id), {})
        video_id = str(variant.get("video_id") or run_id)
        if not video_id or not platform:
            continue
        rows.append(
            {
                **learning,
                "platform": platform,
                "channel_id": channel.channel_id,
                "video_id": video_id,
                "run_id": run_id,
                "experiment_id": experiment.get("experiment_id"),
            }
        )
    ProjectWarehouse(JsonWarehouseStore(root / catalog.pipeline.paths.runs / "warehouse")).record_learnings(rows)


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
    raise SystemExit(command())
