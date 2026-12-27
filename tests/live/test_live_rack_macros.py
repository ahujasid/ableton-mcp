"""Live check of rack macros and variations."""
import pytest
from tests.live.harness import LiveToolError
from tests.live.test_live_tools import _load


def test_macros_and_variations(live, new_track):
    track = new_track(kind="audio")
    i, tid = track["track_index"], track["target_id"]
    _load(live, i, "Audio Effect Rack", "audio_effects")
    rack = live.cmd("get_device_chain", track_index=i)["devices"][0]
    sel = dict(track_index=i, target_id=tid, device_path=rack["device_path"], device_id=rack["target_id"])
    start = rack["visible_macro_count"]
    grown = live.cmd("rack_macros", action="add_macro", **sel)["visible_macro_count"]
    assert grown > start  # Live 12 adds macros in pairs (8 -> 10)
    assert live.cmd("rack_macros", action="remove_macro", **sel)["visible_macro_count"] == start
    stored = live.cmd("rack_macros", action="store_variation", **sel)
    assert stored["variation_count"] == rack["variation_count"] + 1
    assert live.cmd("rack_macros", action="recall_variation", variation=0, **sel)["selected_variation_index"] == 0
    live.cmd("rack_macros", action="randomize", **sel)
    with pytest.raises(LiveToolError, match="refuses delete"):
        live.cmd("delete_rack_variation", variation=0, **sel)
