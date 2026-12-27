"""Live check of get_signal_path: problems appear as they are introduced."""


def test_signal_path_explains_silence(live, new_track):
    track = new_track(kind="audio")
    sel = dict(track_index=track["track_index"], target_id=track["target_id"])
    clean = live.cmd("get_signal_path", track_index=track["track_index"])
    assert clean["mixer"]["target_id"] == track["target_id"] and clean["routing"]["output_type"]
    assert clean["problems"] == [], clean["problems"]
    live.cmd("set_track_mixer", mute=True, **sel)
    live.cmd("set_track_monitoring", state="in", **sel)
    problems = " | ".join(live.cmd("get_signal_path", track_index=track["track_index"])["problems"])
    assert "muted" in problems and "monitoring is In" in problems, problems
    live.cmd("set_track_monitoring", state="off", **sel)
    off = live.cmd("get_signal_path", track_index=track["track_index"])
    # Off doesn't silence clips: it's a note, not a problem.
    assert "monitoring is Off" in " | ".join(off["notes"]) and not any("monitoring" in p for p in off["problems"]), off
