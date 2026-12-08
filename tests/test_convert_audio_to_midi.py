"""convert_audio_to_midi: Live's 'Convert Harmony/Melody/Drums to New MIDI Track'."""
import sys
import types

import pytest

from tests.test_remote_script_bridge import _load_script_module, make_instance


class AudioClip:
    is_audio_clip = True
    is_midi_clip = False
    name = "Loop"


class MidiClip:
    is_audio_clip = False
    is_midi_clip = True
    name = "Notes"


class Song:
    """Like Live, the converted track shows up only a few ticks after the call."""

    def __init__(self, tracks):
        self._tracks = tracks
        self.reads_until_new_track = None  # None: no conversion running
        self.undo_log = []

    @property
    def tracks(self):
        if self.reads_until_new_track is not None:
            if self.reads_until_new_track == 0:
                self._tracks.insert(1, types.SimpleNamespace(name="1-Harmony"))
                self.reads_until_new_track = None
            else:
                self.reads_until_new_track -= 1
        return list(self._tracks)

    def begin_undo_step(self):
        self.undo_log.append("begin")

    def end_undo_step(self):
        self.undo_log.append("end")


@pytest.fixture
def setup(monkeypatch):
    rs = _load_script_module()
    inst = make_instance(rs)
    audio, midi = AudioClip(), MidiClip()
    track = types.SimpleNamespace(
        name="Audio",
        clip_slots=[types.SimpleNamespace(has_clip=True, clip=audio),
                    types.SimpleNamespace(has_clip=True, clip=midi)],
        arrangement_clips=[audio],
    )
    song = Song([track, types.SimpleNamespace(name="Other")])
    inst._song = song
    calls = []

    def audio_to_midi_clip(s, clip, conversion_type):
        calls.append((clip, conversion_type))
        s.reads_until_new_track = 3  # appears on a later display tick

    conversions = types.SimpleNamespace(
        AudioToMidiType=types.SimpleNamespace(harmony_to_midi=0, melody_to_midi=1, drums_to_midi=2),
        audio_to_midi_clip=audio_to_midi_clip,
        is_convertible_to_midi=lambda s, clip: True,
    )
    monkeypatch.setitem(sys.modules, "Live", types.SimpleNamespace(Conversions=conversions))
    params = {"track_index": 0, "location": "session", "clip_index": 0}
    return rs, inst, song, audio, calls, conversions, params


def run_to_completion(rs, operation, limit=100):
    """Poll like Live's display callback until the operation yields a result."""
    assert isinstance(operation, rs.DeferredOperation)
    for ticks in range(1, limit + 1):
        result = operation.poll()
        if result is not rs._WAIT_FOR_TICK:
            operation.close()
            return result, ticks
    pytest.fail("operation never completed")


@pytest.mark.parametrize("kind,value", [("harmony", 0), ("melody", 1), ("drums", 2)])
def test_waits_for_the_asynchronous_new_track(setup, kind, value):
    rs, inst, song, audio, calls, conversions, params = setup
    operation = inst._cmd_convert_audio_to_midi(dict(params, kind=kind))
    assert calls == [(audio, value)]
    result, ticks = run_to_completion(rs, operation)
    assert ticks > 1  # the track was not there on the first tick
    assert result == {"kind": kind, "new_track_index": 1, "new_track_name": "1-Harmony"}


def test_reports_pending_instead_of_null_when_track_never_appears(setup, monkeypatch):
    rs, inst, song, audio, calls, conversions, params = setup
    conversions.audio_to_midi_clip = lambda s, clip, t: calls.append((clip, t))  # no track ever
    now = [1000.0]
    monkeypatch.setattr(rs, "_command_clock", lambda: now[0])
    operation = inst._cmd_convert_audio_to_midi(dict(params, kind="melody"))
    assert operation.poll() is rs._WAIT_FOR_TICK
    now[0] += rs.CONVERSION_WAIT_SECONDS + 0.1
    result = operation.poll()
    assert result["pending"] is True and result["new_track_index"] is None
    assert "Re-read the set before retrying" in result["message"]
    assert len(calls) == 1


def test_conversion_wait_fits_inside_command_timeouts(setup):
    rs = setup[0]
    assert rs.CONVERSION_WAIT_SECONDS < rs.LONG_COMMAND_TIMEOUT


def test_arrangement_clip_is_addressable(setup):
    rs, inst, song, audio, calls, conversions, params = setup
    run_to_completion(rs, inst._cmd_convert_audio_to_midi(dict(params, location="arrangement", kind="drums")))
    assert calls == [(audio, 2)]


def test_dispatch_is_exclusive_and_undo_closes_after_track_appears(setup):
    rs, inst, song, audio, calls, conversions, params = setup
    assert "convert_audio_to_midi" in rs.SCRIPT_CAPABILITIES
    assert "convert_audio_to_midi" in rs.SAFETY_COMMANDS["structure"]
    operation = inst._execute_command({"type": "convert_audio_to_midi",
                                       "params": dict(params, kind="melody")})
    assert isinstance(operation, rs.DeferredOperation), operation
    assert operation.exclusive  # no other command runs while Live converts
    assert song.undo_log == ["begin"]
    result, _ = run_to_completion(rs, operation)
    assert result["new_track_index"] == 1
    assert song.undo_log == ["begin", "end"]


@pytest.mark.parametrize("change,match", [
    ({"kind": "bass"}, "kind must be"),
    ({"kind": "harmony", "clip_index": 1}, "not an audio clip"),
    ({"kind": "harmony", "location": None}, "explicit location"),
])
def test_invalid_requests_never_convert(setup, change, match):
    rs, inst, song, audio, calls, conversions, params = setup
    with pytest.raises(ValueError, match=match):
        inst._cmd_convert_audio_to_midi(dict(params, **change))
    assert calls == []


def test_inconvertible_clip_refused(setup):
    rs, inst, song, audio, calls, conversions, params = setup
    conversions.is_convertible_to_midi = lambda s, clip: False
    with pytest.raises(ValueError, match="cannot be converted"):
        inst._cmd_convert_audio_to_midi(dict(params, kind="harmony"))
    assert calls == []


def test_host_without_conversions_api(setup, monkeypatch):
    rs, inst, song, audio, calls, conversions, params = setup
    monkeypatch.setitem(sys.modules, "Live", types.SimpleNamespace())
    with pytest.raises(ValueError, match="unsupported on this host"):
        inst._cmd_convert_audio_to_midi(dict(params, kind="harmony"))


def test_stale_clip_identity_refused(setup):
    rs, inst, song, audio, calls, conversions, params = setup
    with pytest.raises(rs.CommandFailure):
        inst._cmd_convert_audio_to_midi(dict(params, kind="harmony", clip_id="stale"))
    assert calls == []
