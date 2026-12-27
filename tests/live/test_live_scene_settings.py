"""Live check of a scene's own tempo, signature and colour."""
import pytest
from tests.live.harness import LiveToolError


def test_scene_settings(live):
    scene = live.cmd("edit_structure", action="create_scene", name="mcp-live-scene-settings")
    sel = dict(scene_index=scene["scene_index"], scene_id=scene["target_id"])
    fresh = live.cmd("get_scenes")["scenes"][scene["scene_index"]]
    assert (fresh["tempo_enabled"], fresh["tempo"], fresh["time_signature_numerator"]) == (False, None, None)
    with pytest.raises(LiveToolError, match="tempo_enabled"):
        live.cmd("set_scene", tempo=100, **sel)
    out = live.cmd("set_scene", tempo=96.5, tempo_enabled=True, time_signature_numerator=6, time_signature_denominator=8,
                   time_signature_enabled=True, color_index=20, **sel)
    assert (out["tempo"], out["tempo_enabled"], out["time_signature_numerator"], out["time_signature_denominator"], out["color_index"]) == (96.5, True, 6, 8, 20)
    listed = live.cmd("get_scenes")["scenes"][scene["scene_index"]]
    assert listed["target_id"] == scene["target_id"] and listed["tempo"] == 96.5
    off = live.cmd("set_scene", tempo_enabled=False, time_signature_enabled=False, **sel)
    assert (off["tempo"], off["time_signature_numerator"], off["time_signature_denominator"]) == (None, None, None)
