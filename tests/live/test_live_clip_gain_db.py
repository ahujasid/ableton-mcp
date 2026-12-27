"""Live check of clip gain in dB on an imported WAV."""
from tests.live.harness import live_path, sine_wav


def test_clip_gain_db(live, new_track):
    track = new_track(kind="audio")
    i = track["track_index"]
    live.text("create_audio_clip", track_index=i, clip_index=0, path=live_path(sine_wav()))
    clip = live.call("get_target_identity", track_index=i, clip_index=0)["clip"]
    sel = dict(track_index=i, target_id=track["target_id"], location="session", clip_index=0, clip_id=clip["target_id"])
    for wanted in (-6, -12.5, 3):
        out = live.cmd("set_clip_properties", gain_db=wanted, **sel)
        assert abs(float(out["gain_display_string"].split()[0]) - wanted) < 0.06, out["gain_display_string"]
