from __future__ import annotations

import math
import re
from collections import Counter

STOPWORDS = {
    "a",
    "an",
    "the",
    "and",
    "or",
    "to",
    "of",
    "in",
    "on",
    "for",
    "is",
    "are",
    "that",
    "this",
    "with",
    "from",
    "by",
    "it",
    "as",
    "at",
    "be",
}


class TokenCosineSimilarity:
    """Robust fallback when an embedding model is not installed."""

    def score(self, left: str, right: str) -> float:
        left_counts = Counter(_tokens(left))
        right_counts = Counter(_tokens(right))
        if not left_counts or not right_counts:
            return 0.0
        shared = set(left_counts) & set(right_counts)
        numerator = sum(left_counts[token] * right_counts[token] for token in shared)
        left_norm = math.sqrt(sum(value * value for value in left_counts.values()))
        right_norm = math.sqrt(sum(value * value for value in right_counts.values()))
        if left_norm == 0 or right_norm == 0:
            return 0.0
        return numerator / (left_norm * right_norm)


def _tokens(text: str) -> list[str]:
    return [token for token in re.findall(r"[a-z0-9]+", text.lower()) if token not in STOPWORDS]
