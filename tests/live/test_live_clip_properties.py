"""Live check of clip properties on MIDI and audio clips."""
from tests.live.harness import live_path, sine_wav


def test_midi_clip_loop_and_flags(live, new_track):
    track = new_track(clip_length=4)
    i = track["track_index"]
    clip = live.call("get_target_identity", track_index=i, clip_index=0)["clip"]
    sel = dict(track_index=i, target_id=track["target_id"], location="session", clip_index=0, clip_id=clip["target_id"])
    out = live.cmd("set_clip_properties", loop_start=8, loop_end=12, muted=True, color_index=5, launch_mode=1, **sel)
    assert (out["loop_start"], out["loop_end"], out["muted"], out["color_index"], out["launch_mode"]) == (8, 12, True, 5, 1)
    out = live.cmd("set_clip_properties", start_marker=8, end_marker=12, **sel)
    assert (out["start_marker"], out["end_marker"]) == (8, 12)
    out = live.cmd("set_clip_properties", loop_start=0, loop_end=2, start_marker=0, end_marker=2, **sel)
    assert (out["loop_start"], out["loop_end"], out["start_marker"], out["end_marker"]) == (0, 2, 0, 2)


def test_audio_clip_gain_pitch_warp(live, new_track):
    track = new_track(kind="audio")
    i = track["track_index"]
    live.text("create_audio_clip", track_index=i, clip_index=0, path=live_path(sine_wav()))
    clip = live.call("get_target_identity", track_index=i, clip_index=0)["clip"]
    sel = dict(track_index=i, target_id=track["target_id"], location="session", clip_index=0, clip_id=clip["target_id"])
    out = live.cmd("set_clip_properties", gain=0.5, pitch_coarse=-7, pitch_fine=12.5, warp_mode=0, **sel)
    assert out["is_audio_clip"] and out["pitch_coarse"] == -7 and out["pitch_fine"] == 12.5 and out["warp_mode"] == 0
    assert out["gain"] == 0.5 and "dB" in out["gain_display_string"]
