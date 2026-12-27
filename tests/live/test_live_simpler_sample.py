"""Live check of Simpler sample editing on a generated WAV."""
import pytest
from tests.live.harness import LiveToolError, live_path, sine_wav


def test_simpler_sample(live, new_track):
    track = new_track()
    out = live.cmd("insert_device", track_index=track["track_index"], target_id=track["target_id"], device_name="Simpler")
    sel = dict(track_index=track["track_index"], target_id=track["target_id"], device_path=out["device_path"], device_id=out["target_id"])
    loaded = live.cmd("simpler_sample", action="replace_sample", file_path=live_path(sine_wav(seconds=2)), **sel)["sample"]
    assert loaded["length"] == 88200 and loaded["file_path"].endswith(".wav"), loaded
    live.cmd("edit_simpler", playback_mode=2, **sel)
    assert live.cmd("simpler_sample", action="slicing_style", slicing_style="Manual", **sel)["sample"]["slicing_style"] == "Manual"
    sliced = live.cmd("simpler_sample", action="insert_slice", time=44100, **sel)["sample"]
    assert 44100 in sliced["slices"], sliced["slices"]
    with pytest.raises(LiveToolError, match="refuses delete"):
        live.cmd("simpler_sample", action="remove_slice", time=44100, **sel)
    live.cmd("simpler_sample", action="reverse", **sel)
    warped = live.cmd("simpler_sample", action="warp_as", beats=4, **sel)["sample"]
    assert warped["warping"] is True, warped
    assert live.cmd("get_simpler", track_index=sel["track_index"], device_path=sel["device_path"])["sample"]["slicing_style"] == "Manual"
