import io
import json

import httpx
from PIL import Image

from faceless_pipeline.infrastructure import pack_visuals
from faceless_pipeline.infrastructure.pack_visuals import higgsfield_still


def _png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), (0, 177, 64)).save(buffer, format="PNG")
    return buffer.getvalue()


def test_higgsfield_still_submits_muse_request_and_polls_until_done(monkeypatch):
    monkeypatch.setattr(pack_visuals.time, "sleep", lambda _s: None)
    monkeypatch.delenv("HIGGSFIELD_BASE_URL", raising=False)
    seen: list[httpx.Request] = []
    polls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.method == "POST":
            return httpx.Response(
                200,
                json={
                    "status": "queued",
                    "request_id": "r1",
                    "status_url": "https://api.higgsfield.ai/requests/r1/status",
                },
            )
        if request.url.path.endswith("/status"):
            polls["n"] += 1
            if polls["n"] < 2:
                return httpx.Response(200, json={"status": "in_progress"})
            return httpx.Response(200, json={"status": "completed", "images": [{"url": "https://cdn.example/a.png"}]})
        return httpx.Response(200, content=_png())

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        raw = higgsfield_still("id:secret", "a baseball", client=client)

    assert raw == _png()
    post = seen[0]
    assert str(post.url) == "https://api.higgsfield.ai/meta/muse-image-2.0/text-to-image"
    assert post.headers["Authorization"] == "Key id:secret"
    assert post.headers["Idempotency-Key"]
    assert json.loads(post.content) == {"prompt": "a baseball", "aspect_ratio": "1:1", "resolution": "1k"}


def test_higgsfield_still_returns_none_when_blocked(monkeypatch):
    monkeypatch.setattr(pack_visuals.time, "sleep", lambda _s: None)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(
                200, json={"status": "queued", "status_url": "https://api.higgsfield.ai/requests/r2/status"}
            )
        return httpx.Response(200, json={"status": "nsfw"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert higgsfield_still("id:secret", "a baseball", client=client) is None


def test_pack_still_provider_needs_a_higgsfield_key(monkeypatch, tmp_path, repo_root):
    from faceless_pipeline.stylepacks import load_style_pack

    for name in ("HIGGSFIELD_API_KEY", "HIGGSFIELD_KEY_ID", "HIGGSFIELD_KEY_SECRET"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("XAI_API_KEY", "grok-key-is-not-used")
    pack = load_style_pack("how_its_made", repo_root)
    provider = pack_visuals.PackStillProvider(pack)
    assert provider.acquire(None, tmp_path, None) is None  # type: ignore[arg-type]
    assert pack.images.model == "meta/muse-image-2.0/text-to-image"
    assert pack.images.cost_usd == 0.01
