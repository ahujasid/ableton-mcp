"""Live check of get_view / set_view: selections land and read back."""


def test_select_track_slot_and_view(live, new_track):
    track = new_track(clip_length=4)
    before = live.cmd("get_view")
    out = live.cmd("set_view", track_index=track["track_index"], clip_index=0, scene_index=0, show="Detail/Clip")
    assert out["selected_track"]["target_id"] == track["target_id"]
    assert out["highlighted_clip_slot"] == {"track_index": track["track_index"], "clip_index": 0, "has_clip": True}
    assert out["detail_clip"] is not None and "Detail/Clip" in out["visible_views"]
    live.cmd("set_view", follow_song=not out["follow_song"])
    assert live.cmd("set_view", follow_song=out["follow_song"])["follow_song"] == out["follow_song"]
    back = before["selected_track"]
    if back and back.get("track_type") == "track":
        live.cmd("set_view", track_index=back["track_index"])
