"""Live check of quantize, duplicate_loop and crop (a delete: refused by the default safety policy)."""
import pytest
from tests.live.harness import LiveToolError


def test_quantize_duplicate_crop(live, new_track):
    track = new_track(clip_length=4)
    i = track["track_index"]
    live.text("add_notes_to_clip", track_index=i, clip_index=0, notes=[{"pitch": 60, "start_time": 0.3, "duration": 0.5, "velocity": 100}])
    clip = live.call("get_target_identity", track_index=i, clip_index=0)["clip"]
    sel = dict(track_index=i, target_id=track["target_id"], location="session", clip_index=0, clip_id=clip["target_id"])
    live.cmd("edit_clip", action="quantize", grid="1/4", amount=1.0, **sel)
    assert live.cmd("get_notes", track_index=i, location="session", clip_index=0)["notes"][0]["start_time"] == 0.0
    assert live.cmd("edit_clip", action="duplicate_loop", **sel)["length"] == 8.0
    assert live.cmd("get_notes", track_index=i, location="session", clip_index=0)["count"] == 2
    live.cmd("set_clip_properties", loop_start=0, loop_end=2, **sel)
    with pytest.raises(LiveToolError, match="refuses delete"):
        live.cmd("edit_clip", action="crop", **sel)
    # the copy at beat 4 lies outside the loop: a crop would have deleted it
    assert live.cmd("get_notes", track_index=i, location="session", clip_index=0)["count"] == 2
