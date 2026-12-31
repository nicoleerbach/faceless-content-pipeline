"""Render docs/platforms.md from configs/platforms_specs.yaml."""

from __future__ import annotations

from pathlib import Path

from faceless_pipeline.config.loader import load_catalog


def render(root: Path | None = None) -> Path:
    catalog = load_catalog(root)
    lines = [
        "# Platform specs",
        "",
        "This file is generated from `configs/platforms_specs.yaml`.",
        "Edit the YAML, then run:",
        "",
        "```bash",
        "python -m faceless_pipeline.tools.render_platform_docs",
        "```",
        "",
        "Stages that care about length, aspect ratio, caption limits, monetization,",
        "or posting windows load the YAML. This Markdown copy is for humans.",
        "",
    ]
    for platform_id, spec in catalog.platform_specs.items():
        windows = ", ".join(spec.optimal_posting_windows)
        lines.extend(
            [
                f"## {spec.display_name} (`{platform_id}`)",
                "",
                f"- Status: `{spec.status}`",
                f"- Frame: {spec.width}x{spec.height} ({spec.aspect}) at {spec.fps} fps",
                f"- Length: {spec.min_length_sec}-{spec.max_length_sec}s "
                f"(preferred {spec.preferred_length_sec}s)",
                f"- Codecs: {spec.video_codec} / {spec.audio_codec} in `{spec.container}`",
                f"- Title limit: {spec.title_max_chars} characters",
                f"- Description limit: {spec.description_max_chars} characters",
                f"- Caption line limit: {spec.caption_max_chars} characters",
                f"- Hashtag limit: {spec.hashtag_limit}",
                f"- Burned captions: {'yes' if spec.burned_captions else 'no'}",
                f"- Posting windows ({spec.timezone_hint}): {windows}",
                f"- Publisher adapter: `{spec.api.publisher}`",
                "",
                "### Monetization notes",
                "",
                spec.monetization_notes.strip(),
                "",
                "### Content notes",
                "",
                spec.content_notes.strip(),
                "",
            ]
        )
    destination = catalog.root / catalog.pipeline.paths.docs / "platforms.md"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return destination


def main() -> None:
    path = render()
    print(f"Wrote {path}")


if __name__ == "__main__":
    main()
