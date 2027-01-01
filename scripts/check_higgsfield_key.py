"""Check that the Higgsfield API key works by making one style pack still.

Run by the "Higgsfield key check" workflow. It never prints the key: only
whether each part is set, its length, and what an auth error points to.
One image costs about $0.01 from the Higgsfield API balance.
"""

from __future__ import annotations

import json
import os
import sys
import time
import uuid
from pathlib import Path

import httpx

from faceless_pipeline.infrastructure.cinematic_visuals import _higgsfield_token
from faceless_pipeline.infrastructure.pack_visuals import _image_url
from faceless_pipeline.stylepacks import load_style_pack
from faceless_pipeline.stylepacks.imaging import remove_background, treat


def _redact(text: str) -> str:
    for name in ("HIGGSFIELD_KEY_ID", "HIGGSFIELD_KEY_SECRET", "HIGGSFIELD_API_KEY"):
        value = os.getenv(name, "").strip()
        if value:
            text = text.replace(value, "***")
    return text[:400]


def describe_key() -> None:
    key_id = os.getenv("HIGGSFIELD_KEY_ID", "")
    secret = os.getenv("HIGGSFIELD_KEY_SECRET", "")
    combined = os.getenv("HIGGSFIELD_API_KEY", "")
    parts = (("HIGGSFIELD_KEY_ID", key_id), ("HIGGSFIELD_KEY_SECRET", secret), ("HIGGSFIELD_API_KEY", combined))
    for name, value in parts:
        note = "set" if value.strip() else "not set"
        if value.strip():
            note += f", {len(value.strip())} characters"
            if value != value.strip():
                note += ", has spaces or a line break at an end"
            if ":" in value:
                note += ", contains ':'"
        print(f"{name}: {note}")
    if key_id.strip() and key_id.strip() == secret.strip():
        print("Warning: the key id and the secret are the same value.")


def main(out_dir: Path) -> int:
    describe_key()
    token = _higgsfield_token()
    if not token:
        print("FAIL: no Higgsfield key found in the secrets.")
        return 1
    pack = load_style_pack("how_its_made", Path.cwd())
    prompt = pack.images.prompt.format(
        subject="a brand new white baseball with red stitches, seams facing the camera",
        accent_detail=pack.palette.for_topic("baseball").accent_detail,
    )
    base = (os.getenv("HIGGSFIELD_BASE_URL", "").strip() or "https://api.higgsfield.ai").rstrip("/")
    headers = {"Authorization": f"Key {token}", "Content-Type": "application/json", "Accept": "application/json"}
    with httpx.Client(timeout=60.0) as http:
        response = http.post(
            f"{base}/{pack.images.model}",
            headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
            json={"prompt": prompt, "aspect_ratio": pack.images.aspect_ratio, "resolution": pack.images.resolution},
        )
        print(f"Submit: HTTP {response.status_code}")
        if response.status_code in (401, 403):
            print("FAIL: Higgsfield turned the key down:", _redact(response.text))
            return 1
        if response.status_code == 402:
            print("FAIL: the API balance looks empty:", _redact(response.text))
            return 1
        if response.status_code >= 400:
            print("FAIL:", _redact(response.text))
            return 1
        payload = response.json()
        status_url = payload.get("status_url") or f"{base}/requests/{payload.get('request_id')}/status"
        deadline = time.monotonic() + 300
        while str(payload.get("status", "")).lower() not in {"completed", "failed", "nsfw", "canceled", "cancelled"}:
            if time.monotonic() > deadline:
                print("FAIL: the image was not ready after 5 minutes.")
                return 1
            time.sleep(3)
            payload = http.get(status_url, headers=headers).json()
        status = str(payload.get("status")).lower()
        print(f"Image status: {status}")
        if status != "completed":
            print("FAIL:", _redact(json.dumps(payload)))
            return 1
        url = _image_url(payload)
        if not url:
            print("FAIL: finished but no image address in the answer.")
            return 1
        raw = http.get(url, timeout=60.0).content
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "still.png").write_bytes(raw)
    from PIL import Image

    image = Image.open(out_dir / "still.png")
    cut = treat(remove_background(image), pack.images.treatment, pack.palette.for_topic("baseball").accent)
    cut.save(out_dir / "cutout.png")
    box = cut.getbbox()
    print(f"Still: {image.size[0]}x{image.size[1]}, cutout box {box}")
    print("PASS: the key works and one still was made and cut out.")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1] if len(sys.argv) > 1 else "higgsfield-check")))
