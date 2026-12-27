"""Live check of insert_device on a track and inside a rack chain."""
import pytest
from tests.live.harness import LiveToolError
from tests.live.test_live_tools import _load


def test_insert_by_name(live, new_track):
    track = new_track(kind="audio")
    i, tid = track["track_index"], track["target_id"]
    try:
        out = live.cmd("insert_device", track_index=i, target_id=tid, device_name="EQ Eight")
    except LiveToolError as error:
        if "12.3" in str(error): pytest.skip("this Live has no insert_device")
        raise
    assert out["class_name"] == "Eq8" and out["device_path"] == [0]
    out = live.cmd("insert_device", track_index=i, target_id=tid, device_name="Utility", index=0)
    assert out["device_path"] == [0]
    assert [d["class_name"] for d in live.cmd("get_device_chain", track_index=i)["devices"]] == ["StereoGain", "Eq8"]
    with pytest.raises(LiveToolError):
        live.cmd("insert_device", track_index=i, target_id=tid, device_name="No Such Device")


def test_insert_inside_rack_chain(live, new_track):
    track = new_track(kind="audio")
    i, tid = track["track_index"], track["target_id"]
    _load(live, i, "Audio Effect Rack", "audio_effects")
    rack = live.cmd("get_device_chain", track_index=i)["devices"][0]
    if not rack.get("chains"):
        pytest.skip("an empty Audio Effect Rack has no chain to insert into")
    out = live.cmd("insert_device", track_index=i, target_id=tid, device_name="Utility", chain_path=[0, 0])
    assert out["device_path"][:2] == [0, 0]
