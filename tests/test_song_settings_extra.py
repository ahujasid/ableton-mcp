import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance


class Song:
    tempo, signature_numerator, signature_denominator, metronome, overdub, arrangement_overdub = 120.0, 4, 4, False, False, False
    groove_amount, swing_amount, root_note, scale_mode, scale_name, is_playing, current_song_time = 1.0, 0.0, 0, False, 'Major', False, 0.0
    loop, punch_in, punch_out, clip_trigger_quantization, midi_recording_quantization = False, False, False, 4, 0
    def __init__(self): self._start, self._length, self.song_length = 0.0, 16.0, 64.0
    @property
    def loop_start(self): return self._start
    @loop_start.setter
    def loop_start(self, v):
        if v + self._length > self.song_length: raise RuntimeError('loop past song end')
        self._start = v
    @property
    def loop_length(self): return self._length
    @loop_length.setter
    def loop_length(self, v):
        if self._start + v > self.song_length: raise RuntimeError('loop past song end')
        self._length = v


def test_loop_punch_quantization_scale():
    rs = _load_script_module(); inst = make_instance(rs); inst._song = Song()
    out = inst._cmd_set_song_settings({'loop': True, 'loop_start': 56, 'loop_length': 8, 'punch_in': True,
                                        'clip_trigger_quantization': '1/4', 'midi_recording_quantization': '1/16', 'scale_name': 'Dorian'}).poll()
    assert (out['loop'], out['loop_start'], out['loop_length'], out['punch_in']) == (True, 56, 8, True)
    assert (out['clip_trigger_quantization'], out['midi_recording_quantization'], out['scale_name']) == ('1/4', '1/16', 'Dorian')
    out = inst._cmd_set_song_settings({'loop_start': 0, 'loop_length': 32}).poll()
    assert (out['loop_start'], out['loop_length']) == (0, 32)


def test_bad_settings_change_nothing():
    rs = _load_script_module(); inst = make_instance(rs); inst._song = Song()
    for bad in ({'clip_trigger_quantization': '1/5'}, {'loop_length': 0}, {'scale_name': ''}, {'record_mode': True}, {'punch_in': 1}):
        with pytest.raises((ValueError, IndexError)): inst._cmd_set_song_settings(bad)
    assert (inst._song.loop_length, inst._song.clip_trigger_quantization) == (16, 4)


def test_non_number_loop_start_is_invalid_request():
    rs = _load_script_module(); inst = make_instance(rs); inst._song = Song()
    for bad in ('x', None):
        with pytest.raises(ValueError, match='loop_start'): inst._cmd_set_song_settings({'loop_start': bad})
    assert inst._execute_command({'type': 'set_song_settings', 'params': {'loop_start': 'x'}})['error']['code'] == 'invalid_request'


def test_missing_property_is_unsupported_for_every_key():
    rs = _load_script_module(); inst = make_instance(rs)
    class Old(Song): pass
    for key, value in (('clip_trigger_quantization', '1/4'), ('midi_recording_quantization', '1/16'), ('scale_name', 'Dorian')):
        song = Old(); inst._song = song
        setattr(Old, key, property(lambda self: (_ for _ in ()).throw(AttributeError('no such property'))))
        with pytest.raises(ValueError, match='unsupported on this host'): inst._cmd_set_song_settings({key: value})
        delattr(Old, key)


def test_description_does_not_exclude_loop_writes():
    from MCP_Server.integration_tools import TOOL_DESCRIPTIONS
    text = TOOL_DESCRIPTIONS['set_song_settings'][1]
    assert 'Loop/warp' not in text and 'loop_start' in text
