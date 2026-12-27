"""Live checks of the capability-gated tools against a real Ableton Live.

Each test builds what it needs on new tracks named mcp-live-*, reads every write
back from Live, and puts song-wide settings back the way it found them.
"""
import time

import pytest

from tests.live.harness import LiveToolError


def ident(live, track_index, **extra):
    return live.call("get_target_identity", track_index=track_index, **extra)


def test_script_matches_server(live):
    info = live.call("get_remote_script_info")
    assert info["script_version"] == info["expected_version"]


def test_target_identity_is_stable_across_reads(live, new_track):
    track = new_track()
    first = ident(live, track["track_index"])["target_id"]
    second = ident(live, track["track_index"])["target_id"]
    assert first == track["target_id"] == second, "Live returns a new wrapper per read; identities must survive it"


def test_mixer_volume_pan_mute_solo(live, new_track):
    track = new_track()
    i, tid = track["track_index"], track["target_id"]
    state = live.cmd("set_track_mixer", track_index=i, target_id=tid, volume_db=-6, panning=-0.5, mute=True)
    assert abs(state["volume"]["db"] - -6) <= 0.05, state["volume"]
    assert state["panning"]["pan_percent"] == -25 and state["mute"] is True
    again = live.cmd("get_mixer_state", track_index=i)
    assert again["volume"]["value"] == state["volume"]["value"] and again["mute"] is True
    live.cmd("set_track_mixer", track_index=i, target_id=tid, mute=False, solo=True, exclusive_solo=True)
    assert live.cmd("get_mixer_state", track_index=i)["solo"] is True
    live.cmd("set_track_mixer", track_index=i, target_id=tid, solo=False)


def test_volume_db_lands_on_the_requested_display(live, new_track):
    track = new_track()
    for db in (0, -12, 3.5):
        state = live.cmd("set_track_mixer", track_index=track["track_index"], target_id=track["target_id"], volume_db=db)
        assert state["volume"]["db"] == db, "asked for %s dB, Live shows %s" % (db, state["volume"]["display"])


def test_routing_output_round_trip(live, new_track):
    track = new_track()
    i, tid = track["track_index"], track["target_id"]
    before = live.cmd("get_track_routing", track_index=i)
    other = next(c for c in before["available_output_type"] if c != before["output_type"])
    after = live.cmd("set_track_routing", track_index=i, target_id=tid, output_type=other)
    assert after["output_type"] == other
    restored = live.cmd("set_track_routing", track_index=i, target_id=tid, output_type=before["output_type"])
    assert restored["output_type"] == before["output_type"]


def test_structure_create_rename_duplicate(live, new_track):
    track = new_track(clip_length=4)
    i, tid = track["track_index"], track["target_id"]
    renamed = live.cmd("edit_structure", action="rename_track", track_index=i, target_id=tid, name=track["name"] + "-r")
    assert renamed["name"] == track["name"] + "-r"
    slot0 = ident(live, i, clip_index=0)
    slot1 = ident(live, i, clip_index=1)
    assert slot0["clip"] is not None, "create_track with clip_length should leave a clip in slot 0"
    copy = live.cmd("edit_structure", action="duplicate_clip", track_index=i, target_id=tid, clip_index=0,
                    clip_id=slot0["clip"]["target_id"], destination_index=1, destination_slot_id=slot1["slot_id"])
    assert live.call("get_track_info", track_index=i)["clip_slots"][1]["has_clip"], copy
    dup = live.cmd("edit_structure", action="duplicate_track", track_index=i, target_id=tid)
    assert dup["track_index"] == i + 1


def test_scene_create_and_rename(live):
    scene = live.cmd("edit_structure", action="create_scene", name="mcp-live-scene")
    assert scene["name"] == "mcp-live-scene"
    renamed = live.cmd("edit_structure", action="rename_scene", scene_index=scene["scene_index"],
                       scene_id=scene["target_id"], name="mcp-live-scene-r")
    assert renamed["name"] == "mcp-live-scene-r"


def test_delete_is_refused_by_default(live, new_track):
    track = new_track()
    with pytest.raises(LiveToolError, match="refuses delete"):
        live.cmd("edit_structure", action="delete_track", track_index=track["track_index"], target_id=track["target_id"])


def test_song_settings_round_trip(live):
    before = live.cmd("get_transport")
    try:
        after = live.cmd("set_song_settings", tempo=97.5, metronome=not before["metronome"], swing_amount=0.25)
        assert after["tempo"] == 97.5 and after["metronome"] is (not before["metronome"])
        assert abs(after["swing_amount"] - 0.25) < 1e-6
    finally:
        live.cmd("set_song_settings", tempo=before["tempo"], metronome=before["metronome"],
                 swing_amount=before["swing_amount"])


def test_locator_lands_where_asked_and_jump_moves_playhead(live):
    live.text("create_locator", name="mcp-live-cue", time=8.0)
    cue = next(c for c in live.call("get_locators")["locators"] if c["name"] == "mcp-live-cue")
    assert cue["time"] == 8.0, "locator landed at beat %s" % cue["time"]
    moved = live.cmd("jump_to_cue", cue_index=cue["cue_index"], cue_id=cue["target_id"])
    assert moved["time"] == 8.0


def test_playback_start_stop(live):
    started = live.text("start_playback")
    try:
        time.sleep(0.3)
        assert live.cmd("get_transport")["is_playing"] is True, started
    finally:
        live.text("stop_playback")
    assert live.cmd("get_transport")["is_playing"] is False
    assert live.cmd("stop_all_clips")["stop_requested"] is True


def test_notes_by_id_keep_their_ids(live, new_track):
    track = new_track(clip_length=4)
    i = track["track_index"]
    live.text("add_notes_to_clip", track_index=i, clip_index=0, notes=[
        {"pitch": 60, "start_time": 0, "duration": 1, "velocity": 100},
        {"pitch": 64, "start_time": 1, "duration": 1, "velocity": 90}])
    read = live.cmd("get_notes", track_index=i, location="session", clip_index=0)
    assert read["count"] == 2
    first = read["notes"][0]
    live.cmd("modify_notes", track_index=i, target_id=track["target_id"], location="session", clip_index=0,
             clip_id=read["target_id"], notes=[{"note_id": first["note_id"], "velocity": 50}])
    again = live.cmd("get_notes", track_index=i, location="session", clip_index=0)
    changed = next(n for n in again["notes"] if n["note_id"] == first["note_id"])
    assert changed["velocity"] == 50 and changed["pitch"] == first["pitch"]


def _load(live, track_index, query, category):
    hits = live.cmd("search_browser", query=query, category=category, max_results=20)["results"]
    item = next(h for h in hits if h.get("name") in (query, query + ".adv", query + ".adg") and h.get("is_loadable", True))
    live.text("load_instrument_or_effect", track_index=track_index, uri=item["uri"])
    return item


def test_device_parameter_by_display_value(live, new_track):
    track = new_track(kind="audio")
    i = track["track_index"]
    _load(live, i, "Utility", "audio_effects")
    chain = live.cmd("get_device_chain", track_index=i)
    device = chain["devices"][-1]
    gain = next(p for p in device["parameters"] if p["name"] in ("Gain", "Output"))
    for wanted in ("-6 dB", "-12.5 dB", "3 dB"):
        out = live.cmd("set_device_parameter_value", track_index=i, target_id=chain["target_id"],
                       device_path=device["device_path"], device_id=device["target_id"],
                       parameter_index=gain["parameter_index"], parameter_id=gain["parameter_id"], display_value=wanted)
        assert float(out["display"].split()[0]) == float(wanted.split()[0]), (wanted, out["display"])


def test_simpler_controls(live, new_track):
    track = new_track()
    i = track["track_index"]
    _load(live, i, "Simpler", "instruments")
    chain = live.cmd("get_device_chain", track_index=i)
    device = chain["devices"][0]
    out = live.cmd("edit_simpler", track_index=i, target_id=chain["target_id"], device_path=device["device_path"],
                   device_id=device["target_id"], voices=4, playback_mode=1)
    assert out["voices"] == 4 and out["playback_mode"] == 1


def test_rack_chain_mute(live, new_track):
    track = new_track(kind="audio")
    i = track["track_index"]
    _load(live, i, "Audio Effect Rack", "audio_effects")
    chain = live.cmd("get_device_chain", track_index=i)
    rack = chain["devices"][-1]
    info = live.cmd("get_rack", track_index=i, device_path=rack["device_path"])
    if not info.get("chains"):
        pytest.skip("an empty Audio Effect Rack has no chains to edit")
    first = info["chains"][0]
    out = live.cmd("set_rack_chain", track_index=i, target_id=chain["target_id"], device_path=rack["device_path"],
                   device_id=rack["target_id"], chain_index=0, chain_id=first["target_id"], mute=True)
    assert out["chain_index"] == 0


def test_read_only_overviews(live):
    overview = live.cmd("get_tracks_overview", limit=16)
    assert overview["track_count"] >= len(overview["tracks"])
    sync = live.cmd("check_arrangement_sync", bar_beats=4)
    assert "in_sync" in sync
    structure = live.cmd("get_structure", limit=16)
    assert structure["tracks"]
