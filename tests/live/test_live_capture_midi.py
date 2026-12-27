"""Live check of capture_midi: with nothing played, it refuses and changes nothing."""
import pytest
from tests.live.harness import LiveToolError


# Assumes nobody has played MIDI into the shared Live recently: if someone has, the call
# succeeds and puts a captured clip into the open set.
def test_nothing_to_capture(live):
    before = live.cmd("get_structure")
    with pytest.raises(LiveToolError, match="nothing_to_capture|no recently played"):
        live.cmd("capture_midi")
    after = live.cmd("get_structure")
    assert len(after["tracks"]) == len(before["tracks"])
