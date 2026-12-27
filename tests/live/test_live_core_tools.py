"""Live checks of the original core tools: tracks, clips, notes, devices,
browser, arrangement, audio import and the offline analysis tools.

Core tools reply with text, so each check reads the result back through a
JSON tool instead of trusting the reply.
"""
import json
import math
import os
import struct
import tempfile
import wave

import pytest

from tests.live.harness import PREFIX, LiveToolError
from tests.live.test_live_tools import _load


def _new_core_track(live, kind):
    before = live.call("get_session_info")["track_count"]
    live.text("create_%s_track" % kind, index=-1)
    assert live.call("get_session_info")["track_count"] == before + 1
    name = "%s-core-%s-%d" % (PREFIX, kind, before)
    live.text("set_track_name", track_index=before, name=name)
    assert live.call("get_track_info", track_index=before)["name"] == name
    return before


def test_create_tracks_and_rename(live):
    midi = _new_core_track(live, "midi")
    audio = _new_core_track(live, "audio")
    assert live.call("get_track_info", track_index=midi)["is_midi_track"] is True
    assert live.call("get_track_info", track_index=audio)["is_audio_track"] is True


def test_clip_notes_name_fire_stop(live):
    i = _new_core_track(live, "midi")
    live.text("create_clip", track_index=i, clip_index=0, length=4.0)
    live.text("set_clip_name", track_index=i, clip_index=0, name="mcp-live-clip")
    slot = live.call("get_track_info", track_index=i)["clip_slots"][0]
    assert slot["has_clip"] and slot["clip"]["name"] == "mcp-live-clip" and slot["clip"]["length"] == 4.0
    live.text("add_notes_to_clip", track_index=i, clip_index=0, notes=[
        {"pitch": 60, "start_time": 0.0, "duration": 0.5, "velocity": 100},
        {"pitch": 67, "start_time": 3.5, "duration": 0.5, "velocity": 64}])
    notes = live.call("get_clip_notes", track_index=i, clip_index=0)["notes"]
    assert sorted((n["pitch"], n["start_time"]) for n in notes) == [(60, 0.0), (67, 3.5)]
    with pytest.raises(LiveToolError, match="refuses delete"):  # clearing notes is a delete
        live.text("clear_notes_from_clip", track_index=i, clip_index=0)
    assert len(live.call("get_clip_notes", track_index=i, clip_index=0)["notes"]) == 2
    live.text("fire_clip", track_index=i, clip_index=0)
    try:
        live.text("stop_clip", track_index=i, clip_index=0)
    finally:
        live.text("stop_playback")
    with pytest.raises(LiveToolError, match="refuses delete"):
        live.text("delete_clip", track_index=i, clip_index=0)
    assert live.call("get_track_info", track_index=i)["clip_slots"][0]["has_clip"] is True


def test_tempo(live):
    before = live.cmd("get_transport")["tempo"]
    try:
        live.text("set_tempo", tempo=133.0)
        assert live.cmd("get_transport")["tempo"] == 133.0
    finally:
        live.text("set_tempo", tempo=before)


def test_device_parameters_by_index(live):
    i = _new_core_track(live, "audio")
    _load(live, i, "Utility", "audio_effects")
    params = live.call("get_device_parameters", track_index=i, device_index=0)["device"]["parameters"]
    balance = next(p for p in params if p["name"] == "Balance")
    live.text("set_device_parameter", track_index=i, device_index=0, parameter_index=balance["index"], value=0.5)
    again = live.call("get_device_parameters", track_index=i, device_index=0)["device"]["parameters"]
    assert next(p for p in again if p["name"] == "Balance")["value"] == 0.5


def test_session_snapshot_sees_new_track(live):
    i = _new_core_track(live, "midi")
    snap = live.call("get_session_snapshot", include_notes=False, include_params=False)
    names = [t["name"] for t in snap["tracks"]]
    assert names[i].startswith(PREFIX)


def test_browser_tree_and_path(live):
    tree = live.text("get_browser_tree", category_type="instruments")
    assert "Drift" in tree and "Simpler" in tree
    items = live.call("get_browser_items_at_path", path="instruments")["items"]
    assert {"Drift", "Simpler"} <= {item["name"] for item in items}


def test_load_drum_kit(live):
    i = _new_core_track(live, "midi")
    rack = next(h for h in live.cmd("search_browser", query="Drum Rack", category="drums", max_results=20)["results"]
                if h["name"] == "Drum Rack" and h["is_loadable"])
    reply = live.text("load_drum_kit", track_index=i, rack_uri=rack["uri"], kit_path="drums")
    devices = live.call("get_track_info", track_index=i)["devices"]
    assert devices and devices[0]["class_name"] == "DrumGroupDevice", (reply, devices)
    chains = live.cmd("get_rack", track_index=i, device_path=[0])["chains"]
    assert chains, "the kit should fill some pads: %s" % reply


def test_arrangement_time_and_clip_name(live):
    i = _new_core_track(live, "midi")
    live.text("create_clip", track_index=i, clip_index=0, length=4.0)
    live.text("duplicate_to_arrangement", track_index=i, clip_index=0, destination_time=32.0)
    live.text("set_arrangement_clip_name", track_index=i, clip_index=0, name="mcp-live-arr")
    clips = live.call("get_arrangement_clips", track_index=i)
    clips = clips.get("clips", clips)
    assert clips[0]["name"] == "mcp-live-arr"
    live.text("switch_to_arrangement_view")
    live.text("set_arrangement_time", time=16.0)
    assert live.cmd("get_transport")["current_song_time"] == 16.0


def _sine_wav(seconds=1.0, rate=44100):
    fd, path = tempfile.mkstemp(prefix="mcp-live-", suffix=".wav", dir=os.environ.get("ABLETON_MCP_LIVE_TMP"))
    os.close(fd)
    with wave.open(path, "wb") as out:
        out.setnchannels(1); out.setsampwidth(2); out.setframerate(rate)
        out.writeframes(b"".join(struct.pack("<h", int(12000 * math.sin(2 * math.pi * 440 * n / rate))) for n in range(int(seconds * rate))))
    return path


def _live_path(path):
    # Live under Wine sees the Linux root as drive Z:.
    if os.environ.get("ABLETON_MCP_LIVE_PATHS") == "wine":
        return "Z:" + path.replace("/", "\\")
    return path


def test_create_audio_clip_from_file(live):
    i = _new_core_track(live, "audio")
    path = _sine_wav()
    live.text("create_audio_clip", track_index=i, clip_index=0, path=_live_path(path))
    slot = live.call("get_track_info", track_index=i)["clip_slots"][0]
    assert slot["has_clip"], slot


def test_offline_analysis_tools(live):
    path = _sine_wav(seconds=2.0)
    try:
        report = live.text("analyze_audio_file", path=path)
    except LiveToolError as error:
        report = str(error)
    finally:
        os.remove(path)
    if "Install ableton-mcp[analysis]" in report:
        pytest.skip("the optional analysis extra is not installed")
    assert "440" in report or "A4" in report, report[:400]
    preview = live.text("preview_midi_transform", notes=[{"pitch": 60, "start_time": 0, "duration": 1, "velocity": 100}],
                        ops={"transpose": 2}, clip_length=4.0)
    assert json.loads(preview)["notes"][0]["pitch"] == 62, preview[:400]
