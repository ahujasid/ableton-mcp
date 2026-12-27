"""Live checks of set_track_look."""

def test_colour(live, new_track):
    track = new_track()
    out = live.cmd("set_track_look", track_index=track["track_index"], target_id=track["target_id"], color_index=17)
    assert out["color_index"] == 17
