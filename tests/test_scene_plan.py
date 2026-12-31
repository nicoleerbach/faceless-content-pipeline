from faceless_pipeline.scripting.domain.model import PlatformScript, ScriptBeat
from faceless_pipeline.scripting.domain.scene_plan import ScenePlanService
from faceless_pipeline.shared_kernel.identity import PlatformId, TopicId


def test_scene_planner_never_repeats_consecutive_layouts():
    beats = [
        ScriptBeat(role="opening", text="Watch this baseball take shape.", visual_query="ball", layout="drop_through"),
        ScriptBeat(role="materials", text="Raw materials wait ready.", visual_query="yarn", layout="drop_through"),
        ScriptBeat(role="process", text="The inner core forms.", visual_query="core", layout="closeup"),
        ScriptBeat(
            role="surprise",
            text="One hidden detail changes everything.",
            visual_query="stitch",
            layout="counter",
        ),
        ScriptBeat(role="loop", text="Watch this baseball take shape.", visual_query="ball", layout="hero_circle"),
    ]
    script = PlatformScript(
        platform_id=PlatformId("youtube_shorts"),
        topic_id=TopicId("baseball"),
        title="How a baseball is made",
        hook=beats[0].text,
        beats=beats,
        script_mode="cinematic_made",
    )
    planned = ScenePlanService().complete(script, hero_object="baseball")
    layouts = [beat.layout for beat in planned.beats]
    assert all(left != right for left, right in zip(layouts, layouts[1:], strict=False))
    assert "counter" in layouts
