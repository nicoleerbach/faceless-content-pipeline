from faceless_pipeline.infrastructure.llm import LlmScriptComposer
from faceless_pipeline.infrastructure.reference_stories import YamlReferenceStoryLibrary
from faceless_pipeline.infrastructure.similarity import TokenCosineSimilarity
from faceless_pipeline.quality.domain.reference_fidelity import ReferenceFidelityPolicy
from faceless_pipeline.scripting.domain.model import ScriptBeat, WordBudget
from faceless_pipeline.scripting.domain.reference_mapping import map_reference_beats
from faceless_pipeline.shared_kernel.errors import QualityGateFailed

# Live grok-4.3 paraphrases, plus fresh retellings of the other baseball beats.
PARAPHRASED_LINES = {
    "standards": "League standards since 1872 fix weight and size.",
    "pill": "Cork and rubber make a pill near 10.5 centimeters.",
    "adhesive": "Hundreds of pills take a sticky latex coat.",
    "first_wind": "The opening wool wind uses 4-ply yarn.",
    "second_wind": "Next comes another wrapping of 3-ply wool.",
    "third_wind": "A lighter 3-ply wind adds bounce and resilience.",
    "finish_wind": "Poly-wool finishes a center near 22.5 centimeters.",
    "glue_dry": "Glued centers dry 48 hours and stay sticky.",
    "covers": "Wet towels soften the figure-eight leather covers.",
    "stitch": "Waxed thread and two needles close 108 stitches.",
    "finish_stitch": "The closing stitch is pulled into a V shape.",
    "seam_press": "A press smooths seams and makes grip harder.",
    "stamp_week": "A three-headed stamp marks the ball, then a week of drying.",
}


class FakeClient:
    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.prompt = ""
        self.schema = None

    def complete_json(self, prompt: str, schema: dict | None = None) -> dict:
        self.prompt = prompt
        self.schema = schema
        return self.payload


def _reference(repo_root):
    story = YamlReferenceStoryLibrary(repo_root / "references" / "object_origins").load("baseball")
    assert story is not None
    return story.as_dict()


def _payload(*, include_ids: bool, role: str = "beat") -> dict:
    beats = []
    for index, (beat_id, text) in enumerate(PARAPHRASED_LINES.items(), start=1):
        item = {
            "role": "opening" if index == 1 else ("loop" if index == 13 else role),
            "text": text,
            "claim": text,
        }
        if include_ids:
            item["reference_beat_id"] = beat_id
            item["reference_order"] = index
        beats.append(item)
    return {
        "title": "How a baseball is made",
        "hook": PARAPHRASED_LINES["standards"],
        "beats": beats,
    }


def _compose(repo_root, payload: dict, prompt_template: str = "unused"):
    client = FakeClient(payload)
    composer = LlmScriptComposer(client)
    script = composer.compose(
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
        word_budget=WordBudget(target_words=90, max_words=220),
        prompt_template=prompt_template,
        sources=[],
        script_mode="reference_story",
        reference_story=_reference(repo_root),
    )
    return script, client


def test_paraphrased_baseball_beats_map_by_returned_ids(repo_root):
    script, client = _compose(repo_root, _payload(include_ids=True))
    script.ensure_structure()
    assert [beat.reference_beat_id for beat in script.beats] == list(PARAPHRASED_LINES)
    assert [beat.reference_order for beat in script.beats] == list(range(1, 14))
    assert script.beats[0].text == "League standards since 1872 fix weight and size."
    assert client.schema["properties"]["beats"]["items"]["required"] == [
        "role",
        "text",
        "reference_beat_id",
    ]
    fidelity = ReferenceFidelityPolicy().evaluate(
        beats=[
            {
                "text": beat.text,
                "claim": beat.claim or beat.text,
                "reference_beat_id": beat.reference_beat_id,
            }
            for beat in script.beats
        ],
        reference=_reference(repo_root),
        similarity=TokenCosineSimilarity(),
    )
    assert fidelity.passed is True, fidelity.detail


def test_live_paraphrase_without_ids_maps_by_position(repo_root):
    payload = _payload(include_ids=False)
    payload["beats"][0]["text"] = "Since 1872 standards lock weight and circumference."
    payload["beats"][1]["role"] = "step"
    script, _client = _compose(repo_root, payload)
    script.ensure_structure()
    assert script.beats[0].reference_beat_id == "standards"
    assert script.beats[0].text.startswith("Since 1872 standards")
    assert [beat.reference_beat_id for beat in script.beats] == list(PARAPHRASED_LINES)
    assert script.beats[1].role == "process"


def test_alias_ids_and_orders_are_accepted(repo_root):
    payload = _payload(include_ids=False)
    for index, beat in enumerate(payload["beats"], start=1):
        beat["id"] = list(PARAPHRASED_LINES)[index - 1].upper()
        beat["order"] = str(index)
    script, _client = _compose(repo_root, payload)
    assert [beat.reference_beat_id for beat in script.beats] == list(PARAPHRASED_LINES)


def test_mapping_uses_ids_instead_of_paraphrase_text(repo_root):
    beats = [
        ScriptBeat(
            role="opening",
            text="Cork and rubber make a pill near 10.5 centimeters.",
            visual_query="ball",
            reference_beat_id="standards",
        ),
        ScriptBeat(
            role="loop",
            text="League standards since 1872 fix weight and size.",
            visual_query="ball",
            reference_beat_id="pill",
        ),
    ]
    mapped = map_reference_beats(
        beats,
        {
            "beats": [
                {"id": "standards", "order": 1},
                {"id": "pill", "order": 2},
            ]
        },
    )
    assert mapped[0].reference_beat_id == "standards"
    assert mapped[1].reference_beat_id == "pill"


def test_missing_ids_fail_when_count_does_not_match(repo_root):
    payload = _payload(include_ids=False)
    payload["beats"] = payload["beats"][:12]
    try:
        _compose(repo_root, payload)
    except QualityGateFailed as exc:
        assert "missing reference ids" in str(exc)
    else:
        raise AssertionError("short paraphrased scripts without ids should fail")


def test_prompt_lists_every_baseball_beat_id(repo_root):
    template = (repo_root / "prompts" / "script" / "reference_story_v1.md").read_text(encoding="utf-8")
    _script, client = _compose(repo_root, _payload(include_ids=True), prompt_template=template)
    for beat_id in PARAPHRASED_LINES:
        assert beat_id in client.prompt
    assert "standards" in client.schema["properties"]["beats"]["items"]["properties"]["reference_beat_id"]["enum"]
