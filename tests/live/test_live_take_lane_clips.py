"""Live check of a clip on a take lane: create, read, edit."""


def test_take_lane_clip(live, new_track):
    track = new_track()
    sel = dict(track_index=track["track_index"], target_id=track["target_id"])
    lane = live.cmd("create_take_lane", name="mcp-live-lane", **sel)
    lsel = dict(sel, take_lane_index=lane["take_lane_index"], take_lane_id=lane["target_id"])
    out = live.cmd("create_arrangement_clip", start_time=8, length=4, name="mcp-live-take", **lsel)
    assert (out["location"], out["start_time"], out["name"]) == ("take_lane", 8, "mcp-live-take"), out
    lanes = live.cmd("get_take_lanes", track_index=track["track_index"])["take_lanes"]
    assert lanes[lane["take_lane_index"]]["clips"][0]["target_id"] == out["target_id"]
    edited = live.cmd("set_clip_properties", location="take_lane", clip_index=out["clip_index"], clip_id=out["target_id"], muted=True, **lsel)
    assert edited["muted"] is True
