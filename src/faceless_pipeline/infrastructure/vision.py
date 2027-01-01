from __future__ import annotations

import base64
from pathlib import Path

from faceless_pipeline.infrastructure.llm import OpenAICompatibleClient, _parse_json_object


class LlmVisionReviewer:
    def __init__(self, client: OpenAICompatibleClient) -> None:
        self.client = client

    def review_frame(
        self,
        *,
        image_path: Path,
        beat_text: str,
        topic_title: str,
        reference_path: Path | None = None,
    ) -> dict:
        encoded = base64.b64encode(image_path.read_bytes()).decode("ascii")
        prompt = (
            "Score this vertical short-form frame. Return JSON only with keys "
            "subject_score, text_score, overall_score, photoreal_subject, text_readable, detail"
            + (", style_score" if reference_path else "")
            + ". Scores are 0 to 1. photoreal_subject is true only when the main subject is a real "
            "photograph or photoreal generated image of the beat, not a flat vector or icon. "
            "text_readable is true only when every on-screen word is fully visible and unobstructed. "
            + (
                "The second image is a reference frame of the channel's target style. style_score is how "
                "closely the first frame matches it: palette, type treatment, photo cutout look, layout "
                "and polish. Do not score the reference itself. "
                if reference_path
                else ""
            )
            + f"Topic: {topic_title}. Beat: {beat_text}."
        )
        frame_url = f"data:{_mime(image_path)};base64,{encoded}"
        images = [{"type": "image_url", "image_url": {"url": frame_url}}]
        if reference_path is not None and reference_path.exists():
            reference = base64.b64encode(reference_path.read_bytes()).decode("ascii")
            reference_url = f"data:{_mime(reference_path)};base64,{reference}"
            images.append({"type": "image_url", "image_url": {"url": reference_url}})
        payload = {
            "model": self.client.model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": "Return valid JSON only."},
                {
                    "role": "user",
                    "content": [{"type": "text", "text": prompt}, *images],
                },
            ],
        }
        import httpx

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
            "detail": str(data.get("detail") or ""),
            **({"style_score": float(data.get("style_score") or 0)} if reference_path else {}),
        }


def _mime(path: Path) -> str:
    return "image/png" if path.suffix.lower() == ".png" else "image/jpeg"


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

    def review_frame(
        self,
        *,
        image_path: Path,
        beat_text: str,
        topic_title: str,
        reference_path: Path | None = None,
    ) -> dict:
        self.calls.append(
            {
                "image_path": str(image_path),
                "beat_text": beat_text,
                "topic_title": topic_title,
                "reference_path": str(reference_path) if reference_path else "",
            }
        )
        payload = dict(self.payload)
        if reference_path is not None:
            payload.setdefault("style_score", 0.9)
        return payload
