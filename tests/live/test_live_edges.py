"""Places where the real Live differs from a fake: other track types, song
settings with side effects, Arrangement clips, dependent routing choices."""
import pytest

from tests.live.test_live_tools import ident


def test_return_and_master_mixer(live):
    session = live.call("get_session_info")
    if not session["return_track_count"]:
        pytest.skip("no return track in this set")
    ret = ident(live, 0, track_type="return")
    before = live.cmd("get_mixer_state", track_index=0, track_type="return")
    try:
        out = live.cmd("set_track_mixer", track_index=0, track_type="return", target_id=ret["target_id"], volume_db=-3)
        assert out["volume"]["db"] == -3, out["volume"]
    finally:
        live.cmd("set_track_mixer", track_index=0, track_type="return", target_id=ret["target_id"],
                 volume=before["volume"]["value"])
    master = ident(live, 0, track_type="master")
    state = live.cmd("get_mixer_state", track_index=0, track_type="master")
    out = live.cmd("set_track_mixer", track_index=0, track_type="master", target_id=master["target_id"],
                   volume=state["volume"]["value"])
    assert out["sends"] == [] and "mute" not in out


def test_send_level(live, new_track):
    if not live.call("get_session_info")["return_track_count"]:
        pytest.skip("no return track in this set")
    track = new_track()
    out = live.cmd("set_track_mixer", track_index=track["track_index"], target_id=track["target_id"], sends={"0": 0.5})
    assert abs(out["sends"][0]["value"] - 0.5) < 1e-6


def test_signature_and_scale_round_trip(live):
    before = live.cmd("get_transport")
    try:
        out = live.cmd("set_song_settings", signature_numerator=3, signature_denominator=8, root_note=2,
                       scale_mode=not before["scale_mode"])
        assert (out["signature_numerator"], out["signature_denominator"], out["root_note"]) == (3, 8, 2)
    finally:
        live.cmd("set_song_settings", signature_numerator=before["signature_numerator"],
                 signature_denominator=before["signature_denominator"], root_note=before["root_note"],
                 scale_mode=before["scale_mode"])


def test_midi_input_type_then_channel(live, new_track):
    track = new_track()
    i, tid = track["track_index"], track["target_id"]
    before = live.cmd("get_track_routing", track_index=i)
    other = next(c for c in before["available_input_type"] if c != before["input_type"])
    after = live.cmd("set_track_routing", track_index=i, target_id=tid, input_type=other)
    assert after["input_type"] == other
    if len(after["available_input_channel"]) > 1:
        channel = after["available_input_channel"][-1]
        assert live.cmd("set_track_routing", track_index=i, target_id=tid, input_channel=channel)["input_channel"] == channel


def test_arrangement_notes_by_address(live, new_track):
    track = new_track(clip_length=4)
    i = track["track_index"]
    live.text("add_notes_to_clip", track_index=i, clip_index=0,
              notes=[{"pitch": 67, "start_time": 0.5, "duration": 0.5, "velocity": 80}])
    live.text("duplicate_to_arrangement", track_index=i, clip_index=0, destination_time=64.0)
    clips = live.call("get_arrangement_clips", track_index=i)
    assert clips, "duplicate_to_arrangement left no Arrangement clip"
    read = live.cmd("get_notes", track_index=i, location="arrangement", clip_index=0)
    assert [n["pitch"] for n in read["notes"]] == [67]
    note = read["notes"][0]
    live.cmd("modify_notes", track_index=i, target_id=track["target_id"], location="arrangement", clip_index=0,
             clip_id=read["target_id"], notes=[{"note_id": note["note_id"], "pitch": 69, "start_time": 1.0}])
    again = live.cmd("get_notes", track_index=i, location="arrangement", clip_index=0)["notes"][0]
    assert (again["note_id"], again["pitch"], again["start_time"]) == (note["note_id"], 69, 1.0)
    sync = live.cmd("check_arrangement_sync", bar_beats=4)
    assert sync["in_sync"] in (True, False, None)


def test_seek_refused_while_playing(live):
    live.text("create_locator", name="mcp-live-seek", time=4.0)
    cue = next(c for c in live.call("get_locators")["locators"] if c["name"] == "mcp-live-seek")
    live.text("start_playback")
    try:
        with pytest.raises(Exception, match="Stop playback"):
            live.cmd("jump_to_cue", cue_index=cue["cue_index"], cue_id=cue["target_id"])
    finally:
        live.text("stop_playback")
