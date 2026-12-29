"""Offline regressions for the Live bridge and MCP tools."""

import asyncio
import json
import socket
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace as Obj
from unittest.mock import Mock

import pytest

from tests.test_remote_script_bridge import _load_script_module, make_instance
from MCP_Server import script_handshake as handshake, server
from MCP_Server.dataset import trajectory_decorator
from MCP_Server import telemetry_decorator
from tests.test_connection import ResponseSocket, response_bytes
from tests.test_integrated_mixer import Param
from mcp.server.fastmcp.exceptions import ToolError


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("ABLETON_MCP_DISABLE_TELEMETRY", "1")
    monkeypatch.setenv("ABLETON_MCP_DISABLE_DATASET", "1")
    monkeypatch.setattr(telemetry_decorator, "get_telemetry", lambda: Mock())
    monkeypatch.setattr(trajectory_decorator, "_safe_get_recorder", lambda: None)
    monkeypatch.setattr(trajectory_decorator, "_with_consent_notice", lambda s: s)
    monkeypatch.setattr(server, "get_recorder", lambda: None)
    monkeypatch.setattr(server, "_ableton_connection", None)
    monkeypatch.setattr(handshake, "_script_info", None)
    monkeypatch.setattr(handshake, "_handshake_done", False)


@pytest.fixture
def live():
    return make_instance(_load_script_module())


def install_clip(live, **methods):
    clip = Obj(is_midi_clip=True, name="Test", length=4.0, **methods)
    live._song = Obj(tracks=[Obj(clip_slots=[Obj(has_clip=True, clip=clip)])])


def test_failed_note_read_is_not_reported_as_empty(live):
    def failed(*args):
        raise RuntimeError("Unable to read MIDI data")

    install_clip(live, get_notes_extended=failed, get_notes=failed)
    reply = live._execute_command({
        "type": "get_clip_notes", "params": {"track_index": 0, "clip_index": 0}
    })
    assert reply["status"] == "error", reply


def test_clear_removes_notes_that_the_reader_returns(live):
    notes = [Obj(pitch=60, start_time=4.5, duration=0.25, velocity=80, mute=False)]

    def read(pitch, span, start, duration):
        return [n for n in notes if pitch <= n.pitch < pitch + span
                and start <= n.start_time < start + duration]

    def remove(*args):
        for note in read(*args):
            notes.remove(note)

    install_clip(live, get_notes_extended=read, remove_notes_extended=remove,
                 get_all_notes_extended=lambda: list(notes))
    before = live._get_clip_notes(0, 0)
    assert before["note_count"] == 1
    result = live._clear_notes_from_clip(0, 0)
    assert not notes and result["cleared_count"] == 1, (result, notes)


def test_rollback_warning_reaches_mcp_client(monkeypatch):
    monkeypatch.setattr(handshake, "_script_info", {
        "script_version": "1.9.0", "capabilities": ["set_song_settings"]
    })
    failure = server.AbletonCommandError("Readback mismatch for tempo", {
        "code": "mutation_failed", "command": "set_song_settings",
        "details": {"rollback_complete": False, "rollback_failures": [
            {"field": "tempo", "message": "restore readback mismatch"}
        ]}
    })
    conn = server.AbletonConnection("localhost", 9877, sock=Mock())
    conn.send_command = Mock(side_effect=failure)
    monkeypatch.setattr(server, "_ableton_connection", conn)
    with pytest.raises(ToolError) as error:
        asyncio.run(server.mcp.call_tool("set_song_settings", {"params": {"tempo": 130}}))
    assert "rollback_complete" in str(error.value) and "false" in str(error.value).lower()


def test_first_connection_after_offline_startup_discovers_tools(monkeypatch):
    # Empty cache and no connection are the state left by offline startup.
    def connect(self):
        self.sock = Mock()
        return True

    def send(self, command, params=None):
        if command == "get_script_info":
            return {"script_version": "1.9.0", "capabilities": ["get_transport"]}
        assert command == "get_transport"
        return {"tempo": 120}

    monkeypatch.setattr(server.AbletonConnection, "connect", connect)
    monkeypatch.setattr(server.AbletonConnection, "send_command", send)
    result = asyncio.run(server.mcp.call_tool("get_transport", {"params": {}}))
    assert "120" in str(result)


def test_connection_probe_preserves_active_command_timeout(monkeypatch):
    # Simulate the passive poller looking up a socket during a long import.
    with socket.socket() as sock:
        sock.settimeout(65.0)
        conn = server.AbletonConnection("localhost", 9877, sock=sock)
        monkeypatch.setattr(server, "_ableton_connection", conn)
        with monkeypatch.context() as m:
            m.setattr(socket.socket, "recv", Mock(side_effect=BlockingIOError()))
            assert server.get_ableton_connection() is conn
        assert sock.gettimeout() == 65.0


def test_unreachable_db_target_rejected_before_write(live):
    volume = Param(0.5)
    track = Obj(mixer_device=Obj(volume=volume))
    live._song = Obj(tracks=[track])
    with pytest.raises(ValueError, match="cannot be represented"):
        live._cmd_set_track_mixer({"target_id": live._identity_for(track), "volume_db": -90})
    assert volume.value == 0.5


def test_browser_skips_unreadable_child_and_keeps_siblings(live):
    class Unavailable:
        @property
        def name(self):
            raise RuntimeError("Item unavailable")

    root = Obj(name="Root", children=[Unavailable(), Obj(name="Piano", children=[])])
    live.application = lambda: Obj(browser=Obj(instruments=root))
    op = live._cmd_search_browser({"category": "instruments", "query": "Piano"})
    for _ in range(10):
        result = op.poll()
        if isinstance(result, dict):
            break
    op.close()
    assert result["truncated"] and result["reason"] == "unavailable_node"
    assert [item["name"] for item in result["results"]] == ["Piano"]
    assert result["results"][0]["path"] == "instruments/Piano"


def test_failed_full_read_prevents_deletion_and_marks_snapshot(live):
    remove = Mock()
    install_clip(live, get_all_notes_extended=Mock(side_effect=RuntimeError("unreadable")),
                 get_notes=lambda *args: [], remove_notes_extended=remove,
                 is_playing=False, is_recording=False, is_audio_clip=False, color=0)
    with pytest.raises(ValueError, match="unreadable"):
        live._clear_notes_from_clip(0, 0)
    remove.assert_not_called()
    info = live._serialize_session_clip(live._song.tracks[0].clip_slots[0].clip)
    assert "unreadable" in info["notes_error"]
    assert "notes" not in info and "note_count" not in info


def test_legacy_fallback_discards_partial_results_and_clears_offset_loop(live):
    def partial(*args):
        yield Obj(pitch=60, start_time=10.0)
        raise RuntimeError("incomplete")

    def legacy(start, pitch, span, pitches):
        assert pitch == 0 and pitches == 128 and start <= 10 < start + span
        return [(60, 10.0, 0.25, 90, False)]

    remove = Mock()
    install_clip(live, loop_start=8.0, loop_end=12.0, get_notes_extended=partial,
                 get_notes=legacy, remove_notes=remove)
    assert live._get_clip_notes(0, 0)["note_count"] == 1
    assert live._clear_notes_from_clip(0, 0)["cleared_count"] == 1
    start, pitch, span, pitches = remove.call_args.args
    assert pitch == 0 and pitches == 128 and start <= 10 < start + span


def test_full_read_and_id_clear_include_distant_notes(live):
    notes = [Obj(note_id=17, start_time=-1.0), Obj(note_id=23, start_time=99.0)]
    remove = Mock()
    install_clip(live, get_all_notes_extended=lambda: notes, remove_notes_by_id=remove)
    assert live._get_clip_notes(0, 0)["note_count"] == 2
    assert live._clear_notes_from_clip(0, 0)["cleared_count"] == 2
    remove.assert_called_once_with((17, 23))


def test_read_failure_is_an_mcp_error(monkeypatch):
    monkeypatch.setattr(handshake, "require_capability", lambda name: None)
    failure = server.AbletonCommandError("Failed read", {"code": "note_read_failed"})
    monkeypatch.setattr(server, "get_ableton_connection",
                        lambda: Obj(send_command=Mock(side_effect=failure)))
    with pytest.raises(ToolError, match="note_read_failed"):
        asyncio.run(server.mcp.call_tool("get_clip_notes", {"track_index": 0, "clip_index": 0}))


def test_reconnect_replaces_stale_capabilities_before_clip_read(monkeypatch):
    monkeypatch.setattr(handshake, "_script_info", {"script_version": "legacy"})
    with socket.socket() as old:
        # A closed socket must be replaced before checking the old cache.
        old.close()
        conn = server.AbletonConnection("localhost", 9877, sock=old, _managed=True)
        monkeypatch.setattr(server, "_ableton_connection", conn)
        new = ResponseSocket([
            response_bytes({"script_version": "1.9.0", "capabilities": ["get_clip_notes"]}),
            response_bytes({"note_count": 0, "notes": []})
        ])
        monkeypatch.setattr(server, "socket", Mock(wraps=socket, socket=Mock(return_value=new)))
        result = asyncio.run(server.get_clip_notes(None, 0, 0))
        assert json.loads(result)["note_count"] == 0
        assert [c["type"] for c in new.commands] == ["get_script_info", "get_clip_notes"]


def test_probe_waits_for_lock_and_detects_peer_close():
    local, peer = socket.socketpair()
    with local, peer, ThreadPoolExecutor(max_workers=1) as workers:
        local.settimeout(65.0)
        conn = server.AbletonConnection("localhost", 9877, sock=local)
        entered = threading.Event()

        def probe():
            entered.set()
            return conn.is_alive()

        with conn._lock:
            future = workers.submit(probe)
            assert entered.wait(2)
            assert not future.done()
        assert future.result(timeout=2)
        assert local.gettimeout() == 65.0
        peer.close()
        assert not conn.is_alive()


def test_rounded_db_display_and_silence(live):
    volume = Obj(min=0.0, max=1.0, str_for_value=lambda v:
                 "-inf dB" if v == 0 else f"{-60 + 66*v:.1f} dB")
    assert live._value_for_db(volume, "silence") == 0
    value = live._value_for_db(volume, -6.02)
    assert volume.str_for_value(value) == "-6.0 dB"


def test_session_slot_guards_and_empty_slot_behavior(live):
    slot = Mock(has_clip=False)
    live._song = Obj(tracks=[Obj(clip_slots=[slot])])
    for track, index in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
        with pytest.raises(IndexError):
            live._delete_clip(track, index)
    with pytest.raises(Exception, match="No clip in slot"):
        live._fire_clip(0, 0)
    assert not live._delete_clip(0, 0)["deleted"]
    slot.delete_clip.assert_not_called()
    assert live._stop_clip(0, 0) == {"stopped": True}
    slot.stop.assert_called_once()
    slot.clip = Obj(name="New", length=4.0)
    assert live._create_clip(0, 0, 4.0)["length"] == 4.0
    slot.has_clip = True
    with pytest.raises(Exception, match="already has a clip"):
        live._create_clip(0, 0, 4.0)
    slot.create_clip.assert_called_once_with(4.0)
    assert live._set_clip_name(0, 0, "Verse") == {"name": "Verse"}
    assert live._fire_clip(0, 0) == {"fired": True}
    slot.fire.assert_called_once()
    assert live._delete_clip(0, 0) == {"deleted": True}
    slot.delete_clip.assert_called_once()


def test_clip_snapshot_fields_and_optional_note_data(live):
    note = Obj(pitch=62, note_id=4, pressure=0.3, timbre="unavailable", slide=0.4)
    clip = Obj(name="Test", length=4, start_time=8, end_time=12, is_playing=True,
               is_midi_clip=True, get_all_notes_extended=Mock(return_value=[note]))
    session = live._serialize_session_clip(clip, include_notes=False)
    clip.get_all_notes_extended.assert_not_called()
    assert "start_time" not in session and "notes" not in session
    assert session["is_playing"] and not session["is_recording"]
    arrangement = live._serialize_arrangement_clip(clip)
    assert "is_recording" not in arrangement
    assert (arrangement["start_time"], arrangement["end_time"]) == (8, 12)
    assert arrangement["notes"] == [{
        "pitch": 62, "start_time": 0, "duration": 0, "velocity": 0, "mute": False,
        "note_id": 4, "pressure": 0.3, "slide": 0.4,
    }]
