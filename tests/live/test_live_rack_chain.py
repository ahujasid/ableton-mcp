"""Live check of insert_rack_chain, then insert_device into the new chain."""
from tests.live.test_live_tools import _load


def test_insert_chain_and_fill_it(live, new_track):
    track = new_track(kind="audio")
    i, tid = track["track_index"], track["target_id"]
    _load(live, i, "Audio Effect Rack", "audio_effects")
    rack = live.cmd("get_device_chain", track_index=i)["devices"][0]
    out = live.cmd("insert_rack_chain", track_index=i, target_id=tid, device_path=rack["device_path"], device_id=rack["target_id"], name="mcp-live-chain")
    assert out["chain_index"] == 0 and out["name"] == "mcp-live-chain"
    dev = live.cmd("insert_device", track_index=i, target_id=tid, device_name="Utility", chain_path=[0, 0])
    assert dev["device_path"] == [0, 0, 0]
    chains = live.cmd("get_rack", track_index=i, device_path=[0])["chains"]
    assert [d["class_name"] for d in chains[0]["devices"]] == ["StereoGain"]
