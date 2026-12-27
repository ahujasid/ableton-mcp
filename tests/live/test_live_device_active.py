"""Live check of set_device_active."""
from tests.live.test_live_tools import _load


def test_device_off_and_on(live, new_track):
    track = new_track(kind="audio")
    i = track["track_index"]
    _load(live, i, "Utility", "audio_effects")
    chain = live.cmd("get_device_chain", track_index=i)
    device = chain["devices"][-1]
    sel = dict(track_index=i, target_id=chain["target_id"], device_path=device["device_path"], device_id=device["target_id"])
    off = live.cmd("set_device_active", active=False, **sel)
    assert off["device_on"] is False and off["is_active"] is False
    assert live.cmd("set_device_active", active=True, **sel)["device_on"] is True
