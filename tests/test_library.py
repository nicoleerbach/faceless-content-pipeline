from pathlib import Path

from faceless_pipeline.assets.domain.model import BrollClip, BrollLibrary, VisualNeed
from faceless_pipeline.assets.domain.services import LibraryFirstMatcher
from faceless_pipeline.shared_kernel.media import Duration, FrameSize


def _clip(clip_id: str, tags: tuple[str, ...]) -> BrollClip:
    return BrollClip(
        clip_id=clip_id,
        path=Path(f"/tmp/{clip_id}.mp4"),
        tags=tags,
        duration=Duration(3),
        frame=FrameSize(1080, 1920),
        source="library",
    )


def test_library_first_matcher_reuses_tagged_clip():
    library = BrollLibrary(clips=[_clip("honey-1", ("honey", "food", "science"))])
    need = VisualNeed(query="honey food", duration=Duration(3), tags=("honey", "food"))
    chosen = LibraryFirstMatcher().choose(
        library,
        need,
        threshold=0.34,
        already_used=set(),
        max_reuse=3,
    )
    assert chosen is not None
    assert chosen.clip_id == "honey-1"


def test_library_first_matcher_misses_unrelated_clip():
    library = BrollLibrary(clips=[_clip("city-1", ("traffic", "night"))])
    need = VisualNeed(query="octopus biology", duration=Duration(3), tags=("octopus",))
    chosen = LibraryFirstMatcher().choose(
        library,
        need,
        threshold=0.34,
        already_used=set(),
        max_reuse=3,
    )
    assert chosen is None
