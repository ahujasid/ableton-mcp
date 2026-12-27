"""Live check: clear_clip_envelope all=true is refused by default and leaves the envelope."""
import pytest
from tests.live.harness import LiveToolError


def test_clear_all_refused(live, new_track):
    track = new_track(clip_length=4)
    i = track["track_index"]
    clip = live.call("get_target_identity", track_index=i, clip_index=0)["clip"]
    sel = dict(track_index=i, target_id=track["target_id"], location="session", clip_index=0, clip_id=clip["target_id"])
    live.cmd("set_clip_envelope", mixer="volume", steps=[{"time": 0, "value": 0.5}], **sel)
    with pytest.raises(LiveToolError, match="refuses delete"):
        live.cmd("clear_clip_envelope", all=True, **sel)
    assert live.cmd("get_clip_envelope", track_index=i, location="session", clip_index=0, mixer="volume")["has_envelope"]
