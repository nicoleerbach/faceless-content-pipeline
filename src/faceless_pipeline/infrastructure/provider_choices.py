"""Settles which providers a run uses, once, so a later environment cannot change it.

Keys are only checked for presence. Service addresses are kept as digests.
"""

from __future__ import annotations

import hashlib
import os
import shutil
from collections.abc import Iterable
from pathlib import Path

from faceless_pipeline.config.loader import ConfigCatalog
from faceless_pipeline.config.schemas import StyleConfig, VoiceConfig
from faceless_pipeline.infrastructure.cinematic_visuals import higgsfield_token
from faceless_pipeline.infrastructure.tts import PAID_VOICE_KEYS, PAID_VOICES
from faceless_pipeline.planning.domain.model import ContentPlan, PlanRejected
from faceless_pipeline.planning.domain.resolved import ProviderRoute, SpeechStep
from faceless_pipeline.shared_kernel.errors import ResumeRefused


def _has(*names: str) -> bool:
    return any(os.getenv(name, "").strip() for name in names)


AVAILABLE = {
    "pexels": lambda: _has("PEXELS_API_KEY"),
    "pixabay": lambda: _has("PIXABAY_API_KEY"),
    "higgsfield": lambda: bool(higgsfield_token()),
    "grok_imagine": lambda: _has("XAI_API_KEY"),
    "ken_burns": lambda: _has("XAI_API_KEY"),
    "youtube": lambda: _has("YOUTUBE_API_KEY"),
    **{name: lambda key=key: _has(key) for name, key in PAID_VOICE_KEYS.items()},
}


# A dry run uses only these, whatever the environment, keys or an earlier plan say. None uses the network.
DRY_RUN_SPEECH = (SpeechStep("mock"),)
DRY_RUN_VISUALS = ("library", "diagram", "cinematic_placeholder", "procedural")


def _available(name: str) -> bool:
    return AVAILABLE.get(name, lambda: True)()


def address_digest(address: str) -> str:
    return hashlib.sha256(address.strip().rstrip("/").encode("utf-8")).hexdigest()


def piper_model(voice: VoiceConfig, root: Path) -> Path | None:
    """The local voice model, if it can be used here. A relative path starts at the repository."""
    name = os.getenv("PIPER_MODEL", "").strip() or voice.piper_model or ""
    path = root / name
    usable = name and path.is_file() and (shutil.which("piper") or shutil.which("piper-tts"))
    return path if usable else None


def file_digest(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def speech_route(voice: VoiceConfig, *, root: Path, dry_run: bool) -> tuple[SpeechStep, ...]:
    """Voice providers in the order they are tried. FACELESS_TTS is read here and nowhere later."""
    if dry_run:
        return DRY_RUN_SPEECH
    forced = os.getenv("FACELESS_TTS", "").strip().lower()
    if forced == "mock":
        return (SpeechStep("mock"),)
    provider = forced or voice.provider
    steps: list[SpeechStep] = []
    if provider in PAID_VOICES:
        # A missing key has always meant the free voice.
        if not _available(provider):
            provider = "edge_tts"
        elif PAID_VOICES[provider].max_usd_per_1k_bytes is None:
            raise PlanRejected(
                f"Voice provider '{provider}' is blocked: its price depends on the account, so its cost cannot be "
                "bounded. Choose another voice, or FACELESS_TTS=edge_tts"
            )
        else:
            steps.append(SpeechStep(provider))
    model = piper_model(voice, root) if provider == "piper" or voice.piper_model else None
    if model:
        steps.append(SpeechStep("piper", model_sha256=file_digest(model)))
    steps.append(SpeechStep("edge_tts"))
    steps.sort(key=lambda step: step.provider != provider)
    return (*steps, SpeechStep("mock"))


def visual_chain(style: StyleConfig, *, allow_ai_generation: bool, dry_run: bool) -> tuple[str, ...]:
    """Visual providers in the order they are tried, without those that have no key."""
    if dry_run:
        chain = ["library"]
        if style.visual_mode == "labeled_diagram":
            chain.append("diagram")
        elif style.visual_mode == "cinematic":
            chain.append("cinematic_placeholder")
        return (*chain, "procedural")
    chain = list(style.visual_fallback_chain)
    if not allow_ai_generation:
        chain = [name for name in chain if name not in {"higgsfield", "grok_imagine"}]
    if not style.higgsfield_upgrade:
        chain = [name for name in chain if name != "higgsfield"]
    # Without a key, Ken Burns draws the placeholder. Saying so keeps a later key from changing that.
    chain = ["cinematic_placeholder" if name == "ken_burns" and not _available(name) else name for name in chain]
    return tuple(dict.fromkeys(name for name in chain if _available(name)))


def harvesters(strategy: str, *, dry_run: bool) -> tuple[str, ...]:
    if dry_run or strategy != "topic_research":
        return ()
    return tuple(name for name in ("reddit", "youtube") if _available(name))


def choose_providers(
    catalog: ConfigCatalog, content: ContentPlan, *, dry_run: bool
) -> tuple[ProviderRoute, dict[str, tuple[SpeechStep, ...]]]:
    """The visual and research providers of a plan, and the voice providers of each destination."""
    route = ProviderRoute(
        visuals=visual_chain(
            catalog.style(content.style),
            allow_ai_generation=catalog.pipeline.cost_modes[content.cost_mode].allow_ai_generation,
            dry_run=dry_run,
        ),
        research=harvesters(content.source.strategy, dry_run=dry_run),
    )
    speech = {
        item.platform_id: speech_route(catalog.voice(item.voice), root=catalog.root, dry_run=dry_run)
        for item in content.destinations
    }
    return route, speech


def require_available(names: Iterable[str]) -> None:
    """A planned provider that lost its key is refused, because another would change the video."""
    missing = sorted({name for name in names if not _available(name)})
    if missing:
        raise ResumeRefused(
            f"The run was planned with {', '.join(missing)}, which has no key here now. Restore the key to continue"
        )
