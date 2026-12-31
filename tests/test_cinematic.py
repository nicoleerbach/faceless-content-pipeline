from faceless_pipeline.infrastructure.llm import MockCinematicComposer
from faceless_pipeline.quality.domain.services import StoryStructurePolicy
from faceless_pipeline.scripting.domain.model import WordBudget


def test_cinematic_mock_story_has_loop_and_short_lines():
    script = MockCinematicComposer().compose(
        niche_id="Everyday Engineering",
        tone="dramatic",
        cta="Follow",
        topic_title="Why manhole covers are round",
        topic_hook="A round cover cannot fall through.",
        keywords=["manhole"],
        platform_id="youtube_shorts",
        target_length_sec=24,
        max_length_sec=60,
        monetization_notes="",
        content_notes="",
        word_budget=WordBudget(target_words=40, max_words=80),
        prompt_template="",
        sources=[
            {
                "source_id": "nasa-manhole",
                "title": "Manhole",
                "url": "https://example.com",
                "publisher": "NASA",
                "snippet": "A round manhole cover cannot fall through the opening.",
            }
        ],
    )
    script.ensure_structure()
    assert script.beats[0].text == script.beats[-1].text
    result = StoryStructurePolicy().evaluate(
        beats=[{"role": beat.role, "text": beat.text} for beat in script.beats],
        script_mode="cinematic_story",
    )
    assert result.passed is True
