"""Live check of take lanes: create (named), read, rename."""


def test_take_lanes(live, new_track):
    track = new_track()
    sel = dict(track_index=track["track_index"], target_id=track["target_id"])
    made = live.cmd("create_take_lane", name="mcp-live-take", **sel)
    assert made["name"] == "mcp-live-take"
    lanes = live.cmd("get_take_lanes", track_index=track["track_index"])["take_lanes"]
    assert lanes[made["take_lane_index"]]["target_id"] == made["target_id"]
    out = live.cmd("set_take_lane", take_lane_index=made["take_lane_index"], take_lane_id=made["target_id"], name="mcp-live-comp", **sel)
    assert out["name"] == "mcp-live-comp"
