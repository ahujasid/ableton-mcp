"""Live check of remove_notes: refused under the default safety policy, nothing removed."""
import pytest
from tests.live.harness import LiveToolError


def test_remove_notes_refused_by_default(live, new_track):
    track = new_track(clip_length=4)
    i = track["track_index"]
    live.text("add_notes_to_clip", track_index=i, clip_index=0, notes=[{"pitch": 60, "start_time": 0, "duration": 1, "velocity": 100}])
    read = live.cmd("get_notes", track_index=i, location="session", clip_index=0)
    with pytest.raises(LiveToolError, match="refuses delete"):
        live.cmd("remove_notes", track_index=i, target_id=track["target_id"], location="session", clip_index=0,
                 clip_id=read["target_id"], note_ids=[read["notes"][0]["note_id"]])
    assert live.cmd("get_notes", track_index=i, location="session", clip_index=0)["count"] == 1
