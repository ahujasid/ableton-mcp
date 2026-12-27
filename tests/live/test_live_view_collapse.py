"""Live check of collapsing a track and a device through set_view."""


def test_collapse(live, new_track):
    track = new_track()
    live.cmd("insert_device", track_index=track["track_index"], target_id=track["target_id"], device_name="EQ Eight")
    out = live.cmd("set_view", track_index=track["track_index"], collapsed=True, device_path=[0], device_collapsed=True)
    assert out["track_collapsed"] is True and out["device_collapsed"] is True
    out = live.cmd("set_view", track_index=track["track_index"], collapsed=False, device_path=[0], device_collapsed=False)
    assert out["track_collapsed"] is False and out["device_collapsed"] is False
