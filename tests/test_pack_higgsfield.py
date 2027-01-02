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


def _green_png(color=(0, 177, 64)) -> bytes:
    image = Image.new("RGB", (64, 64), color)
    for x in range(20, 44):
        for y in range(20, 44):
            image.putpixel((x, y), (242, 183, 5))  # a yellow square in the middle
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _need(query="a hand dips a hexagonal wooden pencil into a can of yellow paint", layout="tick_ring"):
    from faceless_pipeline.assets.domain.model import VisualNeed
    from faceless_pipeline.shared_kernel.media import Duration

    return VisualNeed(
        query=query,
        duration=Duration(2.0),
        tags=tuple(query.split()),
        overlay_text="At least four coats of paint",
        layout=layout,
        topic="How a pencil is made pencil",
    )


def test_prompt_keeps_the_topic_core_colour_and_frames_by_recipe(repo_root):
    from faceless_pipeline.stylepacks import load_style_pack

    pack = load_style_pack("how_its_made", repo_root)
    prompt = pack_visuals.image_prompt(pack, _need())
    assert "vivid yellow" in prompt
    assert "crimson" not in prompt
    assert "nothing is cut off by the edges" in prompt
    anchored = pack_visuals.image_prompt(pack, _need(layout="hand_reveal"))
    assert "enter from the bottom" in anchored
    baseball = pack_visuals.image_prompt(pack, _need(query="two hands sew a baseball with red thread"))
    assert "vivid yellow" in baseball  # the video's topic decides, not the words of one line
    assert "never add a finished pencil to an earlier step" in prompt
    assert "show that machine doing the work" in prompt


class _Reviewer:
    def __init__(self, scores):
        self.scores = list(scores)
        self.calls = 0

    def review(self, cutout, *, line, subject, topic):
        self.calls += 1
        assert topic.core_name == "yellow"
        return {"score": self.scores.pop(0), "problem": "small"}


def test_a_weak_still_is_made_once_more_with_the_style_frame(monkeypatch, tmp_path, repo_root):
    from faceless_pipeline.shared_kernel.media import FrameSize
    from faceless_pipeline.stylepacks import load_style_pack

    monkeypatch.setenv("HIGGSFIELD_API_KEY", "id:secret")
    pack = load_style_pack("how_its_made", repo_root)
    calls = []

    def fake_still(token, prompt, **kwargs):
        calls.append({**kwargs, "prompt": prompt})
        return _green_png()

    monkeypatch.setattr(pack_visuals, "higgsfield_still", fake_still)
    monkeypatch.setattr(pack_visuals.PackStillProvider, "_style_reference_url", lambda self, token: "https://cdn/ref.jpg")
    reviewer = _Reviewer([0.4, 0.9])
    provider = pack_visuals.PackStillProvider(pack, reviewer=reviewer)

    clip = provider.acquire(_need(), tmp_path, FrameSize(1080, 1920))

    assert clip is not None
    assert reviewer.calls == 2
    assert len(calls) == 2
    assert calls[0]["model"] == "meta/muse-image-2.0/edit"
    assert calls[0]["image_urls"] == ["https://cdn/ref.jpg"]
    assert [item["score"] for item in provider.reviews] == [0.4, 0.9]
    assert "Fix this problem" not in calls[0]["prompt"]
    assert calls[1]["prompt"].endswith("Fix this problem from the last try: small")
    cutout = Image.open(pack_visuals.cutout_sidecar(clip.path)).convert("RGBA")
    r, g, b, a = cutout.getpixel((cutout.width // 2, cutout.height // 2))
    assert a > 200 and r > 200 and g > 150 and b < 80  # the yellow core colour survives the black-and-white treatment


def test_a_good_still_is_not_remade(monkeypatch, tmp_path, repo_root):
    from faceless_pipeline.shared_kernel.media import FrameSize
    from faceless_pipeline.stylepacks import load_style_pack

    monkeypatch.setenv("HIGGSFIELD_API_KEY", "id:secret")
    pack = load_style_pack("how_its_made", repo_root)
    monkeypatch.setattr(pack_visuals, "higgsfield_still", lambda token, prompt, **kwargs: _green_png())
    monkeypatch.setattr(pack_visuals.PackStillProvider, "_style_reference_url", lambda self, token: "")
    reviewer = _Reviewer([0.85])
    provider = pack_visuals.PackStillProvider(pack, reviewer=reviewer)
    assert provider.acquire(_need(), tmp_path, FrameSize(1080, 1920)) is not None
    assert reviewer.calls == 1


def test_style_frame_upload_uses_a_presigned_url_without_the_api_key():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/files/generate-upload-url":
            return httpx.Response(
                200,
                json={
                    "upload_url": "https://storage.example/put?sig=1",
                    "public_url": "https://cdn.example/ref.jpg",
                    "upload_headers": {"Content-Type": "image/jpeg"},
                },
            )
        return httpx.Response(200)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        url = pack_visuals.upload_input_image("id:secret", b"jpeg", "image/jpeg", client=client)

    assert url == "https://cdn.example/ref.jpg"
    assert seen[0].headers["Authorization"] == "Key id:secret"
    assert seen[1].method == "PUT" and "Authorization" not in seen[1].headers
    assert seen[1].content == b"jpeg"


def test_a_subject_cut_by_the_frame_edge_fades_out_instead_of_ending_in_a_hard_line():
    from faceless_pipeline.stylepacks.imaging import remove_background

    image = Image.new("RGB", (200, 200), (0, 177, 64))
    for x in range(60, 140):
        for y in range(40, 200):  # a sleeve running off the bottom edge
            image.putpixel((x, y), (40, 40, 40))
    hard = remove_background(image)
    soft = remove_background(image, soften_edges=True)
    assert hard.getpixel((hard.width // 2, hard.height - 3))[3] > 200
    assert soft.getpixel((soft.width // 2, soft.height - 3))[3] < 40
    assert soft.getpixel((soft.width // 2, soft.height // 3))[3] > 200


def test_a_wide_picture_for_a_tall_layout_is_made_again(monkeypatch, tmp_path, repo_root):
    from faceless_pipeline.shared_kernel.media import FrameSize
    from faceless_pipeline.stylepacks import load_style_pack

    monkeypatch.setenv("HIGGSFIELD_API_KEY", "id:secret")
    pack = load_style_pack("how_its_made", repo_root)
    prompts = []

    def wide_still(token, prompt, **kwargs):
        prompts.append(prompt)
        image = Image.new("RGB", (200, 100), (0, 177, 64))
        for x in range(10, 190):
            for y in range(30, 70):
                image.putpixel((x, y), (60, 60, 60))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return buffer.getvalue()

    monkeypatch.setattr(pack_visuals, "higgsfield_still", wide_still)
    monkeypatch.setattr(pack_visuals.PackStillProvider, "_style_reference_url", lambda self, token: "")
    provider = pack_visuals.PackStillProvider(pack, reviewer=_AlwaysGood())
    provider.acquire(_need(layout="hero_drop"), tmp_path, FrameSize(1080, 1920))
    assert len(prompts) == 2
    assert "too wide for the tall frame" in prompts[1]
    assert "Tall portrait composition" in prompts[0]


class _AlwaysGood:
    def review(self, cutout, *, line, subject, topic):
        return {"score": 0.95, "problem": ""}
