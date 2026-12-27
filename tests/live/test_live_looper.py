"""Live check of Looper without recording (a recording would set the song tempo through
Looper's default Tempo Control): state reads, an empty-export refusal and the delete refusal."""
import pytest
from tests.live.harness import LiveToolError


def test_looper_without_recording(live, new_track):
    track = new_track(kind="audio")
    out = live.cmd("insert_device", track_index=track["track_index"], target_id=track["target_id"], device_name="Looper")
    sel = dict(track_index=track["track_index"], target_id=track["target_id"], device_path=out["device_path"], device_id=out["target_id"])
    stopped = live.cmd("looper_transport", action="stop", **sel)
    assert stopped["state"] and stopped["loop_length"] == 0 and stopped["tempo"] is not None, stopped
    assert live.cmd("get_device_options", track_index=sel["track_index"], device_path=sel["device_path"])["kind"] == "Looper"
    with pytest.raises(LiveToolError, match="no recorded loop"):
        live.cmd("looper_edit", action="export", export_track_index=track["track_index"], export_track_id=track["target_id"], export_clip_index=0, **sel)
    with pytest.raises(LiveToolError, match="refuses delete"):
        live.cmd("clear_looper", **sel)
