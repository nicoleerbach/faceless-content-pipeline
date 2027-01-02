import json

from faceless_pipeline.config.loader import load_catalog
from faceless_pipeline.infrastructure.json_stores import (
    JsonPlatformScriptStore,
    JsonResearchBriefStore,
)
from faceless_pipeline.infrastructure.llm import MockScriptComposer, MockTopicEvaluator
from faceless_pipeline.research.application.discover_topics import DiscoverTopics
from faceless_pipeline.scripting.application.acl import topic_from_brief_payload
from faceless_pipeline.scripting.application.write_scripts import WritePlatformScripts
from faceless_pipeline.shared_kernel.identity import NicheId, RunId


def test_research_and_script_stages_write_artifacts(repo_root, tmp_path):
    catalog = load_catalog(repo_root)
    niche = catalog.niche("curious_facts")
    brief_path = tmp_path / "brief.json"
    brief = DiscoverTopics([], MockTopicEvaluator(), JsonResearchBriefStore()).execute(
        run_id=RunId("test-run"),
        niche_id=NicheId("curious_facts"),
        niche=niche,
        platforms=["youtube_shorts"],
        destination=brief_path,
    )
    assert brief.selected().candidate.title
    topic = topic_from_brief_payload(json.loads(brief_path.read_text(encoding="utf-8")))
    scripts = WritePlatformScripts(MockScriptComposer(), JsonPlatformScriptStore()).execute(
        niche=niche,
        topic=topic,
        platforms=["youtube_shorts"],
        specs=catalog.platform_specs,
        target_lengths={"youtube_shorts": 15},
        prompt_template="unused in mock",
        destination_dir=tmp_path / "script",
    )
    script = scripts["youtube_shorts"]
    assert script.beats[0].role == "hook"
    assert script.beats[0].source_ids
    assert topic.sources
    assert script.word_count() > 0
    assert (tmp_path / "script" / "youtube_shorts.json").exists()
