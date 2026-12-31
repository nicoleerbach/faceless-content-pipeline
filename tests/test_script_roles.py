from faceless_pipeline.infrastructure.llm import LlmScriptComposer, _parse_json_object
from faceless_pipeline.scripting.domain.model import ScriptBeat, WordBudget
from faceless_pipeline.scripting.domain.roles import normalize_beat_role, repair_script_roles
from faceless_pipeline.shared_kernel.errors import QualityGateFailed


class FakeClient:
    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.schema = None

    def complete_json(self, prompt: str, schema: dict | None = None) -> dict:
        self.schema = schema
        return self.payload


def _compose(payload: dict):
    composer = LlmScriptComposer(FakeClient(payload))
    return composer.compose(
        niche_id="Forged Story",
        tone="cinematic",
        cta="Follow Forged Story.",
        topic_title="How a baseball is made",
        topic_hook="League rules from 1872 still shape these balls.",
        keywords=["baseball"],
        platform_id="youtube_shorts",
        target_length_sec=55,
        max_length_sec=60,
        monetization_notes="",
        content_notes="",
        word_budget=WordBudget(target_words=90, max_words=160),
        prompt_template="unused",
        sources=[],
        script_mode="reference_story",
        reference_story={
            "beats": [
                {"id": "standards", "order": 1},
                {"id": "pill", "order": 2},
                {"id": "stamp_week", "order": 13},
            ]
        },
    )


def test_live_roles_beat_and_step_are_normalized():
    script = _compose(
        {
            "title": "How a baseball is made",
            "hook": "Since 1872, league standards lock weight.",
            "beats": [
                {
                    "role": "beat",
                    "text": "Since 1872, league standards lock weight.",
                    "reference_beat_id": "standards",
                    "reference_order": 1,
                },
                {
                    "role": "step",
                    "text": "Cork and rubber form a 10.5 centimeter pill.",
                    "reference_beat_id": "pill",
                    "reference_order": 2,
                },
                {
                    "role": "beat",
                    "text": "The whole build takes about a week.",
                    "reference_beat_id": "stamp_week",
                    "reference_order": 13,
                },
            ],
        }
    )
    assert [beat.role for beat in script.beats] == ["opening", "process", "loop"]
    assert script.beats[1].text.startswith("Cork and rubber")


def test_normalize_maps_live_synonyms():
    assert normalize_beat_role("beat", script_mode="reference_story", index=1, total=3) == "process"
    assert normalize_beat_role("step", script_mode="reference_story", index=1, total=3) == "process"
    assert normalize_beat_role("Opening", script_mode="reference_story", index=0, total=3) == "opening"


def test_unknown_role_falls_back_by_position():
    assert normalize_beat_role("banana", script_mode="reference_story", index=1, total=3) == "process"


def test_empty_beats_fail_clearly():
    try:
        _compose({"title": "How a baseball is made", "beats": []})
    except QualityGateFailed as exc:
        assert "no usable beats" in str(exc)
    else:
        raise AssertionError("empty beats should fail")


def test_beats_without_text_fail_clearly():
    try:
        _compose({"title": "How a baseball is made", "beats": [{"role": "beat", "text": "  "}]})
    except QualityGateFailed as exc:
        assert "spoken text" in str(exc)
    else:
        raise AssertionError("blank beat text should fail")


def test_fenced_json_is_parsed():
    payload = _parse_json_object('```json\n{"beats": [{"role": "beat", "text": "Watch the ball take shape."}]}\n```')
    assert payload["beats"][0]["role"] == "beat"


def test_reference_prompt_lists_allowed_roles(repo_root):
    prompt = (repo_root / "prompts" / "script" / "reference_story_v1.md").read_text(encoding="utf-8")
    assert "opening, process, loop" in prompt
    assert "Do not use roles such as beat, step" in prompt
    assert "{{reference_beat_ids}}" in prompt
    assert "reference_beat_id" in prompt


def test_repair_forces_reference_opening_and_loop():
    beats = [
        ScriptBeat(role="process", text="Since 1872, league standards lock weight.", visual_query="ball"),
        ScriptBeat(role="process", text="The whole build takes about a week.", visual_query="ball"),
    ]
    repaired = repair_script_roles(beats, script_mode="reference_story")
    assert repaired[0].role == "opening"
    assert repaired[-1].role == "loop"
