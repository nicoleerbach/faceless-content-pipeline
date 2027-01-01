import yaml

from faceless_pipeline.infrastructure.llm import ReferenceStoryComposer
from faceless_pipeline.infrastructure.similarity import TokenCosineSimilarity
from faceless_pipeline.quality.domain.reference_fidelity import ReferenceFidelityPolicy


def _compose(reference):
    return ReferenceStoryComposer().compose(
        topic_title="How a baseball is made",
        topic_hook="From pill to pitch.",
        keywords=["baseball"],
        platform_id="youtube_shorts",
        target_length_sec=30,
        cta="Follow for more.",
        art_direction="",
        reference_story=reference,
    )


def test_baseball_outline_builds_the_on_screen_script_without_an_llm(repo_root):
    reference = yaml.safe_load((repo_root / "references/object_origins/baseball.yaml").read_text(encoding="utf-8"))
    script = _compose(reference)
    assert len(script.beats) == 12
    assert script.beats[0].text == "Same size. Same weight. Since 1872"
    assert script.beats[0].impact_word == "1872" and script.beats[0].layout == "stamp"
    assert script.beats[8].counter_value == 10000
    assert "no stitches" in script.beats[1].visual_query
    assert script.title == "How a baseball is made"
    assert "ForgedStory" in script.hashtags
    beats = [{"text": b.text, "claim": b.claim, "reference_beat_id": b.reference_beat_id} for b in script.beats]
    result = ReferenceFidelityPolicy().evaluate(beats=beats, reference=reference, similarity=TokenCosineSimilarity())
    assert result.passed, result.detail


def test_plain_string_lines_and_empty_beats_still_work():
    reference = {
        "beats": [
            {"id": "a", "order": 1, "summary": "First step.", "lines": ["Plain line one"]},
            {"id": "b", "order": 2, "summary": "Hidden step.", "lines": []},
            {"id": "c", "order": 3, "summary": "Last step shown from its summary."},
        ]
    }
    script = _compose(reference)
    assert [b.text for b in script.beats] == ["Plain line one", "Last step shown from its summary."]
    assert script.beats[0].impact_word == "one"


def test_outline_survives_the_research_handoff(repo_root):
    from faceless_pipeline.research.domain.reference_story import reference_story_from_payload

    raw = yaml.safe_load((repo_root / "references/object_origins/baseball.yaml").read_text(encoding="utf-8"))
    reference = reference_story_from_payload(raw).as_dict()
    script = _compose(reference)
    assert [b.text for b in script.beats] == [b.text for b in _compose(raw).beats]
    assert script.beats[0].text == "Same size. Same weight. Since 1872"
    assert script.title == "How a baseball is made"
