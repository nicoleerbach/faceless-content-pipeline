"""C2a: the resolved plan as a saved artifact. Nothing here runs a pipeline stage."""

import ast
import dataclasses
import hashlib
import json
import os
import shutil
from pathlib import Path

import pytest
import yaml

from faceless_pipeline.config.loader import load_catalog
from faceless_pipeline.infrastructure import plan_store
from faceless_pipeline.infrastructure.plan_settings import PlanSettings, snapshot_plan
from faceless_pipeline.infrastructure.plan_store import JsonPlanStore
from faceless_pipeline.infrastructure.planning_catalog import ConfigPlanningCatalog
from faceless_pipeline.orchestration.handoff import HandoffDocument, HandoffStore, PlanHandoff
from faceless_pipeline.planning.application.resolve_plan import ResolveContentPlan
from faceless_pipeline.planning.domain.model import PlanRejected, ProfileRef
from faceless_pipeline.planning.domain.resolved import (
    ExecutionChoices,
    PlanArtifactRejected,
    PlanReference,
    ProviderRoute,
    SpeechStep,
)
from faceless_pipeline.planning.domain.safety import url_problem
from faceless_pipeline.shared_kernel.errors import ResumeRefused

RUN = "20270101-fixture-abc123"
DRY = ExecutionChoices(dry_run=True, hold_for_review=True, dry_run_length_sec=8)
LIVE = ExecutionChoices(dry_run=False, hold_for_review=True, llm_model="fixture-model", llm_address_sha256="0" * 64)
ROUTE = ProviderRoute(visuals=("library", "procedural"), research=())
GOLDEN = Path(__file__).parent / "fixtures" / "resolved_plan_v1_1.json"


@pytest.fixture
def stories(workspace, repo_root):
    overlay = yaml.safe_load(
        (repo_root / "tests/fixtures/animated_storytelling/overlay.yaml").read_text(encoding="utf-8")
    )
    for name, change in overlay.items():
        edit(workspace, name, change)
    return workspace


@pytest.fixture
def run_dir(stories):
    return stories / "runs" / RUN


@pytest.fixture
def saved(stories, run_dir):
    return JsonPlanStore(run_dir).save(resolve(stories))


def edit(root, name, change):
    path = root / "configs" / f"{name}.yaml"
    current = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    path.write_text(yaml.safe_dump(merge(current, change), sort_keys=False), encoding="utf-8")


def merge(base, change):
    if not (isinstance(base, dict) and isinstance(change, dict)):
        return change
    return {**base, **{key: merge(base.get(key), value) for key, value in change.items()}}


def edit_source(root, **change):
    edit(root, "channels", {"channels": {"fixture_stories": {"source": change}}})


def resolve(root, channel_id="fixture_stories", destinations=("youtube_shorts", "tiktok"), execution=DRY, run_id=RUN):
    catalog = load_catalog(root)
    content = ResolveContentPlan(ConfigPlanningCatalog(catalog)).execute(
        channel_id=channel_id, destinations=destinations
    )
    speech = dict.fromkeys(destinations, (SpeechStep("mock"),))
    return snapshot_plan(
        catalog, content, run_id=run_id, execution=execution, providers=ROUTE, speech=speech
    )


def sign(run_dir, data: bytes) -> PlanReference:
    """Store bytes under a correct digest, so only the checks behind it can refuse them."""
    digest = hashlib.sha256(data).hexdigest()
    path = run_dir / "plans" / f"{digest}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return PlanReference(path=f"plans/{digest}.json", sha256=digest)


def resigned(run_dir, reference, change) -> PlanReference:
    payload = json.loads((run_dir / reference.path).read_bytes())
    change(payload)
    return sign(run_dir, (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode())


# What is kept


def test_a_plan_round_trips_and_cannot_be_changed(stories, run_dir):
    plan = resolve(stories)
    store = JsonPlanStore(run_dir)
    loaded = store.load(store.save(plan))
    assert loaded == plan
    assert hash(loaded) == hash(plan)  # Hashing fails if any part is a list or dict.
    with pytest.raises(dataclasses.FrozenInstanceError):
        loaded.style = None
    PlanSettings(loaded).style().palette.accents["new"] = "#000000"
    PlanSettings(loaded).niche().keywords.append("new")
    assert loaded == plan


def test_the_helper_that_resigns_plans_matches_the_stored_format(run_dir, saved):
    assert resigned(run_dir, saved, lambda payload: None) == saved


def test_a_plan_holds_the_settings_themselves(stories, run_dir, saved):
    catalog = load_catalog(stories)
    plan = JsonPlanStore(run_dir).load(saved)
    settings = PlanSettings(plan)
    assert plan.content.profiles == (ProfileRef("animated_storytelling", 2),)
    assert [item.platform_profile for item in plan.content.destinations] == [None, ProfileRef("tiktok_long", 1)]
    assert settings.style() == catalog.style("dark_cinematic")
    assert settings.niche() == catalog.niche("fixture_awkward_stories")
    assert settings.voice("youtube_shorts") == catalog.voice("narrator_calm")
    assert settings.voice("tiktok") == catalog.voice("fixture_narrator_es")
    assert settings.spec("tiktok") == catalog.spec("tiktok")
    assert settings.account("tiktok").description_template == catalog.account("tiktok").description_template
    assert plan.prompts.script == (stories / "prompts/script/v1.md").read_text(encoding="utf-8")
    assert plan.prompts.research == (stories / "prompts/research/v1.md").read_text(encoding="utf-8")
    policy = plan.cost_policy
    assert (policy.allow_ai_generation, policy.prefer_stock, policy.reuse_threshold) == (True, False, 0.60)
    assert plan.execution == DRY
    with pytest.raises(PlanArtifactRejected, match="no destination 'instagram'"):
        settings.voice("instagram")


def test_a_saved_plan_ignores_every_later_config_change(stories, run_dir, saved):
    before = JsonPlanStore(run_dir).load(saved)
    edit(stories, "styles", {"styles": {"dark_cinematic": {"background_color": "#FFFFFF"}}})
    edit(stories, "voices", {"voices": {"narrator_calm": {"speaking_rate": 1.5}}})
    edit(stories, "platforms_specs", {"platforms": {"tiktok": {"fps": 60}}})
    edit(stories, "content_profiles", {"profiles": {"animated_storytelling": {2: {"settings": {"profanity": "none"}}}}})
    edit(stories, "channels", {"channels": {"fixture_stories": {"cost_cap_usd": 1.9, "cost_mode": "balanced"}}})
    (stories / "prompts/script/v1.md").write_text("changed", encoding="utf-8")

    fresh = resolve(stories)
    assert PlanSettings(fresh).style().background_color == "#FFFFFF"
    assert PlanSettings(fresh).voice("youtube_shorts").speaking_rate == 1.5
    assert PlanSettings(fresh).spec("tiktok").fps == 60
    assert (fresh.content.max_cost_usd, fresh.content.cost_mode, fresh.prompts.script) == (1.9, "balanced", "changed")

    shutil.rmtree(stories / "configs")
    shutil.rmtree(stories / "prompts")
    assert JsonPlanStore(run_dir).load(saved) == before


def test_accent_order_survives_because_the_first_match_wins(stories, run_dir):
    accents = {"zebra": "#111111", "apple": "#222222"}
    edit(stories, "styles", {"styles": {"dark_cinematic": {"palette": {"accents": accents}}}})
    store = JsonPlanStore(run_dir)
    loaded = store.load(store.save(resolve(stories)))
    assert list(PlanSettings(loaded).style().palette.accents) == ["zebra", "apple"]


@pytest.mark.parametrize("channel_id", ["forged_story", "curious_desk"])
@pytest.mark.parametrize("execution", [DRY, LIVE])
def test_checked_in_channels_can_be_saved(workspace, channel_id, execution):
    store = JsonPlanStore(workspace / "runs" / RUN)
    plan = resolve(workspace, channel_id, ("youtube_shorts",), execution)
    assert store.load(store.save(plan)) == plan


def test_account_settings_match_what_publishing_uses_today(workspace):
    edit(workspace, "platforms", {"accounts": {"youtube_shorts": {"privacy": "public"}}})
    account = PlanSettings(resolve(workspace, "forged_story", ("youtube_shorts",))).account("youtube_shorts")
    assert (account.channel_name, account.channel_handle) == ("Forged Story", "@ForgedStory")
    assert account.privacy == "private"
    edit(workspace, "channels", {"channels": {"forged_story": {"require_approval": False}}})
    account = PlanSettings(resolve(workspace, "forged_story", ("youtube_shorts",))).account("youtube_shorts")
    assert account.privacy == "public"


# Portability


def test_a_reference_works_from_another_directory_and_after_a_move(stories, tmp_path, monkeypatch):
    plan = resolve(stories)
    monkeypatch.chdir(stories)
    reference = JsonPlanStore(Path("runs") / RUN).save(plan)
    assert not Path(reference.path).is_absolute()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    assert JsonPlanStore(stories / "runs" / RUN).load(reference) == plan
    shutil.move(stories, tmp_path / "moved")
    assert JsonPlanStore(tmp_path / "moved" / "runs" / RUN).load(reference) == plan
    assert str(tmp_path) not in (tmp_path / "moved" / "runs" / RUN / reference.path).read_text(encoding="utf-8")


def test_a_plan_cannot_be_used_by_another_run(stories, run_dir, saved):
    other = stories / "runs" / "another-run"
    shutil.copytree(run_dir, other)
    with pytest.raises(PlanArtifactRejected, match="belongs to another run"):
        JsonPlanStore(other).load(saved)
    with pytest.raises(PlanArtifactRejected, match="belongs to another run"):
        JsonPlanStore(other).save(resolve(stories))


# Handoff


def test_the_handoff_stays_lean_and_its_reference_loads_the_plan(stories, run_dir, saved):
    store = HandoffStore(run_dir)
    store.write(handoff(plan=PlanHandoff(path=saved.path, sha256=saved.sha256)))
    payload = json.loads(store.path.read_text(encoding="utf-8"))
    assert payload["plan"] == {"path": saved.path, "sha256": saved.sha256}
    assert store.path.stat().st_size < 2000
    reference = store.read().plan
    plan = JsonPlanStore(run_dir).load(PlanReference(path=reference.path, sha256=reference.sha256))
    assert plan == resolve(stories)


def test_a_handoff_written_before_plans_existed_still_reads(tmp_path):
    store = HandoffStore(tmp_path)
    store.write(handoff())
    legacy = json.loads(store.path.read_text(encoding="utf-8"))
    del legacy["plan"]
    store.path.write_text(json.dumps(legacy), encoding="utf-8")
    document = store.read()
    assert document.plan is None
    assert document == handoff()


@pytest.mark.parametrize("plan", [{"path": "plans/x.json"}, {"path": "a", "sha256": "b", "extra": 1}, "plans/x.json"])
def test_a_malformed_plan_reference_is_not_read_as_a_legacy_handoff(tmp_path, plan):
    store = HandoffStore(tmp_path)
    store.write(handoff())
    payload = json.loads(store.path.read_text(encoding="utf-8"))
    store.path.write_text(json.dumps({**payload, "plan": plan}), encoding="utf-8")
    with pytest.raises(ResumeRefused, match="unclear values: plan$"):
        store.read()


def handoff(**extra):
    return HandoffDocument(
        run_id=RUN, niche="n", platforms=["tiktok"], style="s", voice="v", cost_mode="quality", dry_run=True, **extra
    )


# Credentials


def test_a_plan_names_no_credentials(run_dir, saved):
    text = (run_dir / saved.path).read_text(encoding="utf-8")
    for name in ("YOUTUBE_FIXTURE", "_CLIENT_ID", "_CLIENT_SECRET", "REFRESH_TOKEN", "TIKTOK_CLIENT", "API_KEY"):
        assert name not in text


SECRET = "hunter2hunter2"


@pytest.mark.parametrize(
    "url",
    [
        f"https://user:{SECRET}@example.com/feed",
        f"https://{SECRET}@example.com/feed",
        f"https://example.com/feed?api_key={SECRET}",
        f"https://example.com/feed?page=1&X-Api-Key={SECRET}",
        f"https://example.com/feed?page=1;token={SECRET}",
        f"https://example.com/feed?ACCESS%5FTOKEN={SECRET}",
        f"https://example.com/feed?X-Amz-Signature={SECRET}",
        f"https://example.com/feed?client_secret={SECRET}",
        f"https://example.com/feed#access_token={SECRET}",
        "https://www.reddit.com/.rss?feed=0123456789abcdef0123456789abcdef01234567&user=someone",
        f"user:{SECRET}@example.com/feed",
        f"//user:{SECRET}@example.com/feed",
        f"ftp://example.com/{SECRET}",
        f"https:///{SECRET}",
        f"https://[{SECRET}/feed",
        f"https://example.com/feed {SECRET}",
        f"https://example.com/feed\n{SECRET}",
    ],
)
def test_unsafe_source_urls_are_refused_without_repeating_the_secret(stories, run_dir, url):
    edit_source(stories, strategy="rss", url=url)
    with pytest.raises(PlanArtifactRejected, match="content.source.url") as caught:
        JsonPlanStore(run_dir).save(resolve(stories))
    assert SECRET not in str(caught.value)
    assert "0123456789abcdef" not in str(caught.value)
    assert not run_dir.exists()


@pytest.mark.parametrize(
    "url",
    [
        "",
        "https://www.youtube.com/@ForgedStory",
        "https://www.youtube.com/feeds/videos.xml?channel_id=UC_x5XG1OV2P6uZZ5FSM9Ttw",
        "https://www.youtube.com/channel/UC_x5XG1OV2P6uZZ5FSM9Ttw",
        "https://www.youtube.com/watch?v=rFT3PNQqgZE",
        "https://www.reddit.com/r/tifu/top/.rss",
        "http://EXAMPLE.com/Feed/",
        "https://example.com",
        "https://example.com/2027/01/01/10-best-mp3-stories_part-2.html",
        "https://en.wikipedia.org/wiki/Beyonc%C3%A9",
        "https://en.wikipedia.org/wiki/McDonald%27s_(NASA)",
    ],
)
def test_ordinary_source_urls_are_kept_exactly(stories, run_dir, url):
    edit_source(stories, strategy="rss", url=url)
    store = JsonPlanStore(run_dir)
    assert store.load(store.save(resolve(stories))).content.source.url == url


OPAQUE = "Zq7Rk2Xw9Lm4Tp8V"


@pytest.mark.parametrize(
    "url",
    [
        # Unknown parameters and fragments, however harmless the name.
        f"https://example.com/feed?id={OPAQUE}",
        f"https://example.com/feed?{OPAQUE}",
        f"https://example.com/feed?page={OPAQUE}",
        "https://example.com/feed?page=2",
        f"https://example.com/feed#{OPAQUE}",
        "https://example.com/feed#section",
        # A known form with anything added, changed or repeated.
        f"https://www.youtube.com/watch?v=rFT3PNQqgZE&x={OPAQUE}",
        f"https://www.youtube.com/watch?v=rFT3PNQqgZE#{OPAQUE}",
        "https://www.youtube.com/watch?v=rFT3PNQqgZE&v=rFT3PNQqgZE",
        f"https://www.youtube.com/watch?v={OPAQUE}",
        "https://www.youtube.com/watch?v=rFT3PNQqgZ%45",
        "https://www.youtube.com/feeds/videos.xml?channel_id=rFT3PNQqgZE",
        f"https://www.youtube.com/channel/{OPAQUE}",
        "https://www.youtube.com/@AKIAA1B2C3D4E5F6G7H8",
        "https://www.youtube.com.example.com/watch?v=rFT3PNQqgZE",
        "https://example.com/watch?v=rFT3PNQqgZE",
        # Opaque paths, plain, disguised or split.
        f"https://example.com/feeds/{OPAQUE}",
        f"https://example.com/feeds/{OPAQUE}/rss.xml",
        f"https://example.com/feeds/stories-{OPAQUE}.xml",
        "https://example.com/feeds/%5A%71%37Rk2Xw9Lm4Tp8V",
        "https://example.com/feeds/%255A%2571",
        f"https://example.com/feed;{OPAQUE}",
        f"https://example.com/id={OPAQUE}",
        "https://example.com/feeds/0123456789abcdef",
        "https://example.com/feeds/123e4567-e89b-12d3-a456-426614174000",
        "https://example.com/feeds/ab12-cd34-ef56-ab78",
        "https://example.com/feeds/1234-5678-9012-3456",
        "https://example.com/feeds/ABCDEFGHIJKLMNOP",
        "https://example.com/feeds/qwrtpsdfgh",
        "https://example.com/feeds/correcthorsebatterystaple",
        "https://hooks.slack.com/services/T024BE7LH/B024BE7LJ/abcdefghijkl",
        "https://example.com/token/letmein",
        "https://example.com/api-key/letmein/feed",
        # Not plainly public hosts.
        f"https://{OPAQUE}.example.com/feed",
        "https://localhost/feed",
        "https://127.0.0.1/feed",
        "https://[::1]/feed",
        "https://example.com:8443/feed",
    ],
)
def test_source_urls_outside_the_public_forms_are_refused_without_repeating_them(stories, run_dir, url):
    edit_source(stories, strategy="rss", url=url)
    with pytest.raises(PlanArtifactRejected, match="content.source.url") as caught:
        JsonPlanStore(run_dir).save(resolve(stories))
    message = str(caught.value)
    assert message.startswith("The plan cannot be saved or used: content.source.url ")
    assert "http" not in message.removeprefix("The plan cannot be saved or used: ").replace("http or https", "")
    for part in (OPAQUE, "rFT3PNQqgZE", "example.com", "letmein", "horse", "0123456789abcdef", "426614174000", "AKIA"):
        assert part not in message
    assert caught.value.__cause__ is None
    assert not run_dir.exists()


def test_a_known_public_form_does_not_excuse_a_credential():
    problem = url_problem("https://www.youtube.com/@AKIAA1B2C3D4E5F6G7H8", plan_store.PUBLIC_ID_URL)
    assert problem == "contains a credential"


def test_every_checked_in_url_is_an_accepted_public_form(workspace):
    catalog = load_catalog(workspace)
    urls = [s.url for niche in catalog.niches.values() for topic in niche.seed_topics for s in topic.sources]
    assert len(urls) > 20
    assert [url for url in urls if url_problem(url, plan_store.PUBLIC_ID_URL)] == []


def test_credentials_are_found_outside_the_source_url_too(stories, run_dir):
    store = JsonPlanStore(run_dir)
    leak = f"See https://u:{SECRET}@example.com now"
    with pytest.raises(PlanArtifactRejected, match="execution.topic"):
        store.save(resolve(stories, execution=dataclasses.replace(DRY, topic=leak)))
    with pytest.raises(PlanArtifactRejected, match="execution.topic.*credential"):
        store.save(resolve(stories, execution=dataclasses.replace(DRY, topic="AKIA" + "A1B2C3D4E5F6G7H8")))
    (stories / "prompts/script/v1.md").write_text(leak, encoding="utf-8")
    with pytest.raises(PlanArtifactRejected, match="prompts.script"):
        store.save(resolve(stories))
    source = {"source_id": "a", "title": "t", "publisher": "p", "snippet": "s", "url": f"https://x.com?key={SECRET}"}
    seed = {"title": "t", "hook": "h", "sources": [source]}
    shutil.copy(Path(__file__).parents[1] / "prompts/script/v1.md", stories / "prompts/script/v1.md")
    edit(stories, "niches", {"niches": {"fixture_awkward_stories": {"seed_topics": [seed]}}})
    with pytest.raises(PlanArtifactRejected, match=r"niche.seed_topics.0.sources.0.url") as caught:
        store.save(resolve(stories))
    assert SECRET not in str(caught.value)


def test_a_credential_is_also_refused_when_loading(run_dir, saved):
    def leak(payload):
        payload["content"]["source"]["url"] = f"https://u:{SECRET}@example.com"

    with pytest.raises(PlanArtifactRejected, match="content.source.url"):
        JsonPlanStore(run_dir).load(resigned(run_dir, saved, leak))


# Paths

UNSAFE = ["/etc/passwd", "../outside", "a/../../outside", "~/stories", "C:/stories", "a\\b", "a\x00b"]


@pytest.mark.parametrize("field", ["path", "reference_dir", "fixture"])
@pytest.mark.parametrize("value", UNSAFE)
def test_unsafe_source_paths_are_refused(stories, run_dir, field, value):
    edit_source(stories, **{field: value})
    with pytest.raises(PlanArtifactRejected, match=f"content.source.{field}"):
        JsonPlanStore(run_dir).save(resolve(stories))


@pytest.mark.parametrize(
    ("name", "change", "where"),
    [
        ("styles", {"styles": {"dark_cinematic": {"fonts_dir": "/fonts"}}}, "style.fonts_dir"),
        ("styles", {"styles": {"dark_cinematic": {"sfx": {"library_index": "../x"}}}}, "style.sfx.library_index"),
        ("styles", {"styles": {"dark_cinematic": {"type": {"setup_file": "/x.ttf"}}}}, "style.type.setup_file"),
        ("voices", {"voices": {"narrator_calm": {"piper_model": "/m.onnx"}}}, "voice.piper_model"),
        ("niches", {"niches": {"fixture_awkward_stories": {"reference_dir": "../x"}}}, "niche.reference_dir"),
    ],
)
def test_unsafe_paths_inside_copied_settings_are_refused(stories, run_dir, name, change, where):
    edit(stories, name, change)
    with pytest.raises(PlanArtifactRejected, match=where):
        JsonPlanStore(run_dir).save(resolve(stories))


@pytest.mark.parametrize("path", [*UNSAFE, "", "plans/../plan.json", "handoff.json", "plans/" + "0" * 64 + ".json"])
def test_a_reference_may_only_name_its_own_plan_file(path):
    with pytest.raises(PlanArtifactRejected, match="reference"):
        PlanReference(path=path, sha256="a" * 64)


@pytest.mark.parametrize("digest", ["", "abc", "A" * 64, "../" + "a" * 61, "a" * 64 + "\n"])
def test_a_reference_needs_a_real_digest(digest):
    with pytest.raises(PlanArtifactRejected, match="reference"):
        PlanReference(path=f"plans/{digest}.json", sha256=digest)


def test_a_linked_plans_folder_cannot_lead_outside_the_run(stories, run_dir, saved, tmp_path):
    outside = tmp_path / "outside"
    shutil.move(run_dir / "plans", outside)
    (run_dir / "plans").symlink_to(outside)
    with pytest.raises(PlanArtifactRejected, match="outside"):
        JsonPlanStore(run_dir).load(saved)
    before = sorted(outside.iterdir())
    with pytest.raises(PlanArtifactRejected, match="outside"):
        JsonPlanStore(run_dir).save(resolve(stories, execution=LIVE))
    assert sorted(outside.iterdir()) == before


# Integrity and compatibility


def test_tampering_truncation_and_loss_are_refused(run_dir, saved):
    store, path = JsonPlanStore(run_dir), run_dir / saved.path
    original = path.read_bytes()
    raised_cap = original.replace(b'"max_cost_usd": 2.0', b'"max_cost_usd": 9.0')
    for data in (raised_cap, original[:-20], b"", original + b" "):
        assert data != original
        path.write_bytes(data)
        with pytest.raises(PlanArtifactRejected, match="does not match its digest"):
            store.load(saved)
    path.unlink()
    with pytest.raises(PlanArtifactRejected, match="missing"):
        store.load(saved)
    assert PlanArtifactRejected.retryable is False


@pytest.mark.parametrize("version", ["2.0", "1.0", "1", "", " 1.0", 1.0, 1, True, None, ["1.0"], {"a": 1}])
def test_unknown_versions_are_refused(run_dir, saved, version):
    with pytest.raises(PlanArtifactRejected, match="unsupported version"):
        JsonPlanStore(run_dir).load(resigned(run_dir, saved, lambda payload: payload.update(schema_version=version)))


def test_a_missing_version_is_refused(run_dir, saved):
    with pytest.raises(PlanArtifactRejected, match="unsupported version"):
        JsonPlanStore(run_dir).load(resigned(run_dir, saved, lambda payload: payload.pop("schema_version")))


@pytest.mark.parametrize("data", [b"", b"{", b"[]", b"null", b'"1.1"', b"\xff\xfe", b"[" * 100_000])
def test_files_that_are_not_a_plan_are_refused(run_dir, data):
    with pytest.raises(PlanArtifactRejected):
        JsonPlanStore(run_dir).load(sign(run_dir, data))


@pytest.mark.parametrize(
    "change",
    [
        lambda p: p.update(extra=1),
        lambda p: p["content"].update(extra=1),
        lambda p: p["content"]["destinations"][0]["length"].update(extra=1),
        lambda p: p["execution"].update(extra=1),
        lambda p: p["style"].update(extra=1),
        lambda p: p["style"]["pacing"].pop("ken_burns"),
        lambda p: p["niche"].pop("keywords"),
        lambda p: p["content"].pop("max_cost_usd"),
        lambda p: p["execution"].pop("topic"),
        lambda p: p["execution"].update(dry_run="true"),
        lambda p: p["execution"].update(dry_run=1),
        lambda p: p["content"].update(max_cost_usd="2.0"),
        lambda p: p["content"].update(max_cost_usd=float("nan")),
        lambda p: p["content"].update(max_cost_usd=float("inf")),
        lambda p: p["content"]["profiles"][0].update(version="latest"),
        lambda p: p["content"]["profiles"][0].update(version=True),
        lambda p: p["content"]["profiles"][0].update(version=0),
        lambda p: p["content"]["destinations"][0].update(profanity="extreme"),
        lambda p: p["destinations"][0]["account"].update(secrets={"client_id_env": "X"}),
    ],
)
def test_malformed_plans_are_refused_not_repaired(run_dir, saved, change):
    with pytest.raises(PlanArtifactRejected):
        JsonPlanStore(run_dir).load(resigned(run_dir, saved, change))


def test_a_malformed_value_is_located_but_not_quoted(run_dir, saved):
    with pytest.raises(PlanArtifactRejected, match="content.max_cost_usd") as caught:
        JsonPlanStore(run_dir).load(resigned(run_dir, saved, lambda p: p["content"].update(max_cost_usd=SECRET)))
    assert SECRET not in str(caught.value)


def test_a_repeated_key_is_refused(run_dir, saved):
    data = (run_dir / saved.path).read_bytes().replace(b'  "run_id"', b'  "run_id": "first",\n  "run_id"', 1)
    with pytest.raises(PlanArtifactRejected):
        JsonPlanStore(run_dir).load(sign(run_dir, data))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda p: p["content"]["destinations"][0].update(target_length_sec=60.99), "60.99"),
        (lambda p: p["content"]["destinations"][0]["length"].update(min_sec=200.0), "length range"),
        (lambda p: p["content"].update(max_cost_usd=-1.0), "max_cost_usd"),
        (lambda p: p["content"].update(target_cost_usd=2.01), "2.01"),
        (lambda p: p["execution"].update(hold_for_review=False), "approval"),
        (lambda p: p["execution"].update(dry_run=False), "dry_run_length_sec"),
        (lambda p: p["execution"].update(dry_run_length_sec=None), "dry_run_length_sec"),
        (lambda p: p["execution"].update(dry_run_length_sec=0.0), "dry_run_length_sec"),
        (lambda p: p["execution"].update(video_index=0), "video_index"),
        (lambda p: p["cost_policy"].update(reuse_threshold=1.5), "reuse_threshold"),
        (lambda p: p["destinations"].reverse(), "destinations"),
        (lambda p: p["destinations"].pop(), "destinations"),
        (lambda p: (p["destinations"].clear(), p["content"]["destinations"].clear()), "destination"),
        (lambda p: p["destinations"][1]["account"].update(privacy="public"), "privacy"),
    ],
)
def test_plans_that_contradict_themselves_are_refused(run_dir, saved, change, message):
    with pytest.raises((PlanArtifactRejected, PlanRejected), match=message) as caught:
        JsonPlanStore(run_dir).load(resigned(run_dir, saved, change))
    assert caught.value.retryable is False


def test_a_plan_saved_by_the_first_version_keeps_loading(tmp_path):
    """Do not regenerate this file. If it stops loading, add a new schema version."""
    data = GOLDEN.read_bytes()
    plan = JsonPlanStore(tmp_path / RUN).load(sign(tmp_path / RUN, data))
    assert plan.content.profiles == (ProfileRef("animated_storytelling", 2),)
    assert PlanSettings(plan).voice("tiktok").provider_voice_id == "mock-es"


def test_a_plan_from_before_providers_were_pinned_is_refused(run_dir):
    data = GOLDEN.with_name("resolved_plan_v1.json").read_bytes()
    reference = PlanReference.of_digest(hashlib.sha256(data).hexdigest())
    (run_dir / "plans").mkdir(parents=True)
    (run_dir / reference.path).write_bytes(data)
    with pytest.raises(PlanArtifactRejected, match="unsupported version"):
        JsonPlanStore(run_dir).load(reference)


# Writing


def test_saving_twice_is_harmless_and_a_new_plan_leaves_the_old_one(stories, run_dir, saved):
    store, first = JsonPlanStore(run_dir), resolve(stories)
    assert store.save(first) == saved
    second = store.save(resolve(stories, execution=LIVE))
    assert second != saved
    assert store.load(saved) == first
    assert len(list((run_dir / "plans").iterdir())) == 2


def test_a_damaged_plan_is_reported_and_not_overwritten(stories, run_dir, saved):
    path = run_dir / saved.path
    path.write_bytes(b"damaged")
    with pytest.raises(PlanArtifactRejected, match="does not match its digest"):
        JsonPlanStore(run_dir).save(resolve(stories))
    assert path.read_bytes() == b"damaged"


@pytest.mark.parametrize("step", ["fsync", "replace"])
def test_an_interrupted_write_leaves_no_plan_behind(stories, run_dir, monkeypatch, step):
    def fail(*args):
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(plan_store.os, step, fail)
        with pytest.raises(OSError, match="disk full"):
            JsonPlanStore(run_dir).save(resolve(stories))
    assert list((run_dir / "plans").iterdir()) == []


def test_the_plan_is_complete_before_it_gets_its_name(stories, run_dir, monkeypatch):
    seen = []
    real = os.replace

    def watch(source, target):
        seen.append((Path(source).parent == Path(target).parent, Path(source).read_bytes(), Path(target).exists()))
        real(source, target)

    monkeypatch.setattr(plan_store.os, "replace", watch)
    reference = JsonPlanStore(run_dir).save(resolve(stories))
    assert seen == [(True, (run_dir / reference.path).read_bytes(), False)]


# Boundaries


def test_the_plan_boundary_reaches_no_provider(repo_root):
    allowed = ("config", "planning", "shared_kernel", "channels", "infrastructure.plan_settings")
    for name in ("plan_store", "plan_settings"):
        tree = ast.parse((repo_root / f"src/faceless_pipeline/infrastructure/{name}.py").read_text(encoding="utf-8"))
        used = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module}
        for module in used:
            if module.startswith("faceless_pipeline."):
                assert module.removeprefix("faceless_pipeline.").startswith(allowed), module
