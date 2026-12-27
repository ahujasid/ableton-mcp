import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance


class Clip:
    def __init__(self, audio=False):
        self.length, self.looping, self.muted, self.color_index, self.launch_mode = 4.0, True, False, 1, 0
        self.is_audio_clip, self.is_midi_clip = audio, not audio
        self._start, self._end, self._marker_start, self._marker_end = 0.0, 4.0, 0.0, 4.0
        if audio: self.gain, self.gain_display_string, self.pitch_coarse, self.pitch_fine, self.warping, self.warp_mode = .4, '0.0 dB', 0, 0.0, True, 4
    @property
    def loop_start(self): return self._start
    @loop_start.setter
    def loop_start(self, v):
        if v >= self._end: raise RuntimeError('LoopStart behind LoopEnd')
        self._start = v
    @property
    def loop_end(self): return self._end
    @loop_end.setter
    def loop_end(self, v):
        if v <= self._start: raise RuntimeError('LoopEnd before LoopStart')
        self._end = v
    @property
    def start_marker(self): return self._marker_start
    @start_marker.setter
    def start_marker(self, v):
        if v >= self._marker_end: raise RuntimeError('start marker behind end marker')
        self._marker_start = v
    @property
    def end_marker(self): return self._marker_end
    @end_marker.setter
    def end_marker(self, v):
        if v <= self._marker_start: raise RuntimeError('end marker before start marker')
        self._marker_end = v


@pytest.fixture
def setup():
    rs = _load_script_module(); inst = make_instance(rs)
    midi, audio = Clip(), Clip(audio=True)
    slots = [types.SimpleNamespace(has_clip=True, clip=midi), types.SimpleNamespace(has_clip=True, clip=audio)]
    track = types.SimpleNamespace(name='T', clip_slots=slots)
    inst._song = types.SimpleNamespace(tracks=[track])
    ids = lambda i, c: {'target_id': inst._identity_for(track), 'location': 'session', 'clip_index': i, 'clip_id': inst._identity_for(c)}
    return rs, inst, midi, audio, ids


def test_loop_moves_past_the_old_end_in_a_valid_order(setup):
    rs, inst, midi, audio, ids = setup
    out = inst._cmd_set_clip_properties(dict(ids(0, midi), loop_start=6, loop_end=8, muted=True, launch_mode=2)).poll()
    assert (out['loop_start'], out['loop_end'], out['muted'], out['launch_mode']) == (6, 8, True, 2)


def test_audio_only_fields(setup):
    rs, inst, midi, audio, ids = setup
    with pytest.raises(ValueError): inst._cmd_set_clip_properties(dict(ids(0, midi), gain=.5))
    out = inst._cmd_set_clip_properties(dict(ids(1, audio), gain=.5, pitch_coarse=-12, warp_mode=0)).poll()
    assert (out['gain'], out['pitch_coarse'], out['warp_mode']) == (.5, -12, 0)
    assert inst._cmd_get_clip_info({'location': 'session', 'clip_index': 1})['gain_display_string'] == '0.0 dB'


def test_invalid_values_change_nothing(setup):
    rs, inst, midi, audio, ids = setup
    for bad in ({'loop_end': 0}, {'color_index': 70}, {'launch_mode': 4}, {'muted': 1}, {'bogus': 1}, {}):
        with pytest.raises((ValueError, IndexError)): inst._cmd_set_clip_properties(dict(ids(0, midi), **bad))
    with pytest.raises(ValueError): inst._cmd_set_clip_properties(dict(ids(1, audio), pitch_coarse=60))
    assert (midi.loop_start, midi.loop_end, midi.muted) == (0, 4, False)


def finish(rs, op):
    out = op.poll()
    while out is rs._WAIT_FOR_TICK: out = op.poll()
    return out


def test_loop_and_markers_move_earlier_and_later(setup):
    rs, inst, midi, audio, ids = setup
    midi._start, midi._end, midi._marker_start, midi._marker_end = 8.0, 12.0, 8.0, 12.0
    out = finish(rs, inst._cmd_set_clip_properties(dict(ids(0, midi), loop_start=0, loop_end=4, start_marker=0, end_marker=4)))
    assert (out['loop_start'], out['loop_end'], out['start_marker'], out['end_marker']) == (0, 4, 0, 4)
    out = finish(rs, inst._cmd_set_clip_properties(dict(ids(0, midi), loop_start=8, loop_end=12, start_marker=8, end_marker=12)))
    assert (out['loop_start'], out['loop_end'], out['start_marker'], out['end_marker']) == (8, 12, 8, 12)
    out = finish(rs, inst._cmd_set_clip_properties(dict(ids(0, midi), loop_start=10, loop_end=11, start_marker=9, end_marker=10)))
    assert (out['loop_start'], out['loop_end'], out['start_marker'], out['end_marker']) == (10, 11, 9, 10)


def test_marker_order_is_checked_on_resolved_values_before_any_write(setup):
    rs, inst, midi, audio, ids = setup
    for bad in ({'start_marker': 4}, {'end_marker': 0}, {'start_marker': 3, 'end_marker': 2}, {'loop_start': 4},
                {'start_marker': 5, 'muted': True}):
        with pytest.raises(ValueError, match='must be after'): inst._cmd_set_clip_properties(dict(ids(0, midi), **bad))
    assert (midi.start_marker, midi.end_marker, midi.loop_start, midi.muted) == (0, 4, 0, False)


def test_pitch_fine_range_and_get_clip_info_selector(setup):
    rs, inst, midi, audio, ids = setup
    with pytest.raises(ValueError): inst._cmd_set_clip_properties(dict(ids(1, audio), pitch_fine=50))
    assert finish(rs, inst._cmd_set_clip_properties(dict(ids(1, audio), pitch_fine=49)))['pitch_fine'] == 49
    info = inst._cmd_get_clip_info({'track_index': 0, 'expected_track_name': 'T', 'location': 'session', 'clip_index': 1})
    assert info['pitch_fine'] == 49
