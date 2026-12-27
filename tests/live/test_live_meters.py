"""Live checks of get_track_meters."""

def test_meters_report_known_and_unknown(live, new_track):
    track = new_track()
    out = live.cmd("get_track_meters", tracks=[{"track_index": track["track_index"]}], duration_ms=300)
    entry = out["tracks"][0]
    assert out["samples"] >= 2, "meters should be sampled on several Live ticks"
    assert entry["output_signal"] is False, entry  # a new, silent track
    everything = live.cmd("get_track_meters", duration_ms=0)
    assert {"track", "return", "master"} <= {t["track_type"] for t in everything["tracks"]}
