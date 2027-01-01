from pathlib import Path

import httpx
import pytest

from faceless_pipeline.infrastructure import youtube
from faceless_pipeline.infrastructure.youtube import YoutubePublisher
from faceless_pipeline.orchestration.retry import with_retries
from faceless_pipeline.publishing.domain.model import PublicationPlan
from faceless_pipeline.shared_kernel.errors import PublishSafetyCheckFailed
from faceless_pipeline.shared_kernel.identity import PlatformId

CHANNEL_ID = "UC-forged"


def _response(method: str, url: str, *, json=None, headers=None) -> httpx.Response:
    return httpx.Response(200, json=json, headers=headers, request=httpx.Request(method, url))


class FakeYoutube:
    """Stands in for the YouTube API so no request leaves the test."""

    def __init__(self, *, handle="@ForgedStory", channels=1, stored_privacy="private", stored_channel=CHANNEL_ID):
        self.handle = handle
        self.channels = channels
        self.stored_privacy = stored_privacy
        self.stored_channel = stored_channel
        self.uploads = 0

    def get(self, url, params=None, headers=None, timeout=None):
        if url.endswith("/channels"):
            items = [{"id": CHANNEL_ID, "snippet": {"customUrl": self.handle}} for _ in range(self.channels)]
            return _response("GET", url, json={"items": items})
        if url.endswith("/videos"):
            item = {"status": {"privacyStatus": self.stored_privacy}, "snippet": {"channelId": self.stored_channel}}
            return _response("GET", url, json={"items": [item]})
        raise AssertionError(f"unexpected GET {url}")

    def post(self, url, params=None, headers=None, content=None, timeout=None):
        return _response("POST", url, headers={"Location": "https://upload.example/session"})

    def put(self, url, headers=None, content=None, timeout=None):
        self.uploads += 1
        return _response("PUT", url, json={"id": "vid123"})


@pytest.fixture
def plan(tmp_path: Path) -> PublicationPlan:
    video = tmp_path / "cut.mp4"
    video.write_bytes(b"video")
    return PublicationPlan(
        platform_id=PlatformId("youtube_shorts"),
        video_path=video,
        title="How a baseball is made",
        description="",
        tags=(),
        privacy="private",
        made_for_kids=False,
        category_id="22",
        dry_run=False,
    )


def _install(monkeypatch, fake: FakeYoutube) -> None:
    monkeypatch.setattr(youtube, "_refresh_access_token", lambda **_: "token")
    monkeypatch.setattr(youtube.httpx, "get", fake.get)
    monkeypatch.setattr(youtube.httpx, "post", fake.post)
    monkeypatch.setattr(youtube.httpx, "put", fake.put)


def test_upload_goes_through_when_channel_and_privacy_match(monkeypatch, plan):
    fake = FakeYoutube(handle="@forgedstory")
    _install(monkeypatch, fake)
    receipt = YoutubePublisher(expected_handle="@ForgedStory").publish(plan)
    assert receipt.remote_id == "vid123"
    assert fake.uploads == 1


def test_wrong_channel_stops_before_any_upload(monkeypatch, plan):
    fake = FakeYoutube(handle="@SomeoneElse")
    _install(monkeypatch, fake)
    with pytest.raises(PublishSafetyCheckFailed, match="before sending"):
        YoutubePublisher(expected_handle="@ForgedStory").publish(plan)
    assert fake.uploads == 0


def test_sign_in_with_several_channels_stops_before_upload(monkeypatch, plan):
    fake = FakeYoutube(channels=2)
    _install(monkeypatch, fake)
    with pytest.raises(PublishSafetyCheckFailed):
        YoutubePublisher(expected_handle="@ForgedStory").publish(plan)
    assert fake.uploads == 0


def test_video_that_lands_public_fails_the_check(monkeypatch, plan):
    fake = FakeYoutube(stored_privacy="public")
    _install(monkeypatch, fake)
    with pytest.raises(PublishSafetyCheckFailed, match="Check YouTube Studio"):
        YoutubePublisher(expected_handle="@ForgedStory").publish(plan)


def test_video_on_another_channel_fails_the_check(monkeypatch, plan):
    fake = FakeYoutube(stored_channel="UC-other")
    _install(monkeypatch, fake)
    with pytest.raises(PublishSafetyCheckFailed):
        YoutubePublisher(expected_handle="@ForgedStory").publish(plan)


def test_failed_safety_check_is_not_retried(monkeypatch, plan):
    fake = FakeYoutube(stored_privacy="public")
    _install(monkeypatch, fake)
    publisher = YoutubePublisher(expected_handle="@ForgedStory")
    with pytest.raises(PublishSafetyCheckFailed):
        with_retries(lambda: publisher.publish(plan), attempts=3, backoff_sec=0, label="publish")
    assert fake.uploads == 1


def test_forged_story_publisher_expects_its_own_handle(repo_root, monkeypatch):
    from faceless_pipeline.config.loader import load_catalog

    channel = load_catalog(repo_root).channel("forged_story")
    assert channel.handle == "@ForgedStory"
