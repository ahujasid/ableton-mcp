"""Live checks of set_track_monitoring."""

def test_monitoring_round_trip(live, new_track):
    track = new_track(kind="audio")
    for state in ("in", "off", "auto"):
        out = live.cmd("set_track_monitoring", track_index=track["track_index"], target_id=track["target_id"], state=state)
        assert out["monitoring"] == state
