from pathlib import Path

from faceless_pipeline.infrastructure.kinetic_captions import write_kinetic_ass


def test_kinetic_captions_keep_one_accent_and_never_alternate_styles(tmp_path: Path):
    destination = tmp_path / "captions.ass"
    write_kinetic_ass(
        destination=destination,
        width=1080,
        height=1920,
        font_name="Playfair Display",
        font_size=58,
        margin_v=420,
        spacing=1,
        primary="&H00D4E6F3",
        outline="&H00100C0B",
        accent_hex="#E85D04",
        text_hex="#F3E6D4",
        cues=[(0.0, 2.4, "Watch this baseball take shape.")],
        alignment=[
            {"text": "Watch", "start": 0.0, "end": 0.3},
            {"text": "this", "start": 0.3, "end": 0.5},
            {"text": "baseball", "start": 0.5, "end": 1.0},
            {"text": "take", "start": 1.0, "end": 1.3},
            {"text": "shape", "start": 1.3, "end": 1.8},
        ],
        hidden_windows=[(2.0, 2.4)],
    )
    body = destination.read_text(encoding="utf-8")
    assert "Playfair Display" in body
    assert "Style: Accent" not in body
    assert body.count("Dialogue:") == 2
    assert "\\move(" in body
    assert "\\fad(" in body
    assert body.count("&H00045DE8") >= 1
    assert "Accent" not in body.split("[Events]", 1)[1]
