from __future__ import annotations

import os

import httpx

from faceless_pipeline.quality.domain.model import SourceCitation
from faceless_pipeline.research.application.acl import slugify
from faceless_pipeline.research.domain.model import TopicCandidate
from faceless_pipeline.shared_kernel.identity import TopicId


class RedditHarvester:
    name = "reddit"

    def __init__(self, user_agent: str) -> None:
        self.user_agent = user_agent

    def harvest(self, *, niche_id: str, keywords: list[str], recency_days: int) -> list[TopicCandidate]:
        query = keywords[0] if keywords else niche_id
        try:
            response = httpx.get(
                "https://www.reddit.com/search.json",
                params={"q": query, "sort": "top", "t": "week", "limit": 5},
                headers={"User-Agent": self.user_agent},
                timeout=15.0,
            )
            response.raise_for_status()
        except httpx.HTTPError:
            return []
        children = response.json().get("data", {}).get("children", [])
        candidates: list[TopicCandidate] = []
        for child in children:
            data = child.get("data", {})
            title = str(data.get("title") or "").strip()
            permalink = str(data.get("permalink") or "")
            if not title or not permalink:
                continue
            url = f"https://www.reddit.com{permalink}"
            candidates.append(
                TopicCandidate(
                    topic_id=TopicId(slugify(title)[:48]),
                    title=title[:90],
                    hook=title[:120],
                    keywords=tuple(keywords[:3]),
                    source="reddit",
                    sources=(
                        SourceCitation(
                            source_id=f"reddit-{slugify(title)[:32]}",
                            title=title[:90],
                            url=url,
                            publisher="Reddit",
                            snippet=title[:240],
                        ),
                    ),
                )
            )
        return candidates


class YoutubeSearchHarvester:
    name = "youtube"

    def harvest(self, *, niche_id: str, keywords: list[str], recency_days: int) -> list[TopicCandidate]:
        api_key = os.getenv("YOUTUBE_API_KEY", "").strip()
        if not api_key:
            return []
        query = keywords[0] if keywords else niche_id
        try:
            response = httpx.get(
                "https://www.googleapis.com/youtube/v3/search",
                params={
                    "part": "snippet",
                    "q": query,
                    "type": "video",
                    "videoDuration": "short",
                    "maxResults": 5,
                    "key": api_key,
                },
                timeout=15.0,
            )
            response.raise_for_status()
        except httpx.HTTPError:
            return []
        candidates: list[TopicCandidate] = []
        for item in response.json().get("items", []):
            title = str(item.get("snippet", {}).get("title") or "").strip()
            video_id = str(item.get("id", {}).get("videoId") or "")
            description = str(item.get("snippet", {}).get("description") or title)
            if not title or not video_id:
                continue
            candidates.append(
                TopicCandidate(
                    topic_id=TopicId(slugify(title)[:48]),
                    title=title[:90],
                    hook=title[:120],
                    keywords=tuple(keywords[:3]),
                    source="youtube",
                    sources=(
                        SourceCitation(
                            source_id=f"youtube-{video_id}",
                            title=title[:90],
                            url=f"https://www.youtube.com/watch?v={video_id}",
                            publisher="YouTube",
                            snippet=description[:280] or title,
                        ),
                    ),
                )
            )
        return candidates
