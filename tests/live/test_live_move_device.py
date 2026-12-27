"""Live check of move_device across tracks and within one."""
from tests.live.test_live_tools import _load


def test_move_between_tracks_and_reorder(live, new_track):
    a, b = new_track(kind="audio"), new_track(kind="audio")
    _load(live, a["track_index"], "Utility", "audio_effects")
    chain = live.cmd("get_device_chain", track_index=a["track_index"])
    device = chain["devices"][-1]
    out = live.cmd("move_device", track_index=a["track_index"], target_id=chain["target_id"], device_path=device["device_path"],
                   device_id=device["target_id"], destination_track_index=b["track_index"], destination_target_id=b["target_id"])
    assert out["track_index"] == b["track_index"] and out["device_path"] == [0]
    assert live.cmd("get_device_chain", track_index=a["track_index"])["devices"] == []
    _load(live, b["track_index"], "Utility", "audio_effects")
    out = live.cmd("move_device", track_index=b["track_index"], target_id=b["target_id"], device_path=[1],
                   device_id=live.cmd("get_device_chain", track_index=b["track_index"])["devices"][1]["target_id"], destination_index=0,
                   destination_track_index=b["track_index"], destination_target_id=b["target_id"])
    assert out["device_path"] == [0]
