"""Live check of drum pads on a loaded kit."""
import pytest
from tests.live.harness import LiveToolError


def test_kit_pads(live, new_track):
    track = new_track()
    i, tid = track["track_index"], track["target_id"]
    kit = next(h for h in live.cmd("search_browser", query="505 Core Kit", category="drums", max_results=10)["results"] if h["is_loadable"])
    live.text("load_instrument_or_effect", track_index=i, uri=kit["uri"])
    rack = live.cmd("get_device_chain", track_index=i)["devices"][0]
    pads = live.cmd("get_rack", track_index=i, device_path=[0])["drum_pads"]
    assert rack["class_name"] == "DrumGroupDevice" and len(pads) >= 8, pads[:3]
    sel = dict(track_index=i, target_id=tid, device_path=[0], device_id=rack["target_id"])
    first = pads[0]
    out = live.cmd("set_drum_pad", pad=first["note"], pad_id=first["target_id"], name="mcp-live-pad", mute=True, **sel)
    assert out["mute"] is True and out["name"] == "mcp-live-pad"
    filled = {p["note"] for p in pads}
    empty = next(n for n in range(36, 100) if n not in filled)
    copy = live.cmd("copy_drum_pad", source=first["note"], source_id=first["target_id"], destination=empty, **sel)
    assert copy["note"] == empty and copy["chains"] >= 1
    # Replacing a filled pad destroys its chains, so the default safety config refuses it like a clear.
    with pytest.raises(LiveToolError, match="refuses delete"):
        live.cmd("copy_drum_pad", source=first["note"], source_id=first["target_id"], destination=empty,
                 destination_id=copy["target_id"], overwrite=True, **sel)
    with pytest.raises(LiveToolError, match="refuses delete"):
        live.cmd("clear_drum_pad", pad=first["note"], pad_id=first["target_id"], **sel)
