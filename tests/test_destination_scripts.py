"""C2c1: every destination's script is written to the length its own plan entry holds.

Runs start at the command line, research and script for real, and stop before assets.
Live runs here have no credentials, so a mock language model writes and nothing can post.
"""

import json

import pytest

from faceless_pipeline.infrastructure.llm import MockScriptComposer
from faceless_pipeline.interfaces import cli
from faceless_pipeline.orchestration.handoff import HandoffStore
from faceless_pipeline.orchestration.orchestrator import PipelineOrchestrator
from faceless_pipeline.shared_kernel.errors import RunPaused
from test_run_plans import edit, load
from test_run_plans import stories as stories  # noqa: PLC0414 - shared fixture

CHANNEL = "fixture_stories"


@pytest.fixture
def written(stories, monkeypatch):
    """What the composer was asked for, as (platform, length, target words, topic)."""
    folder = stories / "references" / "fixture_stories"
    folder.mkdir(parents=True)
    (folder / "wave.md").write_text(
        "The wave meant for someone else\n\nYou wave back at a stranger who was greeting the person behind you.\n",
        encoding="utf-8",
    )
    # The mock writer needs a closing line, which the shared fixture leaves empty.
    edit(stories, "niches", {"niches": {"fixture_awkward_stories": {"script": {"cta": "Tell me yours."}}}})
    asked, compose = [], MockScriptComposer.compose

    def watch(self, **request):
        words = request["word_budget"].target_words
        asked.append((request["platform_id"], request["target_length_sec"], words, request["topic_title"]))
        return compose(self, **request)

    def stop(self, handoff, run_dir, store):
        raise RunPaused("stop before assets")

    monkeypatch.setattr(MockScriptComposer, "compose", watch)
    monkeypatch.setattr(PipelineOrchestrator, "_assets", stop)
    monkeypatch.setattr(cli, "secrets_ready_for_live", lambda *_: True)
    return asked


def start(root, *options, mode="--live"):
    with pytest.raises(RunPaused, match="stop before assets"):
        cli.main(["--channel", CHANNEL, mode, "--root", str(root), *options])
    (path,) = (root / "runs").glob("*/handoff.json")
    return HandoffStore(path.parent)


def scripts(store):
    return {
        name: json.loads((store.run_dir / "script" / f"{name}.json").read_text(encoding="utf-8"))
        for name in store.read().platforms
    }


def saved_lengths(store):
    return {name: script["target_duration_sec"] for name, script in scripts(store).items()}


def rewind(store, **change):
    """Back to just after research, without its scripts."""
    for script in (store.run_dir / "script").iterdir():
        script.unlink()
    payload = json.loads(store.path.read_text(encoding="utf-8"))
    payload.update(status="research_complete", script=None, errors=[], **change)
    store.path.write_text(json.dumps(payload), encoding="utf-8")


def lengths(written):
    return {platform: length for platform, length, _, _ in written}


def override_lengths(root, **seconds):
    overrides = {name: {"target_length_sec": value} for name, value in seconds.items()}
    edit(root, "channels", {"channels": {CHANNEL: {"content": {"platform_overrides": overrides}}}})


def test_each_destination_gets_its_own_length_and_the_shared_topic(stories, written):
    store = start(stories)
    handoff = store.read()
    destinations = load(stories, handoff).content.destinations
    assert [(item.platform_id, item.target_length_sec, item.voice) for item in destinations] == [
        ("youtube_shorts", 90, "narrator_calm"),
        ("tiktok", 80, "fixture_narrator_es"),
    ]
    topic = handoff.research.selected_title
    assert written == [("youtube_shorts", 90, 225, topic), ("tiktok", 80, 200, topic)]
    assert saved_lengths(store) == {"youtube_shorts": 90, "tiktok": 80}
    assert len({script["topic_id"] for script in scripts(store).values()}) == 1
    # Later stages still read the first destination's voice and length here.
    assert (handoff.voice, handoff.target_length_sec) == ("narrator_calm", 90)


def test_lengths_follow_the_destination_and_not_its_position(stories, written):
    start(stories, "--platforms", "tiktok,youtube_shorts")
    assert [(platform, length) for platform, length, _, _ in written] == [("tiktok", 80), ("youtube_shorts", 90)]


def test_a_resumed_run_writes_to_the_saved_lengths_after_config_changes(stories, written):
    store = start(stories)
    rewind(store)
    written.clear()
    override_lengths(stories, youtube_shorts=100, tiktok=110)
    start(stories, "--resume", store.run_dir.name)
    assert lengths(written) == saved_lengths(store) == {"youtube_shorts": 90, "tiktok": 80}


def test_forcing_a_run_takes_the_new_lengths(stories, written):
    store = start(stories)
    written.clear()
    override_lengths(stories, youtube_shorts=100, tiktok=110)
    start(stories, "--resume", store.run_dir.name, "--force")
    assert lengths(written) == {"youtube_shorts": 100, "tiktok": 110}


def test_a_requested_length_still_applies_to_every_destination(stories, written):
    start(stories, "--target-length", "70")
    assert lengths(written) == {"youtube_shorts": 70, "tiktok": 70}


def test_a_dry_run_keeps_its_one_length_for_every_destination(stories, written):
    store = start(stories, "--target-length", "65", mode="--dry-run")
    assert lengths(written) == {"youtube_shorts": 65, "tiktok": 65}
    assert [item.target_length_sec for item in load(stories, store.read()).content.destinations] == [90, 80]


@pytest.mark.parametrize(
    ("recorded", "expected"),
    [(70, {"youtube_shorts": 70, "tiktok": 70}), (None, {"youtube_shorts": 45, "tiktok": 35})],
)
def test_a_legacy_run_keeps_its_one_length_or_each_platforms_preference(stories, written, recorded, expected):
    edit(
        stories,
        "platforms_specs",
        {"platforms": {"youtube_shorts": {"preferred_length_sec": 45}, "tiktok": {"preferred_length_sec": 35}}},
    )
    store = start(stories)
    rewind(store, plan=None, target_length_sec=recorded)
    for plan in (store.run_dir / "plans").iterdir():
        plan.unlink()
    written.clear()
    start(stories, "--resume", store.run_dir.name)
    assert lengths(written) == saved_lengths(store) == expected
    assert store.read().plan is None
