"""C2b2: a paid request or an upload is recorded before it is sent and never repeated blindly."""

import json
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from faceless_pipeline.assets.application.source_assets import SourceAssets
from faceless_pipeline.assets.domain.cost import CostBudget
from faceless_pipeline.assets.domain.model import VisualNeed
from faceless_pipeline.infrastructure import cinematic_visuals, tts, youtube
from faceless_pipeline.infrastructure.cinematic_visuals import (
    GrokImagineVisualProvider,
    HiggsfieldCinematicProvider,
    KenBurnsVisualProvider,
)
from faceless_pipeline.infrastructure.operation_journal import OperationJournal
from faceless_pipeline.infrastructure.tts import FallbackSpeechSynthesizer, GuardedSynthesizer
from faceless_pipeline.infrastructure.youtube import YoutubePublisher
from faceless_pipeline.publishing.domain.model import PublicationPlan
from faceless_pipeline.shared_kernel.errors import ExternalOperationBlocked, PublishSafetyCheckFailed, RunPaused
from faceless_pipeline.shared_kernel.identity import PlatformId
from faceless_pipeline.shared_kernel.media import Duration, FrameSize

FRAME = FrameSize(1080, 1920)
REQUEST = {"prompt": "a secret prompt"}


def reply(status=200, **options) -> httpx.Response:
    return httpx.Response(status, request=httpx.Request("POST", "https://provider.invalid"), **options)


def bound(run_dir: Path) -> OperationJournal:
    journal = OperationJournal()
    journal.bind(run_dir)
    return journal


def need(query="a ball") -> VisualNeed:
    return VisualNeed(query=query, tags=(), duration=Duration(4.0), visual_prompt=query)


class FakeHttp:
    """Answers every provider call from a script. A step that is an exception is raised."""

    def __init__(self, monkeypatch, *, post=(), get=(), put=()):
        self.steps = {"post": list(post), "get": list(get), "put": list(put)}
        self.sent = []
        for name in self.steps:
            monkeypatch.setattr(httpx, name, self._answer(name))
        monkeypatch.setattr(cinematic_visuals.time, "sleep", lambda seconds: None)

    def _answer(self, name):
        def call(url, **options):
            self.sent.append((name, url))
            steps = self.steps[name]
            step = steps.pop(0) if len(steps) > 1 else steps[0]
            if isinstance(step, Exception):
                raise step
            return step

        return call

    def count(self, name):
        return sum(1 for method, _ in self.sent if method == name)


# The journal


def test_an_operation_is_on_disk_before_it_is_sent_and_stays_open_until_settled(tmp_path):
    operation = bound(tmp_path).operation("higgsfield", REQUEST)
    assert not (tmp_path / "operations.jsonl").exists()
    operation.start(0.30)
    (row,) = map(json.loads, (tmp_path / "operations.jsonl").read_text(encoding="utf-8").splitlines())
    assert (row["event"], row["provider"], row["amount_usd"]) == ("started", "higgsfield", 0.30)
    assert "secret prompt" not in json.dumps(row)
    with pytest.raises(ExternalOperationBlocked, match="higgsfield.*no recorded outcome"):
        bound(tmp_path).require_settled()


@pytest.mark.parametrize("amount", [0.30, 0.0])
def test_a_settled_operation_counts_what_it_cost(tmp_path, amount):
    operation = bound(tmp_path).operation("higgsfield", REQUEST)
    operation.start(0.30)
    operation.fail(amount)
    journal = bound(tmp_path)
    journal.require_settled()
    assert journal.spent_usd == amount
    assert journal.operation("higgsfield", REQUEST).result is None


def test_a_completed_operation_gives_back_its_own_file(tmp_path):
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"paid for")
    operation = bound(tmp_path).operation("higgsfield", REQUEST)
    operation.start(0.30)
    operation.complete(0.30, {"clip_id": "one"}, clip)
    clip.write_bytes(b"overwritten later")
    again = bound(tmp_path).operation("higgsfield", REQUEST)
    assert again.result == {"clip_id": "one"}
    again.restore(tmp_path / "back.mp4")
    assert (tmp_path / "back.mp4").read_bytes() == b"paid for"


@pytest.mark.parametrize("damage", ["delete", "change"])
def test_a_lost_paid_file_blocks_instead_of_buying_again(tmp_path, damage):
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"paid for")
    operation = bound(tmp_path).operation("higgsfield", REQUEST)
    operation.start(0.30)
    operation.complete(0.30, {}, clip)
    (kept,) = (tmp_path / "operations").iterdir()
    kept.unlink() if damage == "delete" else kept.write_bytes(b"other")
    with pytest.raises(ExternalOperationBlocked, match="missing or changed"):
        bound(tmp_path).operation("higgsfield", REQUEST).restore(tmp_path / "back.mp4")


def test_repeats_in_one_attempt_are_separate_and_a_retry_replays_them_in_order(tmp_path):
    journal = bound(tmp_path)
    for name in ("first", "second"):
        operation = journal.operation("higgsfield", REQUEST)
        assert operation.result is None
        operation.start(0.1)
        operation.complete(0.1, {"clip_id": name})
    journal.begin_attempt()
    assert [journal.operation("higgsfield", REQUEST).result["clip_id"] for _ in range(2)] == ["first", "second"]
    journal.begin_attempt("evaluation retry")
    assert journal.operation("higgsfield", REQUEST).result is None


@pytest.mark.parametrize(
    "line",
    ['{"event": "star', "[]", '{"event": "completed", "id": "never-started", "provider": "x", "amount_usd": 0}'],
)
def test_a_damaged_journal_blocks_the_run(tmp_path, line):
    (tmp_path / "operations.jsonl").write_text(line, encoding="utf-8")
    with pytest.raises(ExternalOperationBlocked, match="operations.jsonl"):
        bound(tmp_path)


@pytest.mark.parametrize("amount", [-1, float("nan"), "free", True, None])
def test_an_impossible_amount_blocks_the_run(tmp_path, amount):
    row = {"event": "started", "id": "a", "provider": "higgsfield", "amount_usd": amount}
    (tmp_path / "operations.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    with pytest.raises(ExternalOperationBlocked, match="operations.jsonl"):
        bound(tmp_path)


# Paid visuals


@pytest.fixture
def keys(monkeypatch):
    monkeypatch.setenv("HIGGSFIELD_API_KEY", "fixture-key")
    monkeypatch.setenv("XAI_API_KEY", "fixture-key")


def test_a_bought_clip_is_not_bought_again_after_a_restart(tmp_path, offline, keys, monkeypatch):
    http = FakeHttp(
        monkeypatch, post=[reply(json={"video_url": "https://cdn.invalid/a.mp4"})], get=[reply(content=b"clip")]
    )
    budget = CostBudget(cap_usd=1.5)
    first = HiggsfieldCinematicProvider(budget, bound(tmp_path)).acquire(need(), tmp_path / "one", FRAME)
    journal = bound(tmp_path)
    second = HiggsfieldCinematicProvider(budget, journal).acquire(need(), tmp_path / "two", FRAME)
    assert http.count("post") == 1
    assert (second.clip_id, second.path.read_bytes()) == (first.clip_id, b"clip")
    assert budget.spent_usd == journal.spent_usd == pytest.approx(0.30)
    assert "cdn.invalid" not in (tmp_path / "operations.jsonl").read_text(encoding="utf-8")


def test_the_saved_video_model_is_used_instead_of_the_environment(tmp_path, offline, keys, monkeypatch):
    monkeypatch.setenv("HIGGSFIELD_VIDEO_MODEL", "other/model")
    http = FakeHttp(monkeypatch, post=[reply(401)])
    provider = HiggsfieldCinematicProvider(CostBudget(1.5), bound(tmp_path))
    provider.model = "saved/model"
    assert provider.acquire(need(), tmp_path, FRAME) is None
    assert http.sent == [("post", "https://api.higgsfield.ai/saved/model")]


@pytest.mark.parametrize("error", [httpx.ConnectError("down"), reply(401), reply(422), reply(429)])
def test_a_request_that_was_never_accepted_falls_through_for_free(tmp_path, offline, keys, monkeypatch, error):
    FakeHttp(monkeypatch, post=[error])
    journal, budget = bound(tmp_path), CostBudget(1.5)
    assert HiggsfieldCinematicProvider(budget, journal).acquire(need(), tmp_path, FRAME) is None
    journal.require_settled()
    assert journal.spent_usd == budget.spent_usd == 0


@pytest.mark.parametrize(
    ("post", "get"),
    [
        (httpx.ReadTimeout("slow"), reply()),
        (reply(500), reply()),
        (reply(json={}), reply()),
        (reply(content=b"not json"), reply()),
        (reply(json={"request_id": "r1"}), httpx.ReadTimeout("slow")),
        (reply(json={"request_id": "r1"}), reply(json={"status": "queued"})),
        (reply(json={"video_url": "https://cdn.invalid/a.mp4"}), reply(404)),
    ],
    ids=["timeout", "server error", "no id", "not json", "poll timeout", "never finishes", "lost download"],
)
@pytest.mark.parametrize("name", ["higgsfield", "grok_imagine"])
def test_an_unclear_outcome_stops_instead_of_paying_someone_else(
    tmp_path, offline, keys, monkeypatch, name, post, get
):
    if name == "grok_imagine":
        # The still succeeds, then the video request has the unclear outcome.
        if isinstance(post, httpx.Response) and "video_url" in post.text:
            get = [reply(json={"status": "done", "video": {"url": "https://cdn.invalid/a.mp4"}}), get]
        steps = [reply(json={"data": [{"url": "https://cdn.invalid/still.png"}]}), post]
        provider_type = GrokImagineVisualProvider
    else:
        steps, provider_type = [post], HiggsfieldCinematicProvider
    http = FakeHttp(monkeypatch, post=steps, get=get if isinstance(get, list) else [get])
    budget = CostBudget(1.5)
    chain = {name: provider_type(budget, bound(tmp_path)), "next": KenBurnsVisualProvider(budget)}
    assets = SourceAssets(library_repo=None, synthesizer=None, providers=chain, music=None)
    with pytest.raises(ExternalOperationBlocked) as caught:
        assets._acquire_new(need(), tmp_path, FRAME, [name, "next"], 0)
    assert caught.value.retryable is False
    assert http.count("post") == len(steps)
    with pytest.raises(ExternalOperationBlocked):
        bound(tmp_path).require_settled()


def test_a_failed_generation_is_counted_as_spent(tmp_path, offline, keys, monkeypatch):
    FakeHttp(monkeypatch, post=[reply(json={"request_id": "r1"})], get=[reply(json={"status": "failed"})])
    journal, budget = bound(tmp_path), CostBudget(1.5)
    assert HiggsfieldCinematicProvider(budget, journal).acquire(need(), tmp_path, FRAME) is None
    journal.require_settled()
    assert journal.spent_usd == budget.spent_usd == pytest.approx(0.30)


def test_a_still_paid_for_before_a_refused_video_is_counted(tmp_path, offline, keys, monkeypatch):
    FakeHttp(monkeypatch, post=[reply(json={"data": [{"url": "https://cdn.invalid/s.png"}]}), reply(422)])
    journal, budget = bound(tmp_path), CostBudget(1.5)
    assert GrokImagineVisualProvider(budget, journal).acquire(need(), tmp_path, FRAME) is None
    journal.require_settled()
    assert journal.spent_usd == budget.spent_usd == pytest.approx(0.02)


def test_an_unaffordable_clip_is_never_requested(tmp_path, offline, keys, monkeypatch):
    http = FakeHttp(monkeypatch, post=[reply()])
    budget = CostBudget(cap_usd=1.5, spent_usd=1.4)
    assert HiggsfieldCinematicProvider(budget, bound(tmp_path)).acquire(need(), tmp_path, FRAME) is None
    assert http.sent == []


# Paid voices


class PaidVoice:
    max_usd_per_1k_bytes = 10.0
    sent_text = staticmethod(str)

    def __init__(self, error=None):
        self.error, self.calls = error, 0

    def synthesize(self, *, text, voice_id, destination, target_duration):
        self.calls += 1
        if self.error:
            raise self.error
        return tts.MockSpeechSynthesizer().synthesize(
            text=text, voice_id=voice_id, destination=destination, target_duration=target_duration
        )


def speak(adapter, destination):
    return adapter.synthesize(
        text="one two three", voice_id="rex", destination=destination, target_duration=Duration(2.0)
    )


def test_a_paid_voice_is_reused_after_a_restart(tmp_path):
    paid = PaidVoice()
    first = speak(GuardedSynthesizer("xai_tts", paid, {}, bound(tmp_path), CostBudget(1.5)), tmp_path / "voice.wav")
    original = first.path.read_bytes()
    first.path.unlink()
    second = speak(GuardedSynthesizer("xai_tts", paid, {}, bound(tmp_path), CostBudget(1.5)), tmp_path / "voice.wav")
    assert paid.calls == 1
    assert second == first
    assert second.path.read_bytes() == original


def test_an_unclear_paid_voice_stops_the_fallback_and_a_refused_one_does_not(tmp_path):
    slow = PaidVoice(httpx.ReadTimeout("slow"))
    unclear = GuardedSynthesizer("xai_tts", slow, {}, bound(tmp_path / "a"), CostBudget(1.5))
    with pytest.raises(ExternalOperationBlocked):
        speak(FallbackSpeechSynthesizer([("xai_tts", unclear), ("mock", PaidVoice())]), tmp_path / "a.wav")
    refusal = httpx.HTTPStatusError("no", request=reply().request, response=reply(401))
    refused = GuardedSynthesizer("xai_tts", PaidVoice(refusal), {}, bound(tmp_path / "b"), CostBudget(1.5))
    free = PaidVoice()
    speak(FallbackSpeechSynthesizer([("xai_tts", refused), ("mock", free)]), tmp_path / "b.wav")
    assert free.calls == 1


# Uploads


@pytest.fixture
def cut(tmp_path):
    video = tmp_path / "cut.mp4"
    video.write_bytes(b"video")
    return PublicationPlan(
        platform_id=PlatformId("youtube_shorts"),
        video_path=video,
        title="A title",
        description="",
        tags=(),
        privacy="private",
        made_for_kids=False,
        category_id="22",
        dry_run=False,
    )


def channel():
    return reply(json={"items": [{"id": "UC1", "snippet": {"customUrl": "@one"}}]})


def stored():
    return reply(json={"items": [{"status": {"privacyStatus": "private"}, "snippet": {"channelId": "UC1"}}]})


@pytest.fixture
def signed_in(monkeypatch, offline):
    monkeypatch.setattr(youtube, "_refresh_access_token", lambda **_: "token")


def upload(run_dir, plan):
    return YoutubePublisher(expected_handle="@one", journal=bound(run_dir)).publish(plan)


SESSION = reply(headers={"Location": "https://upload.invalid/session"})


def test_a_finished_upload_is_checked_again_and_not_sent_again(tmp_path, signed_in, cut, monkeypatch):
    http = FakeHttp(
        monkeypatch, post=[SESSION], put=[reply(json={"id": "vid1"})], get=[channel(), stored(), channel(), stored()]
    )
    first = upload(tmp_path, cut)
    assert upload(tmp_path, cut) == first
    assert (http.count("put"), http.count("get")) == (1, 4)


def test_rules_are_checked_after_signing_in_and_before_the_file_is_sent(tmp_path, signed_in, cut, monkeypatch):
    http = FakeHttp(monkeypatch, post=[SESSION], put=[], get=[channel()])
    journal = bound(tmp_path)

    def refuse(provider, amount):
        raise RunPaused(f"{provider} {amount}")

    journal.before_start = refuse
    with pytest.raises(RunPaused, match="youtube_upload 0.0"):
        YoutubePublisher(expected_handle="@one", journal=journal).publish(cut)
    assert (http.count("post"), http.count("put"), journal.records) == (1, 0, {})


def test_a_different_cut_is_not_uploaded_twice(tmp_path, signed_in, cut, monkeypatch):
    http = FakeHttp(monkeypatch, post=[SESSION], put=[reply(json={"id": "vid1"})], get=[channel(), stored(), channel()])
    upload(tmp_path, cut)
    cut.video_path.write_bytes(b"another cut")
    with pytest.raises(ExternalOperationBlocked, match="already uploaded"):
        upload(tmp_path, cut)
    assert http.count("put") == 1


def test_an_upload_found_wrong_afterwards_is_still_remembered(tmp_path, signed_in, cut, monkeypatch):
    http = FakeHttp(
        monkeypatch, post=[SESSION], put=[reply(json={"id": "vid1"})], get=[channel(), reply(json={"items": []})]
    )
    with pytest.raises(PublishSafetyCheckFailed, match="could not be found"):
        upload(tmp_path, cut)
    http.steps["get"] = [channel(), reply(json={"items": []})]
    with pytest.raises(PublishSafetyCheckFailed, match="could not be found"):
        upload(tmp_path, cut)
    assert http.count("put") == 1


@pytest.mark.parametrize("put", [httpx.ReadTimeout("slow"), reply(500), reply(json={})])
def test_an_unclear_upload_blocks_the_next_one(tmp_path, signed_in, cut, monkeypatch, put):
    http = FakeHttp(monkeypatch, post=[SESSION], put=[put], get=[channel()])
    for _ in range(2):
        with pytest.raises(ExternalOperationBlocked):
            upload(tmp_path, cut)
    assert http.count("put") == 1


@pytest.mark.parametrize("post", [httpx.ReadTimeout("slow"), reply(503), reply(403)])
def test_an_upload_that_never_began_may_be_tried_again(tmp_path, signed_in, cut, monkeypatch, post):
    http = FakeHttp(
        monkeypatch, post=[post, SESSION], put=[reply(json={"id": "vid1"})], get=[channel(), channel(), stored()]
    )
    with pytest.raises(httpx.HTTPError):
        upload(tmp_path, cut)
    assert upload(tmp_path, cut).remote_id == "vid1"
    assert http.count("put") == 1


def test_an_upload_to_the_wrong_channel_is_never_started(tmp_path, signed_in, cut, monkeypatch):
    FakeHttp(monkeypatch, get=[reply(json={"items": [{"id": "UC2", "snippet": {"customUrl": "@two"}}]})])
    with pytest.raises(PublishSafetyCheckFailed, match="stopped before sending"):
        upload(tmp_path, cut)
    bound(tmp_path).require_settled()
    assert not (tmp_path / "operations.jsonl").exists()


@pytest.mark.parametrize(("planned", "expected"), [("@two", "@one"), ("@two", "")])
def test_the_sign_in_must_be_for_the_account_the_video_was_approved_for(
    tmp_path, signed_in, cut, monkeypatch, planned, expected
):
    http = FakeHttp(monkeypatch, get=[channel()])
    publisher = YoutubePublisher(expected_handle=expected, journal=bound(tmp_path))
    with pytest.raises(PublishSafetyCheckFailed, match="stopped before sending"):
        publisher.publish(replace(cut, account_handle=planned))
    assert (http.count("post"), http.count("put")) == (0, 0)


def test_a_cut_that_changed_after_approval_is_not_sent(tmp_path, signed_in, cut, monkeypatch):
    http = FakeHttp(monkeypatch, post=[SESSION], put=[reply(json={"id": "vid1"})], get=[channel()])
    with pytest.raises(PublishSafetyCheckFailed, match="changed after it was approved"):
        upload(tmp_path, replace(cut, video_sha256="0" * 64))
    assert (http.count("post"), http.count("put")) == (0, 0)
