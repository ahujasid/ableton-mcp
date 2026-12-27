"""Live check of a Compressor's sidechain routing."""
from tests.live.test_live_tools import _load


def test_compressor_sidechain_round_trip(live, new_track):
    source, track = new_track(kind="audio"), new_track(kind="audio")
    i = track["track_index"]
    _load(live, i, "Compressor", "audio_effects")
    chain = live.cmd("get_device_chain", track_index=i)
    device = chain["devices"][-1]
    sel = dict(track_index=i, device_path=device["device_path"])
    before = live.cmd("get_device_routing", **sel)
    assert before["has_routing"] is True
    wanted = next(c for c in before["available_input_type"] if source["name"] in c)
    out = live.cmd("set_device_routing", target_id=chain["target_id"], device_id=device["target_id"], input_type=wanted, **sel)
    assert out["input_type"] == wanted
