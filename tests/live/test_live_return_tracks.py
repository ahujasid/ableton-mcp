"""Live check of creating a return track."""

def test_return_track_create(live):
    before = live.call("get_session_info")["return_track_count"]
    out = live.cmd("edit_structure", action="create_return_track", name="mcp-live-return")
    # Live shows a return with its letter: "C-mcp-live-return"
    assert out["track_type"] == "return" and out["name"].endswith("mcp-live-return") and out["track_index"] == before
