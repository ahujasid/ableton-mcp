"""Live check of delete_device: refused under the default safety policy."""
import pytest
from tests.live.harness import LiveToolError
from tests.live.test_live_tools import _load


def test_delete_device_refused_by_default(live, new_track):
    track = new_track(kind="audio")
    i = track["track_index"]
    _load(live, i, "Utility", "audio_effects")
    chain = live.cmd("get_device_chain", track_index=i)
    device = chain["devices"][-1]
    with pytest.raises(LiveToolError, match="refuses delete"):
        live.cmd("delete_device", track_index=i, target_id=chain["target_id"], device_path=device["device_path"],
                 device_id=device["target_id"])
    assert len(live.cmd("get_device_chain", track_index=i)["devices"]) == 1
