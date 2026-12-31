from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import httpx

from faceless_pipeline.channels.domain.model import ChannelSource
from faceless_pipeline.quality.domain.model import SourceCitation
from faceless_pipeline.research.application.acl import slugify
from faceless_pipeline.research.domain.model import TopicCandidate
from faceless_pipeline.shared_kernel.identity import TopicId


class ConfiguredSourceStrategy:
    def __init__(self, source: ChannelSource, root: Path) -> None:
        self.source = source
        self.root = root
        self.name = source.strategy

    def collect(self, *, niche_id: str, keywords: list[str], dry_run: bool) -> list[TopicCandidate]:
        if self.source.strategy in {"reference_story", "topic_research"}:
            return []
        if self.source.strategy == "document_folder":
            return self._from_documents()
        if self.source.strategy == "rss":
            return self._from_rss(dry_run=dry_run)
        if self.source.strategy == "web":
            return self._from_web(dry_run=dry_run)
        if self.source.strategy == "api":
            return self._from_api(dry_run=dry_run)
        return []

    def _from_documents(self) -> list[TopicCandidate]:
        folder = self.root / self.source.path
        if not folder.exists():
            return []
        candidates: list[TopicCandidate] = []
        for path in sorted(folder.glob("*")):
            if path.suffix.lower() not in {".md", ".txt"}:
                continue
            text = path.read_text(encoding="utf-8").strip()
            if not text:
                continue
            title = text.splitlines()[0].lstrip("# ").strip() or path.stem
            snippet = " ".join(text.split()[:40])
            candidates.append(_candidate(title, snippet, path.as_uri(), "document"))
        return candidates

    def _from_rss(self, *, dry_run: bool) -> list[TopicCandidate]:
        payload = self._read_source(dry_run=dry_run)
        if not payload:
            return []
        root = ET.fromstring(payload)
        candidates: list[TopicCandidate] = []
        for item in root.findall(".//item"):
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or self.source.url).strip()
            snippet = (item.findtext("description") or title).strip()
            if title and link and snippet:
                candidates.append(_candidate(title, snippet, link, "rss"))
        return candidates

    def _from_web(self, *, dry_run: bool) -> list[TopicCandidate]:
        payload = self._read_source(dry_run=dry_run)
        if not payload:
            return []
        title = _html_title(payload) or "Web source"
        snippet = " ".join(payload.split()[:40])
        return [_candidate(title, snippet, self.source.url or "https://example.invalid/source", "web")]

    def _from_api(self, *, dry_run: bool) -> list[TopicCandidate]:
        payload = self._read_source(dry_run=dry_run)
        if not payload:
            return []
        data = json.loads(payload)
        items = data if isinstance(data, list) else data.get("topics") or []
        candidates: list[TopicCandidate] = []
        for item in items:
            title = str(item.get("title") or "").strip()
            snippet = str(item.get("snippet") or title).strip()
            url = str(item.get("url") or self.source.url).strip()
            if title and snippet and url:
                candidates.append(_candidate(title, snippet, url, "api"))
        return candidates

    def _read_source(self, *, dry_run: bool) -> str:
        fixture = self.root / self.source.fixture if self.source.fixture else None
        if dry_run or (fixture is not None and fixture.exists() and not self.source.url):
            if fixture and fixture.exists():
                return fixture.read_text(encoding="utf-8")
            return ""
        if not self.source.url:
            return ""
        response = httpx.get(self.source.url, timeout=20.0)
        response.raise_for_status()
        return response.text


def _candidate(title: str, snippet: str, url: str, publisher: str) -> TopicCandidate:
    return TopicCandidate(
        topic_id=TopicId(slugify(title)),
        title=title[:120],
        hook=snippet[:180],
        keywords=tuple(title.lower().split()[:4]),
        source=publisher,
        sources=(
            SourceCitation(
                source_id=slugify(title)[:40] or "source",
                title=title[:120],
                url=url,
                publisher=publisher,
                snippet=snippet[:280],
            ),
        ),
    )


def _html_title(payload: str) -> str:
    lower = payload.lower()
    start = lower.find("<title>")
    end = lower.find("</title>")
    if start == -1 or end == -1 or end <= start:
        return ""
    return payload[start + 7 : end].strip()
