"""Live checks of split pan, crossfade, crossfader and cue volume."""

from tests.live.test_live_tools import ident


def test_split_pan_and_crossfade(live, new_track):
    track = new_track()
    i, tid = track["track_index"], track["target_id"]
    out = live.cmd("set_track_mixer", track_index=i, target_id=tid, pan_mode="Split", left_pan=-1, right_pan=0.5, crossfade="A")
    assert out["pan_mode"] == "Split" and out["crossfade"] == "A"
    assert out["left_pan"]["value"] == -1 and out["right_pan"]["value"] == 0.5
    assert out["performance_impact"] is not None


def test_master_crossfader_and_cue(live):
    master = ident(live, 0, track_type="master")
    before = live.cmd("get_mixer_state", track_type="master")
    try:
        out = live.cmd("set_track_mixer", track_type="master", target_id=master["target_id"], crossfader=0.25)
        assert abs(out["crossfader"]["value"] - 0.25) < 1e-6 and out["cue_volume"] is not None
    finally:
        live.cmd("set_track_mixer", track_type="master", target_id=master["target_id"], crossfader=before["crossfader"]["value"])
