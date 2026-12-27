"""Live check of quantize_pitch, duplicate_region and duplicate_notes."""


def test_note_edits(live, new_track):
    track = new_track(clip_length=8)
    i = track["track_index"]
    live.text("add_notes_to_clip", track_index=i, clip_index=0, notes=[
        {"pitch": 60, "start_time": 0.1, "duration": 0.5, "velocity": 100},
        {"pitch": 64, "start_time": 1.0, "duration": 0.5, "velocity": 100}])
    read = live.cmd("get_notes", track_index=i, location="session", clip_index=0)
    sel = dict(track_index=i, target_id=track["target_id"], location="session", clip_index=0, clip_id=read["target_id"])
    live.cmd("edit_notes", action="quantize_pitch", pitch=60, grid="1/4", **sel)
    notes = live.cmd("get_notes", track_index=i, location="session", clip_index=0)["notes"]
    assert next(n for n in notes if n["pitch"] == 60)["start_time"] == 0.0
    out = live.cmd("edit_notes", action="duplicate_region", region_start=0, region_length=2, destination_time=4, transpose=12, **sel)
    assert (out["notes_before"], out["notes_after"]) == (2, 4)
    pitches = sorted(n["pitch"] for n in live.cmd("get_notes", track_index=i, location="session", clip_index=0)["notes"])
    assert pitches == [60, 64, 72, 76]
    first = next(n for n in notes if n["pitch"] == 64)
    out = live.cmd("edit_notes", action="duplicate_notes", note_ids=[first["note_id"]], destination_time=6, **sel)
    assert out["notes_after"] == 5
