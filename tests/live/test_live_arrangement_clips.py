"""Live check of Arrangement clip creation (MIDI and audio) and the default delete refusal."""
import pytest
from tests.live.harness import LiveToolError, live_path, sine_wav


def test_midi_and_audio_arrangement_clips(live, new_track):
    midi = new_track()
    out = live.cmd("create_arrangement_clip", track_index=midi["track_index"], target_id=midi["target_id"], start_time=16, length=8, name="mcp-live-arr")
    assert (out["start_time"], out["length"], out["name"]) == (16, 8, "mcp-live-arr")
    notes = live.cmd("get_notes", track_index=midi["track_index"], location="arrangement", clip_index=out["clip_index"])
    assert notes["target_id"] == out["target_id"]
    audio = new_track(kind="audio")
    made = live.cmd("create_arrangement_clip", track_index=audio["track_index"], target_id=audio["target_id"], start_time=4, file_path=live_path(sine_wav()))
    assert made["is_audio_clip"] and made["start_time"] == 4
    with pytest.raises(LiveToolError, match="refuses delete"):
        live.cmd("delete_arrangement_clip", track_index=midi["track_index"], target_id=midi["target_id"], clip_index=out["clip_index"], clip_id=out["target_id"])
