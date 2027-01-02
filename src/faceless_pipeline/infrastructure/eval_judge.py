from __future__ import annotations

import base64
import os
from collections.abc import Callable
from pathlib import Path

import httpx

from faceless_pipeline.shared_kernel.safe_errors import scrub_text


class HeuristicJudge:
    def score(self, *, script_text: str, hook: str, frame_paths: list[Path]) -> dict:
        words = script_text.split()
        hook_words = hook.split()
        hook_score = 0.8 if 4 <= len(hook_words) <= 14 else 0.4
        clarity = 0.8 if 40 <= len(words) <= 160 else 0.5
        retention = 0.75 if len(words) >= 40 else 0.45
        score = round((hook_score + clarity + retention) / 3, 3)
        vision = "sampled frames were not sent to a vision model"
        if frame_paths:
            vision = f"{len(frame_paths)} frames sampled; vision model unavailable"
        return {
            "score": score,
            "rationale": (
                f"Hook strength {hook_score:.2f}, clarity {clarity:.2f}, "
                f"keep-watching {retention:.2f}. {vision}."
            ),
        }


class LlmJudge:
    def __init__(
        self,
        fallback: HeuristicJudge | None = None,
        model: str | None = None,
        base_url: str | None = None,
        before_request: Callable[[], None] | None = None,
    ) -> None:
        self.fallback = fallback or HeuristicJudge()
        self.model = model or os.getenv("LLM_MODEL", "gpt-4o-mini")
        self.base_url = (base_url or os.getenv("LLM_BASE_URL", "https://api.openai.com/v1")).rstrip("/")
        self.before_request = before_request

    def score(self, *, script_text: str, hook: str, frame_paths: list[Path]) -> dict:
        api_key = os.getenv("LLM_API_KEY", "").strip()
        if not api_key:
            return self.fallback.score(script_text=script_text, hook=hook, frame_paths=frame_paths)
        content: list[dict] = [
            {
                "type": "text",
                "text": (
                    "Score this Short script from 0 to 1 for hook strength, clarity, "
                    "and whether a viewer would keep watching. Return JSON with score and rationale.\n"
                    f"Hook: {hook}\nScript: {script_text}"
                ),
            }
        ]
        for path in frame_paths[:3]:
            encoded = base64.b64encode(path.read_bytes()).decode("ascii")
            content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{encoded}"}})
        # Outside the try, so a refusal is not mistaken for a failed request.
        if self.before_request:
            self.before_request()
        try:
            response = httpx.post(
                self.base_url + "/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": self.model,
                    "response_format": {"type": "json_object"},
                    "messages": [{"role": "user", "content": content}],
                },
                timeout=60.0,
            )
            response.raise_for_status()
            payload = response.json()["choices"][0]["message"]["content"]
            import json

            data = json.loads(payload)
            return {"score": float(data.get("score") or 0.0), "rationale": scrub_text(str(data.get("rationale") or ""))}
        except Exception:
            return self.fallback.score(script_text=script_text, hook=hook, frame_paths=frame_paths)
