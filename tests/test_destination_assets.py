"""C2c2: every destination has its own voiceover, captions and asset pack.

Runs start at the command line and make assets for real. Live runs here use a fixture key
and a fake HTTP layer, so the paid adapters, the journal and the budget all take part.
"""

import io
import json
import subprocess
import wave
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from faceless_pipeline.assets.application.sharing import digest_of
from faceless_pipeline.evaluation.domain.model import EvalCheck, EvaluationReport
from faceless_pipeline.infrastructure.composition import _earlier_spending
from faceless_pipeline.infrastructure.llm import MockScriptComposer
from faceless_pipeline.infrastructure.music import LibraryMusicCatalog
from faceless_pipeline.infrastructure.operation_journal import OperationJournal
from faceless_pipeline.infrastructure.tts import MockSpeechSynthesizer
from faceless_pipeline.interfaces import cli
from faceless_pipeline.orchestration import retry
from faceless_pipeline.orchestration.handoff import HandoffStore, QualityHandoff
from faceless_pipeline.orchestration.orchestrator import PipelineOrchestrator
from faceless_pipeline.production.application.render_cut import RenderMasterCut
from faceless_pipeline.production.domain.model import MasterCut
from faceless_pipeline.shared_kernel.errors import ExternalOperationBlocked, RunPaused
from faceless_pipeline.shared_kernel.identity import PlatformId
from faceless_pipeline.shared_kernel.media import Duration, FrameSize
from test_run_plans import edit
from test_run_plans import stories as stories  # noqa: PLC0414 - shared fixture

CHANNEL = "fixture_stories"
SHORTS, TIKTOK = "youtube_shorts", "tiktok"
PRODUCTION = PipelineOrchestrator._production


class Providers:
    """Answers for the paid voice and video services, and counts what was bought."""

    def __init__(self):
        self.voices, self.videos = [], []
        self.seconds = {"calm": 9, "es": 6}
        self.fail = None

    def post(self, url, *, json, **_):
        if self.fail:
            self.fail(url, json)
        request = httpx.Request("POST", url)
        if "tts" in url:
            self.voices.append((json["voice_id"], json["text"].replace(" [pause]", "")))
            return httpx.Response(200, request=request, content=_wav(self.seconds[json["voice_id"]]))
        self.videos.append((json["prompt"], json["duration"]))
        return httpx.Response(200, request=request, json={"video_url": f"https://cdn.invalid/{len(self.videos)}"})

    def get(self, url, **_):
        return httpx.Response(200, request=httpx.Request("GET", url), content=url.encode())

    def bought(self):
        return len(self.voices), len(self.videos)


def _wav(seconds):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(8000)
        file.writeframes(b"\0\0" * 8000 * seconds)
    return buffer.getvalue()


def _stop(self, handoff, run_dir, store):
    raise RunPaused("stop before production")


@pytest.fixture
def root(stories, monkeypatch):
    folder = stories / "references" / CHANNEL
    folder.mkdir(parents=True)
    (folder / "wave.md").write_text(
        "The wave meant for someone else\n\nYou wave back at a stranger who was greeting the person behind you.\n",
        encoding="utf-8",
    )
    edit(stories, "niches", {"niches": {"fixture_awkward_stories": {"script": {"cta": "Tell me yours."}}}})
    monkeypatch.setattr(PipelineOrchestrator, "_production", _stop)
    monkeypatch.setattr(cli, "secrets_ready_for_live", lambda *_: True)
    monkeypatch.setattr(retry.time, "sleep", lambda seconds: None)
    return stories


@pytest.fixture
def paid(root, monkeypatch):
    """Both voices and all visuals are bought, with room in the budget."""
    fake = Providers()
    monkeypatch.setattr(httpx, "post", fake.post)
    monkeypatch.setattr(httpx, "get", fake.get)
    monkeypatch.delenv("FACELESS_TTS")
    monkeypatch.setenv("XAI_API_KEY", "fixture-key")
    monkeypatch.setenv("HIGGSFIELD_API_KEY", "fixture-key")
    voice = {"provider": "xai_tts", "piper_model": None}
    edit(
        root,
        "voices",
        {
            "voices": {
                "narrator_calm": {**voice, "provider_voice_id": "calm"},
                "fixture_narrator_es": {**voice, "provider_voice_id": "es"},
            }
        },
    )
    style = {
        "cost_cap_usd": 50,
        "higgsfield_upgrade": True,
        "visual_fallback_chain": ["library", "higgsfield", "procedural"],
    }
    edit(root, "styles", {"styles": {"dark_cinematic": style}})
    edit(root, "pipeline", {"providers": {"visuals": {"max_usd_per_video": 50}}})
    edit(root, "channels", {"channels": {CHANNEL: {"cost_cap_usd": 50}}})
    return fake


@pytest.fixture
def own_words(monkeypatch):
    """Gives the tiktok script its own second line. Without this the mock writer repeats itself."""
    compose = MockScriptComposer.compose

    def write(self, **request):
        script = compose(self, **request)
        if request["platform_id"] == TIKTOK:
            script.beats[1] = replace(script.beats[1], text="You wave back at somebody who never saw you.")
        return script

    monkeypatch.setattr(MockScriptComposer, "compose", write)


def same_settings(root, **change):
    """The second destination in the first one's voice and length, except as given."""
    voice = change.get("voice", "narrator_calm")
    language = "en-US" if voice == "narrator_calm" else "es-US"
    override = {"voice": voice, "language": language, "target_length_sec": 90, **change}
    edit(root, "channels", {"channels": {CHANNEL: {"content": {"platform_overrides": {TIKTOK: override}}}}})


def start(root, *options, mode="--live", error=RunPaused, match="stop before production"):
    with pytest.raises(error, match=match):
        cli.main(["--channel", CHANNEL, mode, "--root", str(root), *options])
    (path,) = (root / "runs").glob("*/handoff.json")
    return HandoffStore(path.parent)


def resume(root, store, **options):
    return start(root, "--resume", store.run_dir.name, **options)


def packs(store):
    return {name: read(path) for name, path in store.read().assets.packs.items()}


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def script_lines(store, name):
    return [beat["text"] for beat in read(store.read().script.scripts[name])["beats"]]


def captions(pack):
    blocks = Path(pack["captions_path"]).read_text(encoding="utf-8").strip().split("\n\n")
    return [block.splitlines()[2] for block in blocks], blocks[-1].splitlines()[1].split(" --> ")[1]


def spent(store):
    rows = [json.loads(line) for line in (store.run_dir / "operations.jsonl").read_text().splitlines()]
    return round(sum(row["amount_usd"] for row in rows if row["event"] != "started"), 4)


def rewind(store, status="script_complete", **change):
    payload = read(store.path)
    payload.update(status=status, errors=[], **change)
    store.path.write_text(json.dumps(payload), encoding="utf-8")


def snapshot(folder):
    return {path: (path.stat().st_mtime_ns, path.read_bytes()) for path in folder.iterdir() if path.is_file()}


# Distinct destinations


def test_each_destination_speaks_captions_and_shows_its_own_script(root, paid, own_words):
    store = start(root)
    handoff, made = store.read(), packs(store)
    lines = {name: script_lines(store, name) for name in (SHORTS, TIKTOK)}
    assert lines[SHORTS] != lines[TIKTOK]
    assert paid.voices == [("calm", " ".join(lines[SHORTS])), ("es", " ".join(lines[TIKTOK]))]
    assert captions(made[SHORTS]) == (lines[SHORTS], "00:00:09,000")
    assert captions(made[TIKTOK]) == (lines[TIKTOK], "00:00:06,000")
    # Three shots each, as long as that destination's own voice needs.
    assert [seconds for _, seconds in paid.videos] == [3, 3, 3, 2, 2, 2]
    assert handoff.assets.packs == {
        SHORTS: str(store.run_dir / "assets" / "pack.json"),
        TIKTOK: str(store.run_dir / "assets" / TIKTOK / "pack.json"),
    }
    assert handoff.assets.pack_path == handoff.assets.packs[SHORTS]
    assert made[SHORTS]["voiceover_path"] != made[TIKTOK]["voiceover_path"]
    assert not {clip["path"] for clip in made[SHORTS]["clips"]} & {clip["path"] for clip in made[TIKTOK]["clips"]}
    assert made[TIKTOK]["cost"]["spent_usd"] == pytest.approx(spent(store))


def test_the_length_of_each_destination_reaches_its_voice(root):
    """The mock voice speaks for as long as it is asked to. Clips of the same name must not replace each other."""
    made = packs(start(root))
    assert {name: pack["voiceover"]["duration_sec"] for name, pack in made.items()} == {SHORTS: 90, TIKTOK: 80}
    for pack in made.values():
        for clip in pack["clips"]:
            assert _seconds(clip["path"]) == pytest.approx(clip["duration_sec"], abs=0.1)
    ids = [{clip["clip_id"] for clip in pack["clips"]} for pack in made.values()]
    assert not ids[0] & ids[1]


def _seconds(path):
    command = ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path]
    return float(subprocess.run(command, check=True, capture_output=True, text=True).stdout)


def test_each_cut_is_made_from_its_own_pack(root, paid, own_words, monkeypatch):
    rendered = fake_render(monkeypatch)
    monkeypatch.setattr(PipelineOrchestrator, "_production", PRODUCTION)
    monkeypatch.setattr(PipelineOrchestrator, "_quality", _stop)
    store = start(root)
    assert [(name, pack["voiceover_path"]) for name, pack in rendered] == [
        (name, pack["voiceover_path"]) for name, pack in packs(store).items()
    ]


def fake_render(monkeypatch):
    rendered = []

    def execute(self, *, pack_payload, platform_id, destination_dir, **_):
        rendered.append((platform_id, pack_payload))
        destination_dir.mkdir(parents=True, exist_ok=True)
        video = destination_dir / f"{platform_id}.mp4"
        video.write_bytes(b"cut")
        return MasterCut(PlatformId(platform_id), video, video, Duration(70), FrameSize(1080, 1920))

    monkeypatch.setattr(RenderMasterCut, "execute", execute)
    return rendered


# Shared assets


def test_destinations_with_the_same_inputs_share_one_pack(root, paid):
    same_settings(root)
    store = start(root)
    handoff = store.read()
    assert paid.bought() == (1, 3)
    assert set(handoff.assets.packs.values()) == {handoff.assets.pack_path}
    assert not (store.run_dir / "assets" / TIKTOK).exists()


@pytest.mark.parametrize(
    ("change", "bought", "why"),
    [
        ({"target_length_sec": 80}, (1, 3), "the paid voice has no length setting, so the recording is the same"),
        ({"voice": "fixture_narrator_es"}, (2, 6), "another voice has other timing"),
    ],
)
def test_only_requests_with_the_same_inputs_are_not_bought_again(root, paid, change, bought, why):
    same_settings(root, **change)
    store = start(root)
    assert paid.bought() == bought, why
    assert len(set(store.read().assets.packs.values())) == 2


def test_another_frame_shares_the_recording_but_not_the_visuals(root, paid):
    same_settings(root)
    edit(root, "platforms_specs", {"platforms": {TIKTOK: {"width": 720, "height": 1280}}})
    store = start(root)
    made = packs(store)
    voices = [Path(pack["voiceover_path"]) for pack in made.values()]
    assert voices[0] != voices[1] and voices[0].read_bytes() == voices[1].read_bytes()
    # The provider's request does not name the frame, so its result is replayed and not bought again.
    assert paid.bought() == (1, 3)


def test_a_free_voice_records_the_same_words_once(root, monkeypatch):
    same_settings(root)
    edit(root, "platforms_specs", {"platforms": {TIKTOK: {"width": 720, "height": 1280}}})
    spoken, synthesize = [], MockSpeechSynthesizer.synthesize

    def watch(self, **request):
        spoken.append(request["text"])
        return synthesize(self, **request)

    monkeypatch.setattr(MockSpeechSynthesizer, "synthesize", watch)
    made = packs(start(root, "--target-length", "20", mode="--dry-run"))
    assert len(spoken) == 1
    words = [Path(pack["alignment_path"]) for pack in made.values()]
    assert words[0] != words[1] and words[0].read_bytes() == words[1].read_bytes()


def test_the_same_shot_is_shared_when_only_one_line_differs(root, paid, own_words):
    same_settings(root)
    made = packs(start(root))
    clips = [[clip["clip_id"] for clip in pack["clips"]] for pack in made.values()]
    assert clips[0] == clips[1]
    assert made[TIKTOK]["reused_clip_ids"] == clips[0]
    assert paid.bought() == (2, 3)


# Resume


def test_a_restart_keeps_finished_packs_and_buys_nothing_twice(root, paid, own_words, monkeypatch):
    bed = LibraryMusicCatalog.bed_for

    def killed(self, *, destination, **options):
        if destination.parent.name == TIKTOK:
            raise KeyboardInterrupt
        return bed(self, destination=destination, **options)

    with monkeypatch.context() as patch:
        patch.setattr(LibraryMusicCatalog, "bed_for", killed)
        store = start(root, error=KeyboardInterrupt, match="")
    assert store.read().status == "script_complete"
    assert paid.bought() == (2, 6)
    first, amount = snapshot(store.run_dir / "assets"), spent(store)
    first.pop(store.run_dir / "assets" / "clips.json")

    resume(root, store)
    assert paid.bought() == (2, 6)
    after = snapshot(store.run_dir / "assets")
    assert {path: after[path] for path in first} == first
    assert spent(store) == amount == pytest.approx(packs(store)[TIKTOK]["cost"]["spent_usd"])
    assert captions(packs(store)[TIKTOK])[0] == script_lines(store, TIKTOK)


def test_an_unclear_request_for_the_second_destination_stops_the_run(root, paid, own_words):
    def slow(url, body):
        if body.get("voice_id") == "es":
            raise httpx.ReadTimeout("slow")

    paid.fail = slow
    store = start(root, error=ExternalOperationBlocked, match="no recorded outcome")
    paid.fail = None
    assert paid.bought() == (1, 3)
    resume(root, store, error=ExternalOperationBlocked, match="no recorded outcome")
    assert paid.bought() == (1, 3)


def test_only_the_destination_whose_script_changed_is_made_again(root, paid, own_words):
    store = start(root)
    before = {path: data for path, data in snapshot(store.run_dir / "assets").items() if path.name != "clips.json"}
    script = Path(store.read().script.scripts[TIKTOK])
    payload = read(script)
    payload["beats"][2].update(text="What was yours?", visual_query="an empty street")
    script.write_text(json.dumps(payload), encoding="utf-8")
    rewind(store)

    resume(root, store)
    after = snapshot(store.run_dir / "assets")
    assert {path: after[path] for path in before} == before
    # One new recording, and one new shot. The other two shots did not change.
    assert paid.bought() == (3, 7)
    assert captions(packs(store)[TIKTOK])[0][2] == "What was yours?"


def test_a_changed_shot_keeps_the_recording_that_was_bought(root, paid, own_words):
    store = start(root)
    script = Path(store.read().script.scripts[TIKTOK])
    payload = read(script)
    payload["beats"][2].update(visual_query="an empty street")
    script.write_text(json.dumps(payload), encoding="utf-8")
    rewind(store)
    resume(root, store)
    assert paid.bought() == (2, 7)


def test_a_damaged_pack_is_rebuilt_from_what_was_already_bought(root, paid, own_words):
    store = start(root)
    voice = Path(packs(store)[TIKTOK]["voiceover_path"])
    original = voice.read_bytes()
    voice.write_bytes(b"damaged")
    rewind(store)
    resume(root, store)
    assert (voice.read_bytes(), paid.bought()) == (original, (2, 6))


def test_a_failed_evaluation_remakes_only_that_destination(root, paid, own_words, monkeypatch):
    rendered = fake_render(monkeypatch)
    evaluated = []

    def quality(self, handoff, run_dir, store):
        path = run_dir / "quality" / "report.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        destinations = {
            platform: {"passed": True, "evidence": digest_of(self._evidence(handoff, platform))}
            for platform in handoff.platforms
        }
        path.write_text(json.dumps({"passed": True, "shared_passed": True, "destinations": destinations}))
        handoff.quality = QualityHandoff(report_path=str(path), passed=True, shared_passed=True)
        return handoff

    def evaluate(self, handoff, run_dir, platform):
        evaluated.append(platform)
        report = EvaluationReport(run_id=handoff.run_id, channel=CHANNEL, style=handoff.style)
        failed = platform == TIKTOK and evaluated.count(TIKTOK) == 1
        report.add(EvalCheck("pacing", not failed, 0.0 if failed else 1.0, "", "assets"))
        report.finalize()
        return report

    monkeypatch.setattr(PipelineOrchestrator, "_production", PRODUCTION)
    monkeypatch.setattr(PipelineOrchestrator, "_quality", quality)
    monkeypatch.setattr(PipelineOrchestrator, "_evaluate_destination", evaluate)
    monkeypatch.setattr(PipelineOrchestrator, "_publish", _stop)
    store = start(root)
    handoff = store.read()
    assert (handoff.eval_retried, handoff.evaluation.passed, handoff.evaluation.failed) == (True, True, [])
    assert [name for name, _ in rendered] == [SHORTS, TIKTOK, TIKTOK]
    # The first destination's voice is not recorded again.
    assert [voice for voice, _ in paid.voices] == ["calm", "es", "es"]


def test_spending_known_only_from_a_later_pack_still_counts(tmp_path):
    for folder, amount in (("assets", 1.0), ("assets/tiktok", 1.4)):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "pack.json").write_text(json.dumps({"cost": {"spent_usd": amount, "entries": [folder]}}))
    assert _earlier_spending(tmp_path, OperationJournal()) == (1.4, ["assets/tiktok"])


# Checks


def test_a_second_script_that_leaves_its_reference_is_marked_for_blocking(root, monkeypatch):
    write = PipelineOrchestrator._script

    def reversed_afterwards(self, handoff, run_dir, store):
        handoff = write(self, handoff, run_dir, store)
        path = Path(handoff.script.scripts[TIKTOK])
        payload = read(path)
        path.write_text(json.dumps({**payload, "beats": payload["beats"][::-1]}), encoding="utf-8")
        return handoff

    def stop_after_preflight(self, handoff, run_dir, store):
        assert set(handoff.script.reference_failures) == {TIKTOK}
        raise RunPaused("reference failure recorded")

    monkeypatch.setattr(PipelineOrchestrator, "_script", reversed_afterwards)
    monkeypatch.setattr(PipelineOrchestrator, "_assets", stop_after_preflight)
    edit(root, "channels", {"channels": {"forged_story": {"platforms": [SHORTS, TIKTOK]}}})
    with pytest.raises(RunPaused, match="reference failure recorded"):
        cli.main(["--channel", "forged_story", "--dry-run", "--root", str(root)])


# Older runs


def make_legacy(store, **change):
    payload = read(store.path)
    payload["assets"].pop("packs")
    payload.update(plan=None, errors=[], **change)
    store.path.write_text(json.dumps(payload), encoding="utf-8")
    for plan in (store.run_dir / "plans").iterdir():
        plan.unlink()


def test_an_older_handoff_keeps_its_one_pack_for_every_cut(root, paid, monkeypatch):
    store = start(root)
    make_legacy(store)
    bought = paid.bought()
    rendered = fake_render(monkeypatch)
    monkeypatch.setattr(PipelineOrchestrator, "_production", PRODUCTION)
    monkeypatch.setattr(PipelineOrchestrator, "_quality", _stop)
    resume(root, store)
    shared = read(store.read().assets.pack_path)["voiceover_path"]
    assert [(name, pack["voiceover_path"]) for name, pack in rendered] == [(SHORTS, shared), (TIKTOK, shared)]
    assert paid.bought() == bought


def test_an_older_run_before_assets_uses_its_one_voice_for_each_script(root, paid, own_words):
    store = start(root)
    make_legacy(store, status="script_complete")
    paid.voices.clear()
    resume(root, store)
    # The first recording was already bought. The second script is new to this run's one voice.
    assert paid.voices == [("calm", " ".join(script_lines(store, TIKTOK)))]
    assert captions(packs(store)[TIKTOK])[0] == script_lines(store, TIKTOK)


# The whole run


def test_a_dry_run_checks_and_reports_every_destination(root, own_words, monkeypatch):
    monkeypatch.setattr(PipelineOrchestrator, "_production", PRODUCTION)
    # A tone stands in for the voice and a fixed script for the writer, so their quality is not the point here.
    lenient = {"technical": {"max_silence_sec": 60}, "judge": {"min_score": 0.1}}
    edit(root, "evaluation", {"defaults": lenient})
    assert cli.main(["--channel", CHANNEL, "--dry-run", "--root", str(root), "--target-length", "6"]) == 0
    (path,) = (root / "runs").glob("*/handoff.json")
    handoff = HandoffStore(path.parent).read()
    assert handoff.status == "held_for_review"
    names = [item["name"] for item in read(handoff.quality.report_path)["results"]]
    assert {"script_novelty", f"{TIKTOK}: script_novelty"} <= set(names)
    assert set(handoff.evaluation.reports) == {SHORTS, TIKTOK}
    assert len(set(handoff.evaluation.reports.values())) == 2
