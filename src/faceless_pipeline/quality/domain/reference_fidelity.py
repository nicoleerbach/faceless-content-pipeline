from __future__ import annotations

import re

from faceless_pipeline.quality.domain.model import GateResult
from faceless_pipeline.quality.domain.ports import TextSimilarity

NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
WORD_RE = re.compile(r"[a-z0-9]+")
CONTENT_STOP = {
    "a",
    "an",
    "the",
    "and",
    "or",
    "of",
    "to",
    "in",
    "on",
    "for",
    "is",
    "are",
    "it",
    "its",
    "with",
    "from",
    "that",
    "this",
    "then",
    "so",
    "as",
    "at",
    "by",
    "be",
}


class ReferenceFidelityPolicy:
    """Keep a Short on the reference story without copying its wording."""

    def __init__(
        self,
        *,
        ngram_size: int = 6,
        similarity_threshold: float = 0.78,
        claim_overlap: float = 0.34,
    ) -> None:
        self.ngram_size = ngram_size
        self.similarity_threshold = similarity_threshold
        self.claim_overlap = claim_overlap

    def evaluate(
        self,
        *,
        beats: list[dict],
        reference: dict,
        similarity: TextSimilarity,
        transcript: str = "",
    ) -> GateResult:
        ref_beats = list(reference.get("beats") or [])
        if not ref_beats:
            return GateResult("reference_fidelity", False, "Reference story has no beats.")
        order_by_id = {str(item["id"]): int(item["order"]) for item in ref_beats}
        corpus = _reference_corpus(reference, transcript)
        corpus_numbers = set(NUMBER_RE.findall(corpus))
        previous_order = 0
        for beat in beats:
            text = str(beat.get("text") or "").strip()
            beat_id = str(beat.get("reference_beat_id") or "").strip()
            if not beat_id or beat_id not in order_by_id:
                return GateResult(
                    "reference_fidelity",
                    False,
                    f"Beat is not mapped to the reference story: {text}",
                )
            order = order_by_id[beat_id]
            if order < previous_order:
                return GateResult(
                    "reference_fidelity",
                    False,
                    f"Beat order left the reference sequence at '{text}'.",
                )
            previous_order = order
            missing_numbers = [number for number in NUMBER_RE.findall(text) if number not in corpus_numbers]
            if missing_numbers:
                return GateResult(
                    "reference_fidelity",
                    False,
                    f"Number absent from the reference: {', '.join(missing_numbers)}",
                )
            claim = str(beat.get("claim") or text)
            for statement in (text, claim):
                if not _claim_supported(statement, corpus, self.claim_overlap):
                    return GateResult(
                        "reference_fidelity",
                        False,
                        f"Claim is not supported by the reference: {statement}",
                    )
            copied = _shared_ngram(text, corpus, self.ngram_size)
            if copied:
                return GateResult(
                    "reference_fidelity",
                    False,
                    f"Narration copies the reference wording: {copied}",
                )
            for sentence in _sentences(corpus):
                score = similarity.score(text, sentence)
                if score >= self.similarity_threshold:
                    return GateResult(
                        "reference_fidelity",
                        False,
                        f"Narration is too close to the reference (score {score:.2f}): {text}",
                    )
        return GateResult(
            "reference_fidelity",
            True,
            "Narration follows the reference order, facts, and originality check.",
        )


def _reference_corpus(reference: dict, transcript: str) -> str:
    parts = [str(reference.get("title") or "")]
    for beat in reference.get("beats") or []:
        parts.append(str(beat.get("summary") or ""))
        parts.extend(str(fact) for fact in beat.get("facts") or [])
    if transcript.strip():
        parts.append(transcript)
    return " ".join(parts)


def _claim_supported(claim: str, corpus: str, threshold: float) -> bool:
    claim_tokens = _content_tokens(claim)
    if not claim_tokens:
        return True
    corpus_tokens = set(_content_tokens(corpus))
    hits = sum(1 for token in claim_tokens if token in corpus_tokens)
    return hits / len(claim_tokens) >= threshold


def _shared_ngram(text: str, corpus: str, size: int) -> str:
    text_grams = _ngrams(_words(text), size)
    corpus_grams = _ngrams(_words(corpus), size)
    shared = text_grams & corpus_grams
    if not shared:
        return ""
    return " ".join(next(iter(shared)))


def _ngrams(words: list[str], size: int) -> set[tuple[str, ...]]:
    if len(words) < size:
        return set()
    return {tuple(words[index : index + size]) for index in range(len(words) - size + 1)}


def _sentences(text: str) -> list[str]:
    return [part.strip() for part in re.split(r"[.!?]+", text) if part.strip()]


def _words(text: str) -> list[str]:
    return WORD_RE.findall(text.lower())


def _content_tokens(text: str) -> list[str]:
    return [token for token in _words(text) if token not in CONTENT_STOP]
