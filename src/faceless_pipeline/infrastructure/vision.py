from __future__ import annotations

import base64
from pathlib import Path

from faceless_pipeline.infrastructure.llm import OpenAICompatibleClient, _parse_json_object
from faceless_pipeline.shared_kernel.safe_errors import scrub_text


class LlmVisionReviewer:
    def __init__(self, client: OpenAICompatibleClient) -> None:
        self.client = client

    def review_frame(self, *, image_path: Path, beat_text: str, topic_title: str) -> dict:
        encoded = base64.b64encode(image_path.read_bytes()).decode("ascii")
        prompt = (
            "Score this vertical short-form frame. Return JSON only with keys "
            "subject_score, text_score, overall_score, photoreal_subject, text_readable, detail. "
            "Scores are 0 to 1. photoreal_subject is true only when the main subject is a real "
            "photograph or photoreal generated image of the beat, not a flat vector or icon. "
            "text_readable is true only when every on-screen word is fully visible and unobstructed. "
            f"Topic: {topic_title}. Beat: {beat_text}."
        )
        payload = {
            "model": self.client.model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": "Return valid JSON only."},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/jpeg;base64,{encoded}"},
                        },
                    ],
                },
            ],
        }
        import httpx

        self.client.check()
        response = httpx.post(
            f"{self.client.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.client.api_key}"},
            json=payload,
            timeout=60.0,
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        data = _parse_json_object(content)
        return {
            "subject_score": float(data.get("subject_score") or 0),
            "text_score": float(data.get("text_score") or 0),
            "overall_score": float(data.get("overall_score") or 0),
            "photoreal_subject": bool(data.get("photoreal_subject")),
            "text_readable": bool(data.get("text_readable")),
            "detail": scrub_text(str(data.get("detail") or "")),
        }


class MockVisionReviewer:
    def __init__(self, payload: dict | None = None) -> None:
        self.payload = payload or {
            "subject_score": 0.92,
            "text_score": 0.94,
            "overall_score": 0.93,
            "photoreal_subject": True,
            "text_readable": True,
            "detail": "Mock vision review accepted the frame.",
        }
        self.calls: list[dict] = []

    def review_frame(self, *, image_path: Path, beat_text: str, topic_title: str) -> dict:
        self.calls.append(
            {"image_path": str(image_path), "beat_text": beat_text, "topic_title": topic_title}
        )
        return dict(self.payload)
