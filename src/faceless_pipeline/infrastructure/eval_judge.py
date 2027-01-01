from __future__ import annotations

import base64
from pathlib import Path

from faceless_pipeline.infrastructure.llm import _parse_json_object
from faceless_pipeline.infrastructure.llm_providers import llm_client_from_env

DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_MODEL = "gpt-4o-mini"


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
    def __init__(self, fallback: HeuristicJudge | None = None) -> None:
        self.fallback = fallback or HeuristicJudge()

    def score(self, *, script_text: str, hook: str, frame_paths: list[Path]) -> dict:
        client = llm_client_from_env(DEFAULT_BASE_URL, DEFAULT_MODEL)
        if client is None:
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
            mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
            content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{encoded}"}})
        try:
            data = _parse_json_object(client.chat([{"role": "user", "content": content}]))
            return {"score": float(data.get("score") or 0.0), "rationale": str(data.get("rationale") or "")}
        except Exception:
            return self.fallback.score(script_text=script_text, hook=hook, frame_paths=frame_paths)
