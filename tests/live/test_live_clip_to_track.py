"""Live check of duplicate_clip to another track."""


def test_copy_clip_to_another_track(live, new_track):
    source, other = new_track(clip_length=4), new_track()
    live.text("add_notes_to_clip", track_index=source["track_index"], clip_index=0, notes=[{"pitch": 64, "start_time": 1, "duration": 1, "velocity": 90}])
    clip = live.call("get_target_identity", track_index=source["track_index"], clip_index=0)["clip"]
    slot = live.call("get_target_identity", track_index=other["track_index"], clip_index=2)
    live.cmd("edit_structure", action="duplicate_clip", track_index=source["track_index"], target_id=source["target_id"], clip_index=0, clip_id=clip["target_id"],
             destination_track_index=other["track_index"], destination_track_id=other["target_id"], destination_index=2, destination_slot_id=slot["slot_id"])
    notes = live.cmd("get_notes", track_index=other["track_index"], location="session", clip_index=2)["notes"]
    assert [(n["pitch"], n["start_time"]) for n in notes] == [(64, 1.0)]
