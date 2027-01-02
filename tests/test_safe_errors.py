"""Nothing a provider says in an error may put a key or a signed address into a run's files. All keys are fake."""

import copy
import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from faceless_pipeline.assets.application.source_assets import SourceAssets
from faceless_pipeline.assets.domain.model import VisualNeed
from faceless_pipeline.infrastructure.eval_judge import LlmJudge
from faceless_pipeline.infrastructure.llm import OpenAICompatibleClient
from faceless_pipeline.infrastructure.log_redaction import RedactingFilter
from faceless_pipeline.infrastructure.plan_store import _require_safe
from faceless_pipeline.infrastructure.tts import FallbackSpeechSynthesizer
from faceless_pipeline.infrastructure.vision import LlmVisionReviewer
from faceless_pipeline.interfaces import cli
from faceless_pipeline.orchestration.handoff import HandoffDocument, HandoffStore
from faceless_pipeline.orchestration.orchestrator import PipelineOrchestrator
from faceless_pipeline.planning.domain.resolved import PlanArtifactRejected
from faceless_pipeline.shared_kernel.errors import (
    ProvidersFailed,
    PublishIncomplete,
    PublishSafetyCheckFailed,
    RunPaused,
)
from faceless_pipeline.shared_kernel.media import Duration, FrameSize
from faceless_pipeline.shared_kernel.safe_errors import safe_detail
from test_destination_assets import SHORTS, TIKTOK
from test_destination_publishing import own_words as own_words  # noqa: PLC0414 - shared fixture
from test_destination_publishing import paid as paid  # noqa: PLC0414 - shared fixture
from test_destination_publishing import root as root  # noqa: PLC0414 - shared fixture
from test_destination_publishing import rows, run
from test_destination_publishing import stories as stories  # noqa: PLC0414 - shared fixture
from test_destination_publishing import world as world  # noqa: PLC0414 - shared fixture

FIXTURES = Path(__file__).parent / "fixtures"
KEY = "fake-env-secret-value"
SIGNED = "https://user:fake-pass@upload.invalid/session?upload_id=fake-signature&key=fake-query-key"
BODY = "fake-response-body"
SECRETS = (KEY, "fake-pass", "fake-signature", "fake-query-key", BODY, "fake-bearer")
TEXT = f"{BODY} for {SIGNED} with {KEY} and Bearer fake-bearer"


def refused():
    request = httpx.Request("PUT", SIGNED, headers={"Authorization": "Bearer fake-bearer"})
    return httpx.HTTPStatusError(TEXT, request=request, response=httpx.Response(403, request=request, text=BODY))


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setenv("FIXTURE_API_KEY", KEY)


def assert_clean(*texts):
    for text in texts:
        assert [secret for secret in SECRETS if secret in text] == []


def saved_files(run_dir):
    names = [run_dir / "handoff.json", run_dir / "operations.jsonl", *(run_dir / "publishing").glob("*.json")]
    return [path.read_text(encoding="utf-8") for path in names if path.exists()]


def test_a_foreign_error_keeps_its_kind_and_our_own_keeps_its_scrubbed_message():
    assert safe_detail(refused()) == "HTTPStatusError 403"
    assert safe_detail(OSError(TEXT)) == "OSError"
    ours = safe_detail(RunPaused(f"Stopped at {SIGNED} with {KEY}"))
    assert ours == "Stopped at [address at upload.invalid] with [redacted]"


def test_a_bearer_token_is_hidden_to_its_last_character():
    assert safe_detail(RunPaused("Bearer fake/opaque+token~1== was refused")) == "Bearer [redacted] was refused"


def test_a_chain_of_failed_providers_names_kinds_only(tmp_path, caplog):
    class Broken:
        def synthesize(self, **_):
            raise refused()

        def acquire(self, *_):
            raise refused()

    with pytest.raises(ProvidersFailed, match="edge_tts: HTTPStatusError 403") as voice:
        FallbackSpeechSynthesizer([("edge_tts", Broken())]).synthesize(
            text="a", voice_id="v", destination=tmp_path / "v", target_duration=Duration(1)
        )
    assets = SourceAssets.__new__(SourceAssets)
    assets.providers = {"pexels": Broken()}
    need = VisualNeed(query="a ball", duration=Duration(1), tags=())
    with pytest.raises(ProvidersFailed, match="pexels: HTTPStatusError 403") as visual:
        assets._acquire_new(need, tmp_path, FrameSize(1080, 1920), ["pexels"], 0)
    assert_clean(str(voice.value), str(visual.value), caplog.text)


def test_the_store_scrubs_errors_that_were_added_as_text(tmp_path):
    handoff = HandoffDocument(
        run_id="r", niche="n", platforms=[SHORTS], style="s", voice="v", cost_mode="quality", dry_run=True
    )
    handoff.errors.append(f"Kept: {SIGNED} {KEY} Bearer fake-bearer")
    HandoffStore(tmp_path).write(handoff)
    text = (tmp_path / "handoff.json").read_text(encoding="utf-8")
    assert "Kept: [address at upload.invalid]" in text
    assert_clean(text)


@pytest.mark.parametrize("stage", ["_research", "_script", "_assets", "_production", "_quality"])
def test_a_provider_error_in_any_stage_is_saved_without_its_text(world, monkeypatch, stage):
    def fail(self, handoff, run_dir, store):
        raise refused()

    monkeypatch.setattr(PipelineOrchestrator, stage, fail)
    store = run(world, error=httpx.HTTPStatusError)
    assert store.read().errors == ["HTTPStatusError 403"]
    assert_clean(*saved_files(store.run_dir))


@pytest.mark.parametrize("platforms", [f"{SHORTS}", f"{SHORTS},{TIKTOK}"])
@pytest.mark.parametrize("moment", ["prepare", "send", "confirm"])
@pytest.mark.parametrize(
    "error", [refused(), httpx.ReadTimeout(TEXT), PublishSafetyCheckFailed(f"Wrong at {SIGNED} {KEY}")]
)
def test_an_upload_error_is_saved_without_its_text(world, platforms, moment, error):
    world.at[moment, SHORTS] = error
    expected = PublishIncomplete if TIKTOK in platforms else Exception
    store = run(world, "--platforms", platforms, error=expected)
    receipt = rows(store)[SHORTS]
    assert receipt["status"] in {"failed", "unclear", "uploaded_unconfirmed"}
    assert receipt["detail"] and json.loads(store.path.read_text(encoding="utf-8"))["errors"]
    assert_clean(*saved_files(store.run_dir))


def places(value, path=()):
    """The way to every text in a saved file, and to every mapping a name could be added to."""
    if isinstance(value, str):
        yield path, "value"
    elif isinstance(value, dict | list):
        if isinstance(value, dict):
            yield path, "name"
        for key, item in value.items() if isinstance(value, dict) else enumerate(value):
            yield from places(item, (*path, key))


def with_key(payload, path, kind):
    changed = copy.deepcopy(payload)
    at = changed
    for step in path if kind == "name" else path[:-1]:
        at = at[step]
    if kind == "name":
        at[f"x{KEY}x"] = "value"
    else:
        at[path[-1]] = f"before {KEY} after"
    return changed


def test_no_plan_field_accepts_a_key_of_this_environment():
    payload = json.loads((FIXTURES / "resolved_plan_v1_1.json").read_text(encoding="utf-8"))
    _require_safe(payload)
    found = list(places(payload))
    assert len(found) > 100
    for path, kind in found:
        with pytest.raises(PlanArtifactRejected, match="credential of this environment") as error:
            _require_safe(with_key(payload, path, kind))
        assert_clean(str(error.value))


def test_no_handoff_field_accepts_a_key_of_this_environment(world):
    store = run(world)
    payload = store.read().to_json()
    before = store.path.read_bytes()
    tried = set()
    for path, kind in places(payload):
        if path[:1] == ("errors",):
            continue
        changed = with_key(payload, path, kind)
        with pytest.raises(RunPaused, match="contains a credential") as error:
            store.write(SimpleNamespace(to_json=lambda changed=changed: copy.deepcopy(changed)))
        assert_clean(str(error.value))
        tried.add(path[:1])
    assert {(name,) for name in ("topic", "channel", "research", "script", "assets", "evaluation", "plan")} <= tried
    assert store.path.read_bytes() == before


@pytest.mark.parametrize("text", [KEY, SIGNED])
def test_a_secret_in_the_requested_topic_stops_the_run_before_anything_is_saved(workspace, capsys, text):
    command = ["--channel", "forged_story", "--dry-run", "--root", str(workspace), "--topic", f"About {text}"]
    assert cli.command(command) == 1
    shown = capsys.readouterr()
    assert "execution.topic contains a" in shown.err
    saved = [path for path in (workspace / "runs").rglob("*") if path.is_file()]
    assert not [path for path in saved if path.name == "handoff.json" or path.parent.name == "plans"]
    assert_clean(shown.out, shown.err, *(path.read_text(encoding="utf-8") for path in saved))


def chained():
    try:
        raise refused()
    except httpx.HTTPError as exc:
        raise ValueError(TEXT) from exc


def test_a_log_record_keeps_neither_addresses_nor_a_traceback():
    try:
        chained()
    except ValueError:
        record = logging.LogRecord("x", logging.ERROR, "x", 1, "HTTP Request: PUT %s", (SIGNED,), sys.exc_info())
    record.stack_info = TEXT
    RedactingFilter().filter(record)
    text = logging.Formatter().format(record)
    assert text == "HTTP Request: PUT [address at upload.invalid] (ValueError)"


@pytest.mark.parametrize("error", [chained, KeyboardInterrupt], ids=["chained", "interrupted"])
def test_the_command_prints_no_foreign_text_or_chain(monkeypatch, capsys, error):
    def fail(_):
        try:
            chained()
        except ValueError:
            if error is chained:
                raise
            raise KeyboardInterrupt from None

    monkeypatch.setattr(cli, "main", fail)
    assert cli.command([]) == (1 if error is chained else 130)
    shown = capsys.readouterr()
    assert shown.out == ""
    assert shown.err.startswith("Error: ValueError at interfaces/cli.py:" if error is chained else "Interrupted")
    assert_clean(shown.err)


def test_the_command_names_a_bad_config_field_without_its_value(workspace, capsys):
    path = workspace / "configs" / "voices.yaml"
    path.write_text(f"voices:\n  narrator: '{SIGNED}'\n", encoding="utf-8")
    assert cli.command(["--list-channels", "--root", str(workspace)]) == 1
    error = capsys.readouterr().err
    assert error.startswith("Error: ValidationError in schema_version, voices.narrator at config/loader.py:")
    assert_clean(error)


REFUSING_PROVIDER = """
import runpy, sys, time
import httpx
time.sleep = lambda _: None
def refuse(self, request):
    return httpx.Response(403, request=request, text="fake-response-body")
httpx.HTTPTransport.handle_request = refuse
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def test_a_real_process_shows_and_saves_no_secret_when_a_provider_refuses(workspace, repo_root):
    """The real entry point, log setup and httpx logging. Only the transport is replaced."""
    keys = [f"YOUTUBE_FORGED_STORY_{name}" for name in ("CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN")]
    environment = {**os.environ, **dict.fromkeys([*keys, "LLM_API_KEY"], KEY), "LLM_BASE_URL": SIGNED}
    command = [sys.executable, "-c", REFUSING_PROVIDER, str(repo_root / "pipeline.py"), "--live"]
    done = subprocess.run(
        [*command, "--channel", "forged_story", "--root", str(workspace)],
        env=environment, capture_output=True, text=True, timeout=60,
    )
    assert done.returncode == 1, done.stderr
    assert "HTTP Request: POST [address at upload.invalid]" in done.stderr
    assert "Error: HTTPStatusError 403 at infrastructure/llm.py:" in done.stderr
    assert "Traceback" not in done.stderr
    saved = [path for path in (workspace / "runs").rglob("*") if path.is_file()]
    assert {"handoff.json"} < {path.name for path in saved}
    assert any(path.parent.name == "plans" for path in saved)
    assert_clean(done.stdout, done.stderr, *(path.read_text(encoding="utf-8") for path in saved))


def test_answers_that_go_into_reports_are_scrubbed(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", KEY)
    frame = tmp_path / "frame.jpg"
    frame.write_bytes(b"frame")
    leak = f"Seen at {SIGNED} with {KEY}"
    answer = json.dumps({"score": 1, "rationale": leak, "detail": leak})

    def post(url, **_):
        payload = {"choices": [{"message": {"content": answer}}]}
        return httpx.Response(200, request=httpx.Request("POST", url), json=payload)

    monkeypatch.setattr(httpx, "post", post)
    judged = LlmJudge(base_url="https://llm.invalid").score(script_text="a", hook="b", frame_paths=[])
    reviewed = LlmVisionReviewer(OpenAICompatibleClient(KEY, "https://llm.invalid", "m")).review_frame(
        image_path=frame, beat_text="a", topic_title="b"
    )
    assert judged["rationale"] == reviewed["detail"] == "Seen at [address at upload.invalid] with [redacted]"
