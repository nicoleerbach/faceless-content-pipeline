from faceless_pipeline.orchestration.handoff import HandoffDocument, HandoffStore, ResearchHandoff


def test_handoff_round_trip_stays_lean(tmp_path):
    store = HandoffStore(tmp_path)
    document = HandoffDocument(
        run_id="20261231-curious-abc123",
        niche="curious_facts",
        platforms=["youtube_shorts"],
        style="clean_modern",
        voice="narrator_calm",
        cost_mode="library_first",
        dry_run=True,
        target_length_sec=8,
        research=ResearchHandoff(
            brief_path="research/brief.json",
            selected_topic_id="honey-never-spoils",
            selected_title="Honey never spoils",
            topic_count=5,
        ),
        status="research_complete",
    )
    store.write(document)
    loaded = store.read()
    payload = loaded.to_json()
    assert loaded.research is not None
    assert loaded.research.selected_title == "Honey never spoils"
    assert "script_text" not in payload
    assert "voiceover_bytes" not in payload
    assert payload["schema_version"] == "1.0"
