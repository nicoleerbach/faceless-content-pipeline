"""C2c4: every destination is published on its own evidence, decision and receipt.

Runs start at the command line in live mode, with two fake publishers and no network. The fakes
send through the same upload_once as the YouTube adapter, so the journal and the rules take part.
The checks are replaced by small ones that record the real evidence. test_destination_checks.py
publishes a dry run on the real checks.
"""

import hashlib
import json
from pathlib import Path

import httpx
import pytest

from faceless_pipeline.evaluation.domain.model import EvalCheck, EvaluationReport
from faceless_pipeline.infrastructure.upload_once import upload_once
from faceless_pipeline.interfaces import cli
from faceless_pipeline.orchestration import orchestrator as orchestrator_module
from faceless_pipeline.orchestration.handoff import HandoffStore, QualityHandoff
from faceless_pipeline.orchestration.orchestrator import PipelineOrchestrator, digest_of
from faceless_pipeline.publishing.domain.model import UploadReceipt, upload_provider
from faceless_pipeline.shared_kernel.errors import (
    ExternalOperationBlocked,
    PublishIncomplete,
    PublishSafetyCheckFailed,
    RunPaused,
)
from faceless_pipeline.shared_kernel.identity import PlatformId
from test_destination_assets import (
    CHANNEL,
    PRODUCTION,
    SHORTS,
    TIKTOK,
    fake_render,
    make_legacy,
    read,
    rewind,
)
from test_destination_assets import own_words as own_words  # noqa: PLC0414 - shared fixture
from test_destination_assets import paid as paid  # noqa: PLC0414 - shared fixture
from test_destination_assets import root as root  # noqa: PLC0414 - shared fixture
from test_destination_assets import stories as stories  # noqa: PLC0414 - shared fixture
from test_run_plans import edit

BOTH = [SHORTS, TIKTOK]
HANDLE = "@FixtureStories"
REFUSED = httpx.ConnectError("refused")


def other(platform):
    return next(name for name in BOTH if name != platform)


class FakePublisher:
    def __init__(self, platform_id, journal, log):
        self.platform_id, self.journal, self.log = platform_id, journal, log

    def publish(self, plan):
        self.log.asked.append(self.platform_id)
        video_id = upload_once(
            self.journal, plan, account_id=f"{self.platform_id}-account", prepare=self._prepare, send=self._send
        )
        self.log.act("confirm", self.platform_id)
        answer = self.log.answers.get(self.platform_id, {})
        return UploadReceipt(
            platform_id=PlatformId(answer.get("platform", self.platform_id)),
            status="published",
            remote_id=answer.get("video_id", video_id),
            url=f"https://{self.platform_id}.invalid/{video_id}",
            dry_run=False,
        )

    def _prepare(self):
        self.log.act("prepare", self.platform_id)

    def _send(self, video, _):
        self.log.sent.append((self.platform_id, hashlib.sha256(video).hexdigest()))
        self.log.act("send", self.platform_id)
        return f"{self.platform_id}-video"


class Log:
    def __init__(self):
        self.asked, self.sent, self.evaluated, self.answers, self.at = [], [], [], {}, {}
        self.synthetic, self.fail_evaluation = set(), set()

    def act(self, moment, platform):
        """Runs what the test planned for this moment. An exception is raised each time until removed."""
        planned = self.at.get((moment, platform))
        if isinstance(planned, BaseException):
            raise planned
        if planned:
            planned()

    def uploads(self):
        return [name for name, _ in self.sent]


@pytest.fixture
def world(root, paid, own_words, monkeypatch):
    log = Log()
    fake_render(monkeypatch)
    build = cli.build_services

    def services(*args, **options):
        made = build(*args, **options)
        if not options["dry_run"]:
            made.distribute.publishers = {name: FakePublisher(name, made.journal, log) for name in BOTH}
        return made

    def quality(self, handoff, run_dir, store):
        path = run_dir / "quality" / "report.json"
        path.parent.mkdir(exist_ok=True)
        rows = {
            name: {
                "passed": True,
                "contains_synthetic_media": name in log.synthetic,
                "evidence": digest_of(self._evidence(handoff, name)),
            }
            for name in handoff.platforms
        }
        path.write_text(json.dumps({"passed": True, "results": [], "destinations": rows}), encoding="utf-8")
        handoff.quality = QualityHandoff(
            report_path=str(path), passed=True, contains_synthetic_media=bool(log.synthetic)
        )
        return handoff

    def evaluate(self, handoff, run_dir, platform):
        log.evaluated.append(platform)
        report = EvaluationReport(run_id=handoff.run_id, channel=CHANNEL, style=handoff.style)
        report.add(EvalCheck("fixture", platform not in log.fail_evaluation, 1.0, f"fixture {platform}", "production"))
        report.finalize()
        folder = run_dir / "evaluation" / ("" if platform == handoff.platforms[0] else platform)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "report.json").write_text(json.dumps(report.as_dict()), encoding="utf-8")
        return report

    def production(self, handoff, run_dir, store):
        handoff = PRODUCTION(self, handoff, run_dir, store)
        for name, cut in handoff.production.cuts.items():
            Path(cut.video_path).write_bytes(f"cut for {name}".encode())
        return handoff

    monkeypatch.setattr(cli, "build_services", services)
    monkeypatch.setattr(PipelineOrchestrator, "_production", production)
    monkeypatch.setattr(PipelineOrchestrator, "_quality", quality)
    monkeypatch.setattr(PipelineOrchestrator, "_evaluate_destination", evaluate)
    monkeypatch.setattr(orchestrator_module, "write_review_packet", lambda **_: None)
    # Only in this disposable workspace. No checked-in config is touched.
    edit(root, "channels", {"channels": {CHANNEL: {"handle": HANDLE, "require_approval": False}}})
    edit(root, "platforms", {"accounts": {TIKTOK: {"enabled": True, "privacy": "unlisted"}}})
    log.root = root
    return log


def run(world, *options, error=None, match=None, mode="--live"):
    command = ["--channel", CHANNEL, mode, "--root", str(world.root), *options]
    if error:
        with pytest.raises(error, match=match):
            cli.main(command)
    else:
        assert cli.main(command) == 0
    (path,) = (world.root / "runs").glob("*/handoff.json")
    return HandoffStore(path.parent)


def again(world, store, *options, **expected):
    world.asked.clear()
    return run(world, "--resume", store.run_dir.name, *options, **expected)


def rows(store, name="receipts"):
    return {row["platform"]: row for row in read(store.run_dir / "publishing" / f"{name}.json")}


def statuses(store):
    return {name: row["status"] for name, row in rows(store).items()}


def before_publishing(monkeypatch, change):
    """Changes the saved run once, after its checks and before anything is decided."""
    publish, done = PipelineOrchestrator._publish, []

    def changed(self, handoff, run_dir, store):
        if not done:
            done.append(True)
            change(handoff)
        return publish(self, handoff, run_dir, store)

    monkeypatch.setattr(PipelineOrchestrator, "_publish", changed)


# Own evidence, own decision, own receipt


def test_each_destination_has_its_own_decision_upload_and_receipt(world):
    store = run(world)
    handoff, receipts, decisions = store.read(), rows(store), rows(store, "eligibility")
    assert (handoff.status, statuses(store)) == ("logged", dict.fromkeys(BOTH, "published"))
    assert world.uploads() == BOTH
    for name in BOTH:
        receipt, bound = receipts[name], handoff.evaluation.bindings[name]
        video = Path(handoff.production.cuts[name].video_path).read_bytes()
        assert receipt["remote_id"] == f"{name}-video"
        assert receipt["video_sha256"] == hashlib.sha256(video).hexdigest() == dict(world.sent)[name]
        assert HANDLE in receipt["account"]
        for part in ("platform", "account", "video_sha256", "metadata_sha256"):
            assert receipt[part] == bound[part] == decisions[name][part]
        assert (decisions[name]["eligible"], decisions[name]["reasons"]) == (True, [])
    for part in ("account", "video_sha256", "metadata_sha256", "url"):
        assert receipts[SHORTS][part] != receipts[TIKTOK][part]
    assert [receipts[name]["privacy"] for name in BOTH] == ["private", "unlisted"]
    lines = [json.loads(line) for line in (store.run_dir / "operations.jsonl").read_text().splitlines()]
    sent = [(row["provider"], row["event"]) for row in lines if row["provider"].endswith("_upload")]
    assert sent == [(name, event) for name in ("youtube_upload", "tiktok_upload") for event in ("started", "completed")]


def _edit_json(path, change):
    payload = read(path)
    change(payload)
    Path(path).write_text(json.dumps(payload), encoding="utf-8")


def no_evaluation(handoff, name):
    Path(handoff.evaluation.reports[name]).unlink()


def no_binding(handoff, name):
    handoff.evaluation.bindings.pop(name)


def failed_evaluation(handoff, name):
    _edit_json(handoff.evaluation.reports[name], lambda payload: payload.update(passed=False))


def edited_evaluation(handoff, name):
    _edit_json(handoff.evaluation.reports[name], lambda payload: payload.update(judge_rationale="edited"))


def borrowed_evaluation(handoff, name):
    """The other destination's pass, in full, under this name."""
    evaluation = handoff.evaluation
    for field in (evaluation.reports, evaluation.bindings, evaluation.evidence):
        field[name] = field[other(name)]


def no_quality(handoff, name):
    _edit_json(handoff.quality.report_path, lambda payload: payload["destinations"].pop(name))


def failed_quality(handoff, name):
    _edit_json(handoff.quality.report_path, lambda payload: payload["destinations"][name].update(passed=False))


def borrowed_quality(handoff, name):
    _edit_json(
        handoff.quality.report_path,
        lambda payload: payload["destinations"].update({name: payload["destinations"][other(name)]}),
    )


def another_cut(handoff, name):
    Path(handoff.production.cuts[name].video_path).write_bytes(b"another cut")


def another_title(handoff, name):
    _edit_json(handoff.script.scripts[name], lambda payload: payload.update(title="Another title"))


@pytest.mark.parametrize("refused", BOTH)
@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (no_evaluation, "no evaluation of its own"),
        (no_binding, "does not cover the current platform"),
        (failed_evaluation, "evaluation did not pass"),
        (edited_evaluation, "does not cover the current report"),
        (borrowed_evaluation, "does not cover the current platform"),
        (no_quality, "no quality result of its own"),
        (failed_quality, "quality checks did not pass"),
        (borrowed_quality, "quality result is for an earlier version"),
        (another_cut, "does not cover the current video"),
        (another_title, "does not cover the current metadata"),
    ],
    ids=lambda value: getattr(value, "__name__", ""),
)
def test_a_pass_for_one_destination_never_authorizes_the_other(world, monkeypatch, refused, change, reason):
    before_publishing(monkeypatch, lambda handoff: change(handoff, refused))
    store = run(world, error=PublishIncomplete, match=f"{refused} blocked .*{reason}")
    assert world.uploads() == [other(refused)]
    assert statuses(store) == {refused: "blocked", other(refused): "published"}
    decisions = rows(store, "eligibility")
    assert {name: row["eligible"] for name, row in decisions.items()} == {refused: False, other(refused): True}
    assert rows(store)[refused]["remote_id"] is None
    # Resuming makes the checks again, and then sends only what was refused.
    assert store.read().status == "partially_complete"
    world.evaluated.clear()
    again(world, store)
    assert refused in world.evaluated or change in (no_quality, failed_quality, borrowed_quality)
    assert (store.read().status, world.uploads()) == ("logged", [other(refused), refused])


@pytest.mark.parametrize("failing", BOTH)
def test_a_failed_evaluation_blocks_only_its_destination(world, failing):
    world.fail_evaluation = {failing}
    store = run(world, error=PublishIncomplete, match=failing)
    assert store.read().status == "partially_complete"
    assert world.uploads() == [other(failing)]
    assert statuses(store) == {failing: "blocked", other(failing): "published"}


def test_an_ai_disclosure_belongs_to_the_destination_that_needs_it(world):
    world.synthetic = {TIKTOK}
    receipts = rows(run(world))
    assert [receipts[name]["contains_synthetic_media"] for name in BOTH] == [False, True]


# Rules read again just before each upload


def channel_rule(**change):
    return lambda root, name: edit(root, "channels", {"channels": {CHANNEL: change}})


def account_rule(**change):
    return lambda root, name: edit(root, "platforms", {"accounts": {name: change}})


RULES = [
    (account_rule(enabled=False), "account is disabled"),
    (account_rule(channel_label="second"), "configured account changed"),
    (channel_rule(require_approval=True), "now requires approval"),
    (channel_rule(handle="@SomeoneElse"), "channel is now @SomeoneElse"),
    (channel_rule(content={"min_length_sec": 75}), "70.00s, below the required 75s"),
    (channel_rule(platforms=["instagram"]), "unknown platform"),
    (lambda root, name: edit(root, "evaluation", {"defaults": {"judge": {"min_score": 0.99}}}), "current rules"),
    (lambda root, name: edit(root, "pipeline", {"quality": {"min_text_contrast": 9}}), "current rules"),
    (lambda root, name: (root / "configs" / "channels.yaml").write_text("{"), "[Ss]topped before|be confirmed"),
]
NAMES = [
    "disabled", "other account", "approval", "handle", "floor", "dropped", "rubric", "quality limits", "unreadable"
]


@pytest.mark.parametrize(("change", "reason"), RULES, ids=NAMES)
def test_a_rule_that_changes_during_the_first_upload_stops_the_second(world, change, reason):
    world.at["send", SHORTS] = lambda: change(world.root, TIKTOK)
    store = run(world, error=PublishIncomplete, match=reason)
    assert world.uploads() == [SHORTS]
    assert statuses(store) == {SHORTS: "published", TIKTOK: "blocked"}
    assert upload_provider(TIKTOK) not in (store.run_dir / "operations.jsonl").read_text()


@pytest.mark.parametrize("platform", BOTH)
@pytest.mark.parametrize(("change", "reason"), RULES, ids=NAMES)
def test_a_rule_that_changes_after_the_decision_stops_that_upload(world, platform, change, reason):
    """The decision was yes. The adapter has signed in and is about to send."""
    world.at["prepare", platform] = lambda: change(world.root, platform)
    store = run(world, error=PublishIncomplete, match=reason)
    assert platform not in world.uploads()
    assert rows(store)[platform]["status"] == "blocked"


def test_evidence_that_changes_after_the_decision_stops_that_upload(world):
    def spoil():
        (path,) = (world.root / "runs").glob("*/evaluation/tiktok/report.json")
        path.unlink()

    world.at["prepare", TIKTOK] = spoil
    store = run(world, error=PublishIncomplete, match="no evaluation of its own")
    assert (world.uploads(), statuses(store)[TIKTOK]) == ([SHORTS], "blocked")


def test_only_the_account_that_is_disabled_is_held_back(world):
    world.at["prepare", SHORTS] = lambda: account_rule(enabled=False)(world.root, SHORTS)
    store = run(world, error=PublishIncomplete, match=f"{SHORTS} blocked")
    assert statuses(store) == {SHORTS: "blocked", TIKTOK: "published"}


def test_an_account_without_a_handle_is_not_posted_to(world):
    channel_rule(handle="")(world.root, None)
    run(world, error=PublishIncomplete, match="no handle to confirm")
    assert world.sent == []


# One platform fails


@pytest.mark.parametrize("failing", BOTH)
def test_one_platform_failing_leaves_the_other_published_and_is_tried_again_alone(world, failing):
    world.at["send", failing] = REFUSED
    store = run(world, error=PublishIncomplete, match=f"{failing} failed .ConnectError.")
    assert statuses(store) == {failing: "failed", other(failing): "published"}
    assert store.read().publish.statuses == statuses(store)
    assert world.uploads().count(other(failing)) == 1
    # It can be resumed, and the day already counts the video that is up.
    assert store.read().status == "partially_complete"
    assert len((world.root / "runs" / "cadence.jsonl").read_text().splitlines()) == 1
    kept = rows(store)[other(failing)]
    world.at.clear()
    world.sent.clear()
    again(world, store)
    assert (world.asked, world.uploads()) == ([failing], [failing])
    assert rows(store)[other(failing)] == kept
    assert (store.read().status, statuses(store)) == ("logged", dict.fromkeys(BOTH, "published"))
    assert len((world.root / "runs" / "cadence.jsonl").read_text().splitlines()) == 1


@pytest.mark.parametrize("unclear", BOTH)
def test_an_unclear_upload_blocks_the_run_until_a_person_settles_it(world, unclear):
    world.at["send", unclear] = httpx.ReadTimeout("slow")
    store = run(world, error=PublishIncomplete, match=f"{unclear} unclear")
    assert statuses(store) == {unclear: "unclear", other(unclear): "published"}
    world.at.clear()
    world.sent.clear()
    for option in ([], ["--force"]):
        again(world, store, *option, error=ExternalOperationBlocked, match="no recorded outcome")
    assert world.sent == []
    journal = store.run_dir / "operations.jsonl"
    started = next(
        row for row in map(json.loads, journal.read_text().splitlines()) if row["provider"] == upload_provider(unclear)
    )
    with journal.open("a") as file:
        file.write(json.dumps({**started, "event": "failed"}) + "\n")
    again(world, store)
    assert (world.uploads(), store.read().status) == ([unclear], "logged")


# Interrupted


@pytest.mark.parametrize("platform", BOTH)
def test_a_run_killed_before_sending_continues_with_what_is_left(world, platform):
    world.at["prepare", platform] = KeyboardInterrupt()
    store = run(world, error=KeyboardInterrupt)
    done = BOTH[: BOTH.index(platform)]
    assert world.uploads() == done
    world.at.clear()
    again(world, store)
    assert (world.uploads(), world.asked) == (BOTH, BOTH[BOTH.index(platform) :])
    assert statuses(store) == dict.fromkeys(BOTH, "published")


@pytest.mark.parametrize("platform", BOTH)
def test_a_run_killed_while_sending_is_never_sent_again(world, platform):
    world.at["send", platform] = KeyboardInterrupt()
    store = run(world, error=KeyboardInterrupt)
    sent = list(world.sent)
    world.at.clear()
    again(world, store, error=ExternalOperationBlocked, match=upload_provider(platform))
    assert world.sent == sent


@pytest.mark.parametrize("platform", BOTH)
def test_a_run_killed_before_the_receipt_gets_it_without_a_second_upload(world, platform):
    world.at["confirm", platform] = KeyboardInterrupt()
    store = run(world, error=KeyboardInterrupt)
    world.at.clear()
    again(world, store)
    assert world.uploads() == BOTH
    assert {name: row["remote_id"] for name, row in rows(store).items()} == {name: f"{name}-video" for name in BOTH}


# Receipt identity


def test_an_upload_that_cannot_be_confirmed_keeps_its_id_and_is_not_repeated(world):
    world.at["confirm", TIKTOK] = PublishSafetyCheckFailed("not found afterwards")
    store = run(world, error=PublishIncomplete, match="not found afterwards")
    receipt = rows(store)[TIKTOK]
    assert (receipt["status"], receipt["remote_id"]) == ("uploaded_unconfirmed", f"{TIKTOK}-video")
    world.at.clear()
    again(world, store)
    assert (world.asked, world.uploads()) == ([TIKTOK], BOTH)
    assert statuses(store)[TIKTOK] == "published"


@pytest.mark.parametrize("answer", [{"platform": SHORTS}, {"video_id": "youtube-video"}], ids=["platform", "video"])
def test_a_receipt_for_something_else_is_not_accepted(world, answer):
    world.answers[TIKTOK] = answer
    store = run(world, error=PublishIncomplete, match=f"{TIKTOK} uploaded_unconfirmed")
    receipt = rows(store)[TIKTOK]
    assert (receipt["remote_id"], receipt["url"]) == (f"{TIKTOK}-video", None)
    assert statuses(store)[SHORTS] == "published"


@pytest.mark.parametrize("change", [another_cut, another_title], ids=["cut", "metadata"])
def test_what_changed_after_its_upload_is_not_posted_again_and_the_receipt_says_what_was(world, change):
    world.at["send", TIKTOK] = REFUSED
    store = run(world, error=PublishIncomplete)
    before = rows(store)[SHORTS]
    change(store.read(), SHORTS)
    world.at.clear()
    world.sent.clear()
    again(world, store, error=PublishIncomplete, match=f"{SHORTS} uploaded_unconfirmed .*with a different")
    assert world.uploads() == [TIKTOK]
    receipt = rows(store)[SHORTS]
    for part in ("remote_id", "account", "video_sha256", "metadata_sha256"):
        assert receipt[part] == before[part]


def test_another_account_behind_the_sign_in_is_refused(world):
    store = run(world)
    rewind(store, "evaluation_complete")
    (store.run_dir / "publishing" / "receipts.json").unlink()
    lines = (store.run_dir / "operations.jsonl").read_text()
    (store.run_dir / "operations.jsonl").write_text(lines.replace(f"{TIKTOK}-account", "someone-else"))
    world.sent.clear()
    again(world, store, error=PublishIncomplete, match="different account_id")
    assert world.sent == []


# Older runs, dry runs and skipped destinations


def legacy(store, platforms=None):
    handoff = store.read()
    evaluation = {**handoff.evaluation.model_dump(), "bindings": {}, "evidence": {}, "reports": {}}
    _edit_json(handoff.quality.report_path, lambda payload: payload.pop("destinations"))
    (store.run_dir / "publishing" / "receipts.json").unlink(missing_ok=True)
    (store.run_dir / "operations.jsonl").unlink()
    (store.run_dir.parent / "cadence.jsonl").unlink(missing_ok=True)
    make_legacy(store, status="evaluation_complete", publish=None, evaluation=evaluation, **(platforms or {}))


def test_an_older_run_with_one_destination_is_rechecked_before_publishing(world):
    store = run(world, "--platforms", SHORTS)
    legacy(store)
    world.sent.clear()
    world.evaluated.clear()
    again(world, store, error=RunPaused, match="earlier version")
    assert (world.uploads(), world.evaluated, store.read().status) == ([], [], "production_complete")
    again(world, store)
    assert (world.uploads(), world.evaluated, store.read().status) == ([SHORTS], [SHORTS], "logged")
    assert rows(store)[SHORTS]["remote_id"] == f"{SHORTS}-video"


@pytest.mark.parametrize("report", ["quality", "evaluation"])
def test_an_older_run_with_one_destination_still_needs_its_pass(world, report):
    store = run(world, "--platforms", SHORTS)
    legacy(store)
    _edit_json(getattr(store.read(), report).report_path, lambda payload: payload.update(passed=False))
    world.sent.clear()
    again(world, store, error=RunPaused, match="did not pass")
    assert world.sent == []


def test_an_older_run_with_two_destinations_is_checked_again_before_either_is_sent(world):
    # Without a plan, this account has only its own config to take a handle from.
    account_rule(channel_handle=HANDLE)(world.root, TIKTOK)
    store = run(world)
    legacy(store)
    world.sent.clear()
    again(world, store, error=PublishIncomplete, match=f"{SHORTS} blocked .*{TIKTOK} blocked")
    assert world.sent == []
    world.evaluated.clear()
    again(world, store)
    assert (world.evaluated, world.uploads()) == (BOTH, BOTH)


def test_one_destination_still_fails_as_it_used_to(world):
    world.at["send", SHORTS] = REFUSED
    store = run(world, "--platforms", SHORTS, error=httpx.ConnectError)
    assert (store.read().status, statuses(store)) == ("failed", {SHORTS: "failed"})
    # Tried as often as before.
    assert len(world.sent) == store_retries(world.root)


def store_retries(root):
    from faceless_pipeline.config.loader import load_catalog

    return load_catalog(root).pipeline.runtime.retries


def test_a_disabled_destination_is_skipped_and_takes_nothing_from_the_other(world):
    account_rule(enabled=False)(world.root, TIKTOK)
    store = run(world)
    assert statuses(store) == {SHORTS: "published", TIKTOK: "skipped"}
    assert rows(store, "eligibility")[TIKTOK]["eligible"] is False
    assert (rows(store)[TIKTOK]["remote_id"], world.asked) == (None, [SHORTS])
    saved = "".join(
        path.read_text()
        for path in (world.root / "runs" / "warehouse").rglob("*")
        if path.is_file() and TIKTOK in path.read_text()
    )
    found = [row for row in _dicts(saved) if row.get("platform") == TIKTOK]
    assert found and all(row.get("video_id") != f"{SHORTS}-video" for row in found)


def _dicts(text):
    """Every JSON object in a text, at any depth."""
    decoder, index, found = json.JSONDecoder(), 0, []
    while (index := min((i for i in (text.find("{", index), text.find("[", index)) if i >= 0), default=-1)) >= 0:
        value, index = decoder.raw_decode(text, index)
        queue = [value]
        while queue:
            item = queue.pop()
            if isinstance(item, dict):
                found.append(item)
                queue.extend(item.values())
            elif isinstance(item, list):
                queue.extend(item)
    return found


def test_a_dry_run_decides_for_each_destination_and_sends_nothing(world):
    store = run(world, mode="--dry-run")
    receipts = rows(store)
    assert all(row["dry_run"] and row["url"] is None for row in receipts.values())
    assert {name: row["eligible"] for name, row in rows(store, "eligibility").items()} == dict.fromkeys(BOTH, True)
    assert (world.asked, world.sent) == ([], [])


def test_an_upload_of_either_destination_rules_out_starting_over(world):
    world.at["send", SHORTS] = REFUSED
    store = run(world, error=PublishIncomplete)
    assert statuses(store)[TIKTOK] == "published"
    again(world, store, "--force", error=ExternalOperationBlocked, match="already uploaded")


def test_a_receipt_is_not_explained_by_the_other_destinations_upload(world):
    world.at["send", TIKTOK] = REFUSED
    store = run(world, error=PublishIncomplete)
    _edit_json(store.run_dir / "publishing" / "receipts.json", lambda items: items[1].update(remote_id="x"))
    world.sent.clear()
    again(world, store, error=ExternalOperationBlocked, match="already show an upload")
    assert world.sent == []


def test_completed_upload_is_not_repeated_when_legacy_checks_are_unbound(world):
    store = run(world, "--platforms", SHORTS)
    rewind(store, "evaluation_complete")
    handoff = store.read()
    _edit_json(handoff.quality.report_path, lambda payload: payload.pop("destinations"))
    handoff.evaluation.reports.clear()
    handoff.evaluation.evidence.clear()
    handoff.evaluation.bindings.clear()
    store.write(handoff)
    world.sent.clear()
    world.asked.clear()
    again(world, store)
    assert world.sent == world.asked == []
    assert rows(store)[SHORTS]["remote_id"] == f"{SHORTS}-video"


@pytest.mark.parametrize("platforms", [(SHORTS,), (SHORTS, TIKTOK)], ids=["single", "multiple"])
def test_pre_plan_serialized_handoffs_are_rechecked_before_upload(world, platforms):
    # Match the actual C2 base schema: newer keys are absent, not empty defaults.
    if len(platforms) > 1:
        account_rule(channel_handle=HANDLE)(world.root, TIKTOK)
    store = run(world, "--platforms", SHORTS) if len(platforms) == 1 else run(world)
    legacy(store)
    payload = json.loads(store.path.read_text())
    for key in ("plan", "preview"):
        payload.pop(key, None)
    payload["assets"].pop("packs", None)
    for cut in payload["production"]["cuts"].values():
        cut.pop("pack_sha256", None)
    payload["quality"].pop("failed", None)
    for key in ("reports", "failed", "retry_stages", "evidence", "bindings"):
        payload["evaluation"].pop(key, None)
    store.path.write_text(json.dumps(payload))
    assert "plan" not in payload and "bindings" not in payload["evaluation"]
    world.sent.clear()
    world.evaluated.clear()
    error = RunPaused if len(platforms) == 1 else PublishIncomplete
    reason = "earlier version" if len(platforms) == 1 else "no quality result of its own"
    again(world, store, error=error, match=reason)
    assert world.uploads() == [] and world.evaluated == []
    again(world, store)
    assert world.evaluated == list(platforms)
    assert world.uploads() == list(platforms)
    assert store.read().status == "logged"
