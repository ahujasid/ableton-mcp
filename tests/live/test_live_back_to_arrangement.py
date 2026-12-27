"""Live check of back_to_arrangement."""

def test_back_to_arrangement(live):
    out = live.cmd("back_to_arrangement")
    assert out["back_to_arranger"] is False
