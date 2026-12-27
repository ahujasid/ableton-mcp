"""Live check of warp markers on an imported audio clip (remove is refused by default)."""
import pytest
from tests.live.harness import LiveToolError, live_path, sine_wav


def test_warp_markers(live, new_track):
    track = new_track(kind="audio")
    i = track["track_index"]
    live.text("create_audio_clip", track_index=i, clip_index=0, path=live_path(sine_wav(seconds=4)))
    clip = live.call("get_target_identity", track_index=i, clip_index=0)["clip"]
    sel = dict(track_index=i, target_id=track["target_id"], location="session", clip_index=0, clip_id=clip["target_id"])
    live.cmd("set_clip_properties", warping=True, **sel)
    read = live.cmd("get_warp_markers", track_index=i, location="session", clip_index=0)
    assert read["warping"] and abs(read["sample_length_seconds"] - 4) < 0.01 and len(read["warp_markers"]) >= 2, read
    beats = [m["beat_time"] for m in read["warp_markers"]]
    middle = (beats[0] + beats[-1]) / 2
    added = live.cmd("edit_warp_markers", action="add", beat_time=middle, **sel)["warp_markers"]
    assert any(abs(m["beat_time"] - middle) < 1e-6 for m in added), added
    moved = live.cmd("edit_warp_markers", action="move", beat_time=middle, distance=0.5, **sel)["warp_markers"]
    assert any(abs(m["beat_time"] - middle - 0.5) < 1e-6 for m in moved), moved
    # remove is a delete: refused under the default safety policy, markers unchanged.
    with pytest.raises(LiveToolError, match="refuses delete"):
        live.cmd("edit_warp_markers", action="remove", beat_time=middle + 0.5, **sel)
    assert live.cmd("get_warp_markers", track_index=i, location="session", clip_index=0)["warp_markers"] == moved
