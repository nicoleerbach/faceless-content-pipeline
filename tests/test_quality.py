from faceless_pipeline.infrastructure.similarity import TokenCosineSimilarity
from faceless_pipeline.quality.domain.model import SourceCitation
from faceless_pipeline.quality.domain.services import (
    CadencePolicy,
    DisclosurePolicy,
    FactSupportPolicy,
    NoveltyPolicy,
    VisualVarietyPolicy,
)


def test_fact_support_rejects_uncited_claim():
    source = SourceCitation(
        source_id="nasa-venus",
        title="Venus Fact Sheet",
        url="https://nssdc.gsfc.nasa.gov/planetary/factsheet/venusfact.html",
        publisher="NASA",
        snippet="Venus has a sidereal rotation period longer than its year.",
    )
    result = FactSupportPolicy().evaluate(
        beats=[
            {
                "role": "hook",
                "text": "Venus is made of cheese.",
                "claim": "Venus is made of cheese.",
                "source_ids": [],
            }
        ],
        sources=[source],
        overlap_threshold=0.18,
        similarity=TokenCosineSimilarity(),
    )
    assert result.passed is False


def test_novelty_blocks_near_duplicate_script():
    similarity = TokenCosineSimilarity()
    text = "Cats rotate mid-air using a trick your spine cannot copy."
    result = NoveltyPolicy().evaluate(
        text=text,
        past_texts=[text],
        threshold=0.82,
        similarity=similarity,
        gate_name="script_novelty",
    )
    assert result.passed is False


def test_visual_variety_caps_repeat_clip():
    result = VisualVarietyPolicy().evaluate(
        clip_ids=["clip-a", "clip-a"],
        recent_counts={},
        max_per_video=1,
        max_across_recent=2,
        line_match_scores=[1.0, 1.0],
        min_line_match=0.34,
    )
    assert result.passed is False


def test_disclosure_required_for_realistic_ai():
    policy = DisclosurePolicy()
    assert policy.needs_disclosure(["higgsfield"], [True]) is True
    blocked = policy.evaluate(needs_disclosure=True, disclosure_set=False)
    assert blocked.passed is False


def test_cadence_blocks_third_short():
    result = CadencePolicy().evaluate(posted_today=2, max_per_day=2)
    assert result.passed is False
