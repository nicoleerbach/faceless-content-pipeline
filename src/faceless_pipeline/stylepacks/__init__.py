"""Style packs: swappable looks for the shared motion-graphics engine.

A style pack is a folder under ``style_packs/<pack_id>/`` with a ``pack.yaml``
(palette, fonts, timing, chrome, scene recipes, image prompt, music set, script
rules), a written ``GUIDE.md`` and reference frames. The engine in this package
reads a pack and renders a beat-locked video from the script's scenes. Adding a
new look is a new pack folder, not new engine code, unless the look needs a new
scene recipe.
"""

from faceless_pipeline.stylepacks.model import StylePack, load_style_pack, pack_root

__all__ = ["StylePack", "load_style_pack", "pack_root"]
