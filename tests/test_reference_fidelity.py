from faceless_pipeline.infrastructure.reference_stories import YamlReferenceStoryLibrary
from faceless_pipeline.infrastructure.similarity import TokenCosineSimilarity
from faceless_pipeline.quality.domain.reference_fidelity import ReferenceFidelityPolicy


def _reference(repo_root):
    story = YamlReferenceStoryLibrary(repo_root / "references" / "object_origins").load("baseball")
    assert story is not None
    return story.as_dict()


def _beats(reference):
    beats = []
    for item in reference["beats"]:
        for line in item["lines"]:
            beats.append(
                {
                    "text": line,
                    "claim": item["summary"],
                    "reference_beat_id": item["id"],
                    "reference_order": item["order"],
                }
            )
    return beats


def test_reference_story_passes_when_order_facts_and_wording_hold(repo_root):
    reference = _reference(repo_root)
    result = ReferenceFidelityPolicy().evaluate(
        beats=_beats(reference),
        reference=reference,
        similarity=TokenCosineSimilarity(),
    )
    assert result.passed is True, result.detail


def test_reordered_reference_beats_fail(repo_root):
    reference = _reference(repo_root)
    beats = _beats(reference)
    beats[1], beats[-2] = beats[-2], beats[1]
    result = ReferenceFidelityPolicy().evaluate(
        beats=beats,
        reference=reference,
        similarity=TokenCosineSimilarity(),
    )
    assert result.passed is False
    assert "order" in result.detail


def test_number_absent_from_reference_fails(repo_root):
    reference = _reference(repo_root)
    beats = _beats(reference)
    beats[2]["text"] = "The pill measures 99 centimeters around."
    result = ReferenceFidelityPolicy().evaluate(
        beats=beats,
        reference=reference,
        similarity=TokenCosineSimilarity(),
    )
    assert result.passed is False
    assert "99" in result.detail


def test_copied_reference_wording_fails(repo_root):
    reference = _reference(repo_root)
    beats = _beats(reference)
    beats[0]["text"] = reference["beats"][0]["summary"]
    result = ReferenceFidelityPolicy().evaluate(
        beats=beats,
        reference=reference,
        similarity=TokenCosineSimilarity(),
    )
    assert result.passed is False
    assert "copies" in result.detail or "too close" in result.detail


def test_committed_outline_omits_source_narration(repo_root):
    text = (repo_root / "references" / "object_origins" / "baseball.yaml").read_text(encoding="utf-8")
    assert "youtube.com/watch?v=rFT3PNQqgZE" in text
    assert "crowds will go wild" not in text.lower()
    assert "they aren't just playing around" not in text.lower()
    assert "how it's made" not in text.lower()
