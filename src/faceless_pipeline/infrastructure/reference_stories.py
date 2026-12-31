from __future__ import annotations

from pathlib import Path

import yaml

from faceless_pipeline.research.domain.reference_story import ReferenceStory, reference_story_from_payload


class YamlReferenceStoryLibrary:
    def __init__(self, root: Path) -> None:
        self.root = root

    def load(self, topic_id: str) -> ReferenceStory | None:
        path = self.root / f"{topic_id}.yaml"
        if not path.exists():
            return None
        payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return reference_story_from_payload(payload)

    def transcript_for(self, topic_id: str) -> str:
        path = self.root / f"{topic_id}.local.txt"
        if not path.exists():
            return ""
        return path.read_text(encoding="utf-8")
